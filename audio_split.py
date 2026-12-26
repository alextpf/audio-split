#!/usr/bin/env python3
"""Extract the audio from a video (or take an audio file) and split it into
MP3s at the silent gaps. Given a .txt file instead, rename the split MP3s in
that file's folder, one title per line. Works on Windows and Linux.

Needs Python 3.8+ and ffmpeg/ffprobe on PATH:
    Windows:  winget install Gyan.FFmpeg
    Linux:    sudo apt install ffmpeg     (or your distro's equivalent)

Examples:
    python audio_split.py "C:\\Users\\me\\Videos\\recording.mp4"
    python3 audio_split.py ~/Videos/recording.mp4 --dry-run
    python3 audio_split.py talk.wav --silence 1 --threshold -35
    python3 audio_split.py recording_split/titles.txt --dry-run
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path


def run(cmd):
    """Run a command and return (stdout, stderr); raise with its message on failure."""
    p = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, encoding="utf-8", errors="replace")
    if p.returncode != 0:
        tail = "\n".join(p.stderr.strip().splitlines()[-8:])
        raise RuntimeError(f"{cmd[0]} failed:\n{tail}")
    return p.stdout, p.stderr


def probe(path):
    """Return (duration in seconds, is_video)."""
    out, _ = run(["ffprobe", "-v", "error", "-show_format", "-show_streams",
                  "-of", "json", str(path)])
    info = json.loads(out)
    streams = info.get("streams", [])
    if not any(s.get("codec_type") == "audio" for s in streams):
        raise RuntimeError(f"no audio track in {path}")
    # Cover art in audio files shows up as a video stream; don't count it.
    is_video = any(s.get("codec_type") == "video"
                   and not s.get("disposition", {}).get("attached_pic")
                   for s in streams)
    try:
        duration = float(info["format"]["duration"])
    except (KeyError, ValueError):
        raise RuntimeError(f"cannot determine the duration of {path}") from None
    return duration, is_video


def find_silences(path, threshold, min_silence, duration):
    """Return [(start, end), ...] for each silent gap."""
    _, log = run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path),
                  "-map", "0:a:0",
                  "-af", f"silencedetect=noise={threshold}dB:d={min_silence}",
                  "-f", "null", "-"])
    silences, start = [], None
    for kind, value in re.findall(r"silence_(start|end): (-?[\d.]+(?:e-?\d+)?)", log):
        if kind == "start":
            start = max(0.0, float(value))
        elif start is not None:
            silences.append((start, float(value)))
            start = None
    if start is not None:  # some ffmpeg versions don't close a trailing silence
        silences.append((start, duration))
    return silences


def find_segments(silences, duration):
    """Return the non-silent (start, end) ranges between the silences."""
    segments, pos = [], 0.0
    for start, end in silences:
        if start > pos:
            segments.append((pos, start))
        pos = end
    # Ignore a sliver at the end: container and audio lengths differ slightly.
    if duration - pos > 0.1:
        segments.append((pos, duration))
    return segments


def encode_mp3(src, dst, quality, start=None, end=None):
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    if start is not None:
        cmd += ["-ss", f"{start:.3f}", "-t", f"{end - start:.3f}"]
    cmd += ["-i", str(src), "-map", "0:a:0", "-c:a", "libmp3lame",
            "-q:a", str(quality), str(dst)]
    run(cmd)


def encode_all(jobs, workers):
    """Run encode_mp3 for each argument tuple, several at a time."""
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(encode_mp3, *job) for job in jobs]
        try:
            for f in as_completed(futures):
                f.result()
        except BaseException:  # on an error or Ctrl+C, don't start the rest
            for f in futures:
                f.cancel()
            raise


def clock(seconds):
    s = int(seconds)
    return f"{s // 3600:d}:{s // 60 % 60:02d}:{s % 60:02d}"


def read_titles(path):
    """Return the non-blank lines of a text file."""
    data = path.read_bytes()
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = data.decode("utf-16")
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:  # older Windows editors
            text = data.decode("cp1252", errors="replace")
    return [line.strip() for line in text.splitlines() if line.strip()]


def safe_name(title):
    """Make a title usable as a file name on both Windows and Linux."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", title).rstrip(". ")
    if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", name):
        name = "_" + name
    return name or "_"


def rename_pieces(titles_file, dry_run=False, force=False):
    """Rename the split MP3s next to titles_file, in order, one per line.

    The folder may hold pieces from several recordings.
    """
    folder = titles_file.parent
    found = []
    for p in folder.iterdir():
        m = re.fullmatch(r"(.+)_(\d{3,})\.mp3", p.name)
        if m:
            found.append((m[1], int(m[2]), p))
    if not found:
        raise RuntimeError(f"no split MP3s (..._001.mp3 etc.) in {folder}")
    # By recording name (chronological if date-stamped), then piece number.
    found.sort(key=lambda f: f[:2])
    pieces = [p for _, _, p in found]
    recordings = list(dict.fromkeys(stem for stem, _, _ in found))
    if len(recordings) > 1:
        print(f"Pieces from {len(recordings)} recordings, in this order: "
              + ", ".join(recordings))
    titles = read_titles(titles_file)
    if not titles:
        raise RuntimeError(f"no titles in {titles_file}")

    pairs = [(p, folder / (safe_name(t) + ".mp3")) for p, t in zip(pieces, titles)]
    for old, new in pairs:
        print(f"  {old.name}  ->  {new.name}")
    for p in pieces[len(titles):]:
        print(f"  {p.name}  ->  (no title)")
    for t in titles[len(pieces):]:
        print(f"  (no MP3)  ->  {t}")

    # Check everything first, so a problem doesn't leave the job half done.
    seen = set()
    for _, new in pairs:
        if new.name.lower() in seen:
            raise RuntimeError(f"two pieces would be named {new.name}; nothing renamed")
        seen.add(new.name.lower())
        if new.exists():
            raise RuntimeError(f"{new.name} already exists; nothing renamed")

    if len(pieces) != len(titles):
        print(f"WARNING: {len(pieces)} MP3s but {len(titles)} titles", flush=True)
        if not force and not dry_run:
            raise RuntimeError("nothing renamed; fix the titles or MP3s, or use "
                               "--force to rename as listed above")
    if dry_run:
        print("Dry run, nothing renamed.")
        return
    done = []
    try:
        for old, new in pairs:
            old.rename(new)
            done.append((old, new))
    except OSError as e:  # e.g. a file is open in a player
        for old, new in reversed(done):
            new.rename(old)
        raise RuntimeError(f"{e}; nothing renamed") from None
    print(f"Renamed {len(done)} files in {folder}")


def main():
    ap = argparse.ArgumentParser(
        description="Extract audio and split it into MP3s at the silences, "
                    "or rename the split MP3s from a .txt list of titles.")
    ap.add_argument("input", type=Path, help="video or audio file to split, or a .txt file with one title "
                         "per line to rename the split MP3s in its folder")
    ap.add_argument("-o", "--output", type=Path,
                    help="output folder (default: <input name>_split next to the input)")
    ap.add_argument("-s", "--silence", type=float, default=2.0,
                    help="shortest gap to split at, in seconds (default: %(default)s)")
    ap.add_argument("-t", "--threshold", type=float, default=-45.0,
                    help="level below which audio is silent, in dB (default: %(default)s)")
    ap.add_argument("-m", "--min-length", type=float, default=20.0,
                    help="skip pieces shorter than this many seconds (default: %(default)s)")
    ap.add_argument("-p", "--padding", type=float, default=0.2,
                    help="silence to keep around each piece, in seconds (default: %(default)s)")
    ap.add_argument("-q", "--quality", type=int, default=2, choices=range(10),
                    metavar="0-9", help="MP3 VBR quality, 0 is best (default: %(default)s)")
    ap.add_argument("-j", "--jobs", type=int,
                    default=max(1, min(4, (os.cpu_count() or 2) // 2)),
                    help="files to encode at the same time (default: %(default)s)")
    ap.add_argument("-n", "--dry-run", action="store_true",
                    help="only show what would be done, change nothing")
    ap.add_argument("--overwrite", action="store_true",
                    help="replace the results of an earlier run")
    ap.add_argument("--force", action="store_true",
                    help="rename even if the numbers of MP3s and titles differ")
    args = ap.parse_args()

    if args.silence <= 0 or args.padding < 0 or args.min_length < 0:
        ap.error("--silence must be positive; --padding and --min-length can't be negative")
    if args.jobs < 1:
        ap.error("--jobs must be at least 1")
    src = args.input.expanduser().resolve()
    if not src.is_file():
        sys.exit(f"error: file not found: {src}")
    if src.suffix.lower() == ".txt":
        rename_pieces(src, args.dry_run, args.force)
        return
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            sys.exit(f"error: {tool} not found on PATH; please install ffmpeg")
    out_dir = (args.output.expanduser().resolve() if args.output
               else src.with_name(src.stem + "_split"))

    # Pieces left by an earlier run, which would get mixed up with the new ones.
    piece_name = re.compile(re.escape(src.stem) + r"_\d{3,}\.mp3")
    old = ([p for p in out_dir.iterdir() if piece_name.fullmatch(p.name) and p != src]
           if out_dir.is_dir() else [])
    full = out_dir / f"{src.stem}_full.mp3"
    if (old or full.exists()) and not args.overwrite and not args.dry_run:
        sys.exit(f"error: {out_dir} already has results; use --overwrite to replace them")

    duration, is_video = probe(src)
    print(f"Input: {src} ({clock(duration)})")
    print("Looking for silences...")
    silences = find_silences(src, args.threshold, args.silence, duration)
    segments = find_segments(silences, duration)
    keep = [s for s in segments if s[1] - s[0] >= args.min_length]
    print(f"{len(silences)} silences, {len(keep)} pieces")
    for start, end in segments:
        if end - start < args.min_length:
            print(f"  skipping {end - start:.2f}s of sound at {clock(start)} "
                  "(shorter than --min-length)")
    if not keep:
        sys.exit("error: nothing to write; try a lower --threshold (e.g. -55) or --min-length")

    jobs = []
    if not args.dry_run:
        out_dir.mkdir(parents=True, exist_ok=True)
        for p in old:
            p.unlink()
        if is_video:
            print(f"  {full.name}  (all the audio)")
            jobs.append((src, full, args.quality))

    # Cut from the original, not the extracted MP3, to avoid encoding twice.
    pad = min(args.padding, args.silence / 2)  # so neighbours never overlap
    for i, (start, end) in enumerate(keep, 1):
        start, end = max(0.0, start - pad), min(duration, end + pad)
        name = f"{src.stem}_{i:03d}.mp3"
        print(f"  {name}  {clock(start)} - {clock(end)}  ({end - start:.1f}s)")
        jobs.append((src, out_dir / name, args.quality, start, end))
    if args.dry_run:
        print("Dry run, nothing written.")
        return
    print(f"Encoding {len(jobs)} files...", flush=True)
    encode_all(jobs, args.jobs)
    print(f"Done: {out_dir}")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError) as e:
        sys.exit(f"error: {e}")
    except KeyboardInterrupt:
        sys.exit("cancelled")

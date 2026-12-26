# audio-split

Extracts the audio from a video (or takes an audio file) and splits it into
separate MP3s at the silent gaps. It can then rename the pieces from a list of
titles. Handy for turning one long recording into individual songs.

It is a single Python script for Windows and Linux, with no Python packages to
install.

## Requirements

- Python 3.8 or newer
- `ffmpeg` and `ffprobe` on your PATH

| System | Install ffmpeg |
|---|---|
| Windows | `winget install Gyan.FFmpeg` |
| Debian / Ubuntu | `sudo apt install ffmpeg` |

On Windows, open a new terminal after installing. Check it with `ffmpeg -version`.

The examples below use `python`; on Linux you may need `python3`.

## 1. Split a recording

Preview the split first, without writing anything:

```
python audio_split.py "recording.mp4" --dry-run
```

Then run it for real:

```
python audio_split.py "recording.mp4"
```

The results go in a new folder next to the input:

```
recording_split/
  recording_full.mp3    all the audio (only if the input is a video)
  recording_001.mp3
  recording_002.mp3
  ...
```

If the folder already has results, the script stops. Use `--overwrite` to
replace them.

### If the split isn't right

| Problem | Try |
|---|---|
| Too many pieces | A longer gap: `-s 4` |
| Too few pieces | A shorter gap: `-s 1` |
| Gaps missed because of background noise | A higher threshold: `-t -35` |
| Quiet passages treated as silence | A lower threshold: `-t -55` |
| Short pieces missing | A lower minimum length: `-m 1` |

By default, **pieces shorter than 20 seconds are skipped**. The script lists
each one it skips.

## 2. Rename the pieces

Put a text file, such as `titles.txt`, in the folder with the split MP3s. Write
one title per line, in the same order as the pieces:

```
First Song
Second Song
Third Song
```

Preview the new names, then rename:

```
python audio_split.py "recording_split/titles.txt" --dry-run
python audio_split.py "recording_split/titles.txt"
```

- Blank lines are ignored, and the `_full.mp3` file is not renamed.
- If the numbers of MP3s and titles differ, the script warns you and stops. Use
  `--force` to rename the ones that pair up anyway.
- Characters that Windows doesn't allow in file names, such as `?` and `:`,
  become `_`.
- If two titles are the same, or a name is already taken, nothing is renamed.
- The folder can hold pieces from several recordings. They are taken in order of
  recording name, then piece number.

There is no undo, so check the preview first.

## Options

| Option | Default | Meaning |
|---|---|---|
| `-o`, `--output` | `<input name>_split` | Output folder |
| `-s`, `--silence` | `2` | Shortest gap to split at, in seconds |
| `-t`, `--threshold` | `-45` | Level below which audio counts as silent, in dB |
| `-m`, `--min-length` | `20` | Skip pieces shorter than this, in seconds |
| `-p`, `--padding` | `0.2` | Silence to keep around each piece, in seconds |
| `-q`, `--quality` | `2` | MP3 quality from 0 (best) to 9 (smallest) |
| `-j`, `--jobs` | half the CPU cores, up to 4 | Files to encode at the same time |
| `-n`, `--dry-run` | off | Show what would happen without changing anything |
| `--overwrite` | off | Replace the results of an earlier split |
| `--force` | off | Rename even if the numbers of MP3s and titles differ |

Run `python audio_split.py --help` to see these in the terminal.

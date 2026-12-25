---
name: video-edit
description: Edit video and audio files with ffmpeg through the bundled vedit.py script. Use to trim, cut, join, compress, add subtitles, change speed, extract or replace audio, make GIFs or thumbnails, or export for YouTube, Shorts, TikTok or Instagram.
license: MIT
compatibility: Requires Python 3.8+ and ffmpeg/ffprobe
metadata:
  author: Inams
  version: "1.0.0"
---

# Video editing with vedit.py

`scripts/vedit.py` sits in the same folder as this SKILL.md file. Run it with Python and pass the full path:

```
python "<this skill folder>/scripts/vedit.py" <command> [options]
```

When the power is installed, the script is at `~/.kiro/powers/installed/video-editor/skills/video-edit/scripts/vedit.py` (on Windows, `%USERPROFILE%\.kiro\powers\installed\video-editor\...`). On macOS and Linux, use `python3` if `python` isn't available. If the file isn't there, search for `vedit.py` under `~/.kiro`.

Each command prints JSON. Read `ok`, `output`, `error` and `warnings` from it. The exit code is 0 on success and 1 on failure.

## Step 1: Check the setup (first use in a session)

```
python vedit.py doctor
```

If `ffmpeg` or `ffprobe` shows an `error`, tell the user to install ffmpeg (`winget install Gyan.FFmpeg`, `brew install ffmpeg`, or `sudo apt install ffmpeg`), or to set `ffmpeg_path` and `ffprobe_path` in the config file.

## Step 2: Inspect the input

```
python vedit.py probe "clip.mp4"
```

This gives you the duration, resolution, fps, codecs and whether the file has audio.

## Step 3: Run the edit

Output goes next to the input file, or into `output_dir` from the config, as `<name>_<operation>.<ext>`. Existing files are never replaced. A counter is added instead (`_trim_1`). Use `-o <path>` to choose the name. Add `--dry-run` to any edit command to see the ffmpeg command without running it.

Times can be given in seconds (`90`, `12.5`) or as `MM:SS` or `HH:MM:SS(.ms)`.

| Task | Command |
|---|---|
| Trim (exact) | `trim in.mp4 --start 0:10 --end 0:45` |
| Trim by length | `trim in.mp4 --start 10 --duration 30` |
| Trim fast, no re-encode | `trim in.mp4 --start 10 --end 45 --copy` (cuts land on keyframes, so they may be off by a second or two) |
| Join clips | `join a.mp4 b.mp4 c.mp4` (re-encodes; handles different sizes and missing audio) |
| Join same-format clips fast | `join a.mp4 b.mp4 --copy` |
| Export for a platform | `export in.mp4 --preset shorts` |
| Change how the frame fits | `export in.mp4 --preset tiktok --fit crop` (`pad` = black bars, `crop` = fill and cut edges, `blur` = blurred background, `stretch`) |
| List presets | `presets` |
| Compress to a size | `compress in.mp4 --target-mb 25` |
| Compress by quality | `compress in.mp4 --crf 28 --max-height 720` |
| Burn in subtitles | `subtitles in.mp4 --subs captions.srt` |
| Attach subtitles as a track | `subtitles in.mp4 --subs captions.srt --mode soft --language eng` |
| Extract audio | `audio extract in.mp4 --format mp3` (`mp3`, `wav`, `aac`, `flac`) |
| Remove audio | `audio remove in.mp4` |
| Replace audio | `audio replace in.mp4 --audio-file music.mp3` (add `--keep-length` so the clip isn't cut to the shorter stream) |
| Normalize loudness | `audio normalize in.mp4` (-14 LUFS, the level YouTube and Spotify use) |
| Speed up / slow down | `speed in.mp4 --factor 2` (0.25 to 4; audio pitch is kept) |
| Thumbnail | `thumbnail in.mp4 --at 0:05 --width 1280` |
| GIF | `gif in.mp4 --start 3 --duration 4 --width 480 --fps 12` |

Built-in presets: `youtube-1080p`, `youtube-4k`, `shorts` (cut to 60 s), `tiktok`, `instagram-reel` (cut to 90 s), `instagram-square`, `twitter`, `web-720p`. Add `--allow-long` to keep a clip that's longer than the preset's limit.

## Multi-step edits

Chain commands by using one step's `output` as the next step's input. Example: "make a TikTok of 1:00 to 1:40 with captions":

1. `trim in.mp4 --start 1:00 --end 1:40`
2. `subtitles in_trim.mp4 --subs captions.srt`
3. `export in_trim_subbed.mp4 --preset tiktok`

Subtitle timings must match the trimmed clip, so burn subtitles after trimming only if the SRT was made for the trimmed section. Tell the user which intermediate files they can delete. Don't delete them yourself.

## Settings

```
python vedit.py config path    # where the config file is
python vedit.py config show    # current settings merged with defaults
python vedit.py config init    # create the file with defaults
```

The config is JSON. Any key you leave out falls back to the default. Keys:

- `ffmpeg_path`, `ffprobe_path`: the executables to use
- `output_dir`: where outputs go (`null` = next to the input)
- `overwrite`: replace existing outputs instead of numbering them (sources are always protected)
- `video`: `codec`, `crf`, `preset`, `pix_fmt`
- `audio`: `codec`, `bitrate`, `sample_rate`
- `subtitles`: `font`, `font_size`, `primary_color`, `outline_color` (ASS `&HAABBGGRR` format), `outline`, `margin_v`
- `gif`: `fps`, `width`
- `presets`: `{ "name": { "width", "height", "fps", "fit", "crf", "max_duration" } }`. Add your own here, or change the built-in ones.

## Troubleshooting

- `ffmpeg failed`: the last lines of ffmpeg's error log are in `error`. Common causes: the file has no audio stream (for `audio extract`/`normalize`), or the subtitle file isn't UTF-8.
- Burned-in subtitles show boxes instead of letters: set `subtitles.font` to a font that has those characters.
- `join --copy` gives a broken file: the clips differ in codec, resolution or fps. Run it without `--copy`.

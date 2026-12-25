# Video Editor

This power edits video and audio files on the user's machine with ffmpeg. It uses a bundled script, `vedit.py`, so you don't have to write ffmpeg commands by hand.

## What it covers

- Trimming, joining, speed changes
- Exporting for YouTube, Shorts, TikTok, Instagram, Twitter and the web, using presets
- Compressing to a target file size or quality
- Burning in or attaching subtitles (SRT, ASS, VTT)
- Extracting, removing, replacing and normalizing audio
- Thumbnails and GIFs

## Where to start

Use the `video-edit` skill. It explains how to find and run `vedit.py` and lists every command.

## Requirements

- Python 3.8 or later
- ffmpeg and ffprobe, on PATH or set in the config file

Run `vedit.py doctor` first if anything fails.

## Settings

Users change settings in `~/.kiro/video-editor/config.json`, or in the file named by the `KIRO_VIDEO_EDITOR_CONFIG` environment variable. `vedit.py config init` creates the file with defaults. See the steering file `conventions.md` for the editing rules this power follows.

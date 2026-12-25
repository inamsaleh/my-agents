# Video editing conventions

- Never overwrite or delete the user's source files. `vedit.py` writes new files with a suffix such as `_trim`, and you should keep it that way.
- Run `vedit.py probe <file>` before an edit when you need the duration, resolution or audio details. Don't guess them.
- Prefer `vedit.py` over raw ffmpeg. Use raw ffmpeg only for something vedit can't do. If you do, show the command to the user and write to a new file.
- For long renders (exports, compression, subtitles on videos over a few minutes), tell the user it may take a while before you start.
- After each edit, report the output path and anything from `warnings`. Mention the size change for compression.
- Paths with spaces must be quoted.
- Use the user's config settings. Don't change `~/.kiro/video-editor/config.json` unless the user asks you to, and show them the change.

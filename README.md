# my-agents

Kiro powers and agents you can install and configure. Each folder with a `plugin.json` is one power.

| Power | What it does | Needs |
|---|---|---|
| [video-editor](video-editor/) | Trims, joins, compresses and adds subtitles to videos. Also changes speed, handles audio, makes GIFs and thumbnails, and exports for YouTube, Shorts, TikTok and Instagram. | Python 3.8+, ffmpeg |
| [land-scout](land-scout/) | Screens US land before you buy or build. Give it an address or a map pin and it reports the flood zone, wetlands, soils and septic suitability, slope, Superfund sites, nearby EPA-regulated facilities and demographics, using free government data. It also lists the county links for zoning, title and utilities. | Python 3.8+, internet |
| [secure-coder](secure-coder/) | Writes secure code and finds and fixes vulnerabilities. It merges built-in rules with Semgrep, Bandit, Gitleaks, pip-audit and npm audit, numbers each finding, and asks before every fix. | Python 3.8+; the scanners are optional |

To install a power other than `video-editor`, put its name in the install commands below, e.g. `.\install.ps1 -Power land-scout` or `./install.sh land-scout`.

## Install

### Kiro CLI

```bash
git clone https://github.com/inamsaleh/my-agents.git
cd my-agents
```

Windows (PowerShell):

```powershell
.\install.ps1 -Power video-editor
```

macOS / Linux:

```bash
chmod +x install.sh
./install.sh video-editor
```

The script does four things:

- Runs `kiro-cli powers install` on the power folder.
- Copies the optional custom agent to `~/.kiro/agents/` (skip it with `-NoAgent` / `--no-agent`).
- Creates a default config file.
- Checks that ffmpeg works.

To install only the power, without the script:

```bash
kiro-cli powers install ./video-editor
```

### Kiro IDE

Open the **Powers** panel, choose **Add Custom Power**, then **Import power from GitHub**, and paste:

```
https://github.com/inamsaleh/my-agents/tree/main/video-editor
```

### Installing ffmpeg

- Windows: `winget install Gyan.FFmpeg`
- macOS: `brew install ffmpeg`
- Linux: `sudo apt install ffmpeg` (or your distro's package manager)

## Use

You can start the dedicated agent:

```bash
kiro-cli chat --agent video-editor
```

You can also mention video editing in any Kiro chat. The power turns on when it sees keywords like "video", "ffmpeg", "trim video", "subtitles" or "tiktok".

Example requests:

- "Cut `interview.mp4` from 2:15 to 3:40 and export it for Shorts."
- "Compress `demo.mov` to under 25 MB for Discord."
- "Burn `captions.srt` into `talk.mp4`."
- "Make a 4-second GIF of `clip.mp4` starting at 0:12."
- "Join `intro.mp4`, `main.mp4` and `outro.mp4`."

## Configure

Settings are in `~/.kiro/video-editor/config.json`. The installer creates this file. To use a different file, point the `KIRO_VIDEO_EDITOR_CONFIG` environment variable at it. Any key you leave out uses its default value. The full list is in [video-editor/config.example.json](video-editor/config.example.json).

```json
{
  "output_dir": "~/Videos/edits",
  "video": { "crf": 18, "preset": "slow" },
  "subtitles": { "font": "Montserrat", "font_size": 28 },
  "presets": {
    "my-channel": { "width": 2560, "height": 1440, "fps": 60, "fit": "pad", "crf": 18 }
  }
}
```

| Key | Default | Meaning |
|---|---|---|
| `ffmpeg_path`, `ffprobe_path` | `ffmpeg`, `ffprobe` | The programs to run, if they aren't on PATH |
| `output_dir` | `null` | Where results go. `null` puts them next to the input |
| `overwrite` | `false` | Replace older outputs instead of adding `_1`, `_2`. Source files are never replaced |
| `video` | x264, CRF 20, `medium` | Encoder settings. A lower CRF gives better quality and bigger files |
| `audio` | AAC 192k, 48 kHz | Audio encoder settings |
| `subtitles` | Arial 24, white text, black outline | Style for burned-in captions (colors use ASS `&HAABBGGRR`) |
| `gif` | 12 fps, 480 px | GIF defaults |
| `presets` | 8 platform presets | `width`, `height`, `fps`, `fit` (`pad`/`crop`/`blur`/`stretch`), `crf`, `max_duration` |

Inside Kiro, you can ask the agent to "show my video editor config." From a terminal, run:

```bash
python ~/.kiro/powers/installed/video-editor/skills/video-edit/scripts/vedit.py config show
```

## What's in a power

```
video-editor/
├── plugin.json                  # name, version, activation keywords
├── config.example.json          # every setting with its default
├── dev.kiro/
│   ├── INSTRUCTIONS.md          # overview Kiro reads when the power turns on
│   └── steering/conventions.md  # rules: never overwrite sources, probe first, ...
└── skills/video-edit/
    ├── SKILL.md                 # how the agent uses the script
    └── scripts/vedit.py         # the ffmpeg wrapper (standard library only)
agents/video-editor.json         # optional custom agent
```

`vedit.py` also works without Kiro. Run `python vedit.py --help` to see the commands.

## Safety

- Source files are never changed. Each edit writes a new file.
- The agent file pre-approves only `vedit.py` and `ffprobe` commands. Any other shell command asks you first.

## License

MIT

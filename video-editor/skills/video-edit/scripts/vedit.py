#!/usr/bin/env python3
"""vedit - small, safe ffmpeg wrapper used by the Kiro "video-editor" power.

Standard library only. Requires ffmpeg and ffprobe (on PATH or set in config).
Every command prints one JSON object on the last line of stdout:
  {"ok": true, "output": "...", ...}   or   {"ok": false, "error": "..."}

Inputs are never overwritten. Output files get a suffix like "_trim" and a
counter ("_trim_1") if the name is taken, unless config "overwrite" is true.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

VERSION = "1.0.0"

DEFAULT_CONFIG: dict = {
    "ffmpeg_path": "ffmpeg",
    "ffprobe_path": "ffprobe",
    "output_dir": None,          # null = same folder as the input file
    "overwrite": False,
    "video": {"codec": "libx264", "crf": 20, "preset": "medium", "pix_fmt": "yuv420p"},
    "audio": {"codec": "aac", "bitrate": "192k", "sample_rate": 48000},
    "subtitles": {
        "font": "Arial",
        "font_size": 24,
        "primary_color": "&H00FFFFFF",   # ASS colour: &HAABBGGRR (white)
        "outline_color": "&H00000000",   # black
        "outline": 2,
        "margin_v": 40,
    },
    "gif": {"fps": 12, "width": 480},
    "presets": {
        "youtube-1080p": {"width": 1920, "height": 1080, "fps": 30, "fit": "pad", "crf": 20},
        "youtube-4k": {"width": 3840, "height": 2160, "fps": 30, "fit": "pad", "crf": 18},
        "shorts": {"width": 1080, "height": 1920, "fps": 30, "fit": "blur", "crf": 21, "max_duration": 60},
        "tiktok": {"width": 1080, "height": 1920, "fps": 30, "fit": "blur", "crf": 21},
        "instagram-reel": {"width": 1080, "height": 1920, "fps": 30, "fit": "blur", "crf": 21, "max_duration": 90},
        "instagram-square": {"width": 1080, "height": 1080, "fps": 30, "fit": "crop", "crf": 21},
        "twitter": {"width": 1280, "height": 720, "fps": 30, "fit": "pad", "crf": 23},
        "web-720p": {"width": 1280, "height": 720, "fps": 30, "fit": "pad", "crf": 24},
    },
}

ENV_CONFIG = "KIRO_VIDEO_EDITOR_CONFIG"
USER_CONFIG = Path.home() / ".kiro" / "video-editor" / "config.json"


class VeditError(Exception):
    pass


# ----------------------------------------------------------------- config

def deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def config_path(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).expanduser()
    if os.environ.get(ENV_CONFIG):
        return Path(os.environ[ENV_CONFIG]).expanduser()
    return USER_CONFIG


def load_config(explicit: str | None) -> tuple[dict, Path, bool]:
    path = config_path(explicit)
    if path.is_file():
        try:
            user = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            raise VeditError(f"config file {path} is not valid JSON: {e}")
        return deep_merge(DEFAULT_CONFIG, user), path, True
    if explicit:
        raise VeditError(f"config file not found: {path}")
    return copy.deepcopy(DEFAULT_CONFIG), path, False


# ----------------------------------------------------------------- helpers

def parse_time(value: str | float | None) -> float | None:
    """Accept 90, 90.5, 1:30, 01:02:03.5 -> seconds."""
    if value is None:
        return None
    s = str(value).strip()
    try:
        parts = [float(p) for p in s.split(":")]
    except ValueError:
        raise VeditError(f"bad time value: {value!r} (use seconds or HH:MM:SS)")
    if len(parts) > 3 or any(p < 0 for p in parts):
        raise VeditError(f"bad time value: {value!r}")
    secs = 0.0
    for p in parts:
        secs = secs * 60 + p
    return secs


def fmt_time(seconds: float) -> str:
    return f"{seconds:.3f}"


def require_input(path: str) -> Path:
    p = Path(path).expanduser()
    if not p.is_file():
        raise VeditError(f"input file not found: {p}")
    return p.resolve()


def output_path(cfg: dict, src: Path, suffix: str, ext: str | None, explicit: str | None) -> Path:
    if explicit:
        out = Path(explicit).expanduser()
        if not out.is_absolute():
            base = Path(cfg["output_dir"]).expanduser() if cfg.get("output_dir") else Path.cwd()
            out = base / out
    else:
        folder = Path(cfg["output_dir"]).expanduser() if cfg.get("output_dir") else src.parent
        out = folder / f"{src.stem}_{suffix}{ext or src.suffix}"
    out = out.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    if out == src:
        raise VeditError("output path is the same as the input; refusing to overwrite the source")
    if out.exists() and not cfg.get("overwrite"):
        n = 1
        while True:
            cand = out.with_name(f"{out.stem}_{n}{out.suffix}")
            if not cand.exists():
                out = cand
                break
            n += 1
    return out


def tool(cfg: dict, name: str) -> str:
    exe = cfg.get(f"{name}_path") or name
    found = shutil.which(exe)
    if not found:
        raise VeditError(f"{name} not found ('{exe}'). Install ffmpeg or set {name}_path in the config.")
    return found


def run_ffmpeg(cfg: dict, args: list[str], dry_run: bool, cwd: str | None = None) -> list[str]:
    cmd = [tool(cfg, "ffmpeg"), "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *args]
    if dry_run:
        return cmd
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        tail = "\n".join(proc.stderr.strip().splitlines()[-15:])
        raise VeditError(f"ffmpeg failed (exit {proc.returncode}):\n{tail}")
    return cmd


def probe(cfg: dict, path: Path) -> dict:
    cmd = [tool(cfg, "ffprobe"), "-v", "error", "-print_format", "json",
           "-show_format", "-show_streams", str(path)]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise VeditError(f"ffprobe could not read {path}: {proc.stderr.strip()}")
    data = json.loads(proc.stdout or "{}")
    fmt = data.get("format", {})
    v = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"
              and not s.get("disposition", {}).get("attached_pic")), None)
    a = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)
    subs = [s for s in data.get("streams", []) if s.get("codec_type") == "subtitle"]
    info: dict = {
        "file": str(path),
        "duration": round(float(fmt.get("duration", 0) or 0), 3),
        "size_mb": round(int(fmt.get("size", 0) or 0) / 1_048_576, 2),
        "container": fmt.get("format_name"),
        "bitrate_kbps": round(int(fmt.get("bit_rate", 0) or 0) / 1000),
        "video": None,
        "audio": None,
        "subtitle_streams": len(subs),
    }
    if v:
        fps = 0.0
        rate = v.get("avg_frame_rate") or v.get("r_frame_rate") or "0/1"
        try:
            num, den = rate.split("/")
            fps = round(float(num) / float(den), 3) if float(den) else 0.0
        except (ValueError, ZeroDivisionError):
            pass
        w, h = int(v.get("width", 0)), int(v.get("height", 0))
        rot = 0
        for sd in v.get("side_data_list", []) or []:
            if "rotation" in sd:
                rot = int(sd["rotation"])
        if abs(rot) in (90, 270):
            w, h = h, w
        info["video"] = {"codec": v.get("codec_name"), "width": w, "height": h, "fps": fps,
                         "pix_fmt": v.get("pix_fmt"), "rotation": rot}
    if a:
        info["audio"] = {"codec": a.get("codec_name"), "channels": a.get("channels"),
                         "sample_rate": int(a.get("sample_rate", 0) or 0)}
    return info


def video_encode_args(cfg: dict, crf: int | None = None) -> list[str]:
    v = cfg["video"]
    return ["-c:v", v["codec"], "-crf", str(crf if crf is not None else v["crf"]),
            "-preset", v["preset"], "-pix_fmt", v["pix_fmt"]]


def audio_encode_args(cfg: dict) -> list[str]:
    a = cfg["audio"]
    return ["-c:a", a["codec"], "-b:a", a["bitrate"], "-ar", str(a["sample_rate"])]


def mp4_flags(out: Path) -> list[str]:
    return ["-movflags", "+faststart"] if out.suffix.lower() in (".mp4", ".mov", ".m4v") else []


def fit_filter(w: int, h: int, fit: str, fps: float | None) -> tuple[str, bool]:
    """Return (filter, is_complex). Output label [v] for complex graphs."""
    tail = f",fps={fps}" if fps else ""
    if fit == "pad":
        return (f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
                f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1{tail},format=yuv420p", False)
    if fit == "crop":
        return (f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1{tail},format=yuv420p", False)
    if fit == "stretch":
        return f"scale={w}:{h},setsar=1{tail},format=yuv420p", False
    if fit == "blur":
        return (f"[0:v]split=2[bg][fg];"
                f"[bg]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},boxblur=20:2[bgb];"
                f"[fg]scale={w}:{h}:force_original_aspect_ratio=decrease[fgs];"
                f"[bgb][fgs]overlay=(W-w)/2:(H-h)/2,setsar=1{tail},format=yuv420p[v]", True)
    raise VeditError(f"unknown fit mode {fit!r} (use pad, crop, blur or stretch)")


def result(**kw) -> dict:
    return {"ok": True, **kw}


# ----------------------------------------------------------------- commands

def cmd_doctor(cfg, args, cfg_path, cfg_exists):
    out = {"vedit_version": VERSION, "python": sys.version.split()[0],
           "config_file": str(cfg_path), "config_file_exists": cfg_exists}
    for name in ("ffmpeg", "ffprobe"):
        try:
            exe = tool(cfg, name)
            first = subprocess.run([exe, "-version"], capture_output=True, text=True).stdout.splitlines()[0]
            out[name] = {"path": exe, "version": first}
        except (VeditError, IndexError, OSError) as e:
            out[name] = {"error": str(e)}
    ok = all("path" in out[n] for n in ("ffmpeg", "ffprobe"))
    return {"ok": ok, **out}


def cmd_config(cfg, args, cfg_path, cfg_exists):
    if args.action == "show":
        return result(config_file=str(cfg_path), config_file_exists=cfg_exists, config=cfg)
    if args.action == "path":
        return result(config_file=str(cfg_path), config_file_exists=cfg_exists)
    if args.action == "init":
        if cfg_path.exists() and not args.force:
            return result(config_file=str(cfg_path), created=False,
                          note="config already exists; use --force to replace it with defaults")
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        cfg_path.write_text(json.dumps(DEFAULT_CONFIG, indent=2) + "\n", encoding="utf-8")
        return result(config_file=str(cfg_path), created=True)
    raise VeditError(f"unknown config action {args.action}")


def cmd_presets(cfg, args, *_):
    return result(presets=cfg["presets"])


def cmd_probe(cfg, args, *_):
    return result(**probe(cfg, require_input(args.input)))


def cmd_trim(cfg, args, *_):
    src = require_input(args.input)
    start = parse_time(args.start) or 0.0
    end = parse_time(args.end)
    dur = parse_time(args.duration)
    if end is not None and dur is not None:
        raise VeditError("use --end or --duration, not both")
    if end is not None:
        if end <= start:
            raise VeditError("--end must be after --start")
        dur = end - start
    out = output_path(cfg, src, "trim", None, args.output)
    a = ["-ss", fmt_time(start), "-i", str(src)]
    if dur is not None:
        a += ["-t", fmt_time(dur)]
    if args.copy:
        a += ["-map", "0", "-c", "copy", "-avoid_negative_ts", "make_zero"]
    else:
        a += ["-map", "0:v?", "-map", "0:a?", *video_encode_args(cfg), *audio_encode_args(cfg)]
    a += [*mp4_flags(out), str(out)]
    cmd = run_ffmpeg(cfg, a, args.dry_run)
    return result(output=str(out), start=start, duration=dur, mode="copy" if args.copy else "re-encode",
                  **({"command": cmd} if args.dry_run else {}))


def cmd_join(cfg, args, *_):
    srcs = [require_input(p) for p in args.inputs]
    if len(srcs) < 2:
        raise VeditError("join needs at least two input files")
    out = output_path(cfg, srcs[0], "joined", None, args.output)
    if args.copy:
        tmp = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8")
        with tmp:
            for s in srcs:
                tmp.write("file '" + str(s).replace("'", "'\\''") + "'\n")
        try:
            cmd = run_ffmpeg(cfg, ["-f", "concat", "-safe", "0", "-i", tmp.name, "-c", "copy",
                                   *mp4_flags(out), str(out)], args.dry_run)
        finally:
            os.unlink(tmp.name)
        return result(output=str(out), inputs=[str(s) for s in srcs], mode="copy",
                      **({"command": cmd} if args.dry_run else {}))

    infos = [probe(cfg, s) for s in srcs]
    if any(i["video"] is None for i in infos):
        raise VeditError("every input to join must contain video")
    first = infos[0]["video"]
    w = args.width or first["width"]
    h = args.height or first["height"]
    w, h = w - w % 2, h - h % 2
    fps = args.fps or (first["fps"] if first["fps"] and first["fps"] <= 120 else 30)
    sr = cfg["audio"]["sample_rate"]
    in_args: list[str] = []
    for s in srcs:
        in_args += ["-i", str(s)]
    extra = len(srcs)
    parts, labels = [], []
    for i, info in enumerate(infos):
        parts.append(f"[{i}:v]scale={w}:{h}:force_original_aspect_ratio=decrease,"
                     f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps},format=yuv420p[v{i}]")
        if info["audio"]:
            parts.append(f"[{i}:a]aresample={sr},aformat=channel_layouts=stereo[a{i}]")
            labels.append(f"[v{i}][a{i}]")
        else:
            in_args += ["-f", "lavfi", "-t", fmt_time(info["duration"]),
                        "-i", f"anullsrc=channel_layout=stereo:sample_rate={sr}"]
            labels.append(f"[v{i}][{extra}:a]")
            extra += 1
    graph = ";".join(parts) + ";" + "".join(labels) + f"concat=n={len(srcs)}:v=1:a=1[v][a]"
    cmd = run_ffmpeg(cfg, [*in_args, "-filter_complex", graph, "-map", "[v]", "-map", "[a]",
                           *video_encode_args(cfg), *audio_encode_args(cfg), *mp4_flags(out), str(out)],
                     args.dry_run)
    return result(output=str(out), inputs=[str(s) for s in srcs], mode="re-encode",
                  width=w, height=h, fps=fps, **({"command": cmd} if args.dry_run else {}))


def cmd_export(cfg, args, *_):
    src = require_input(args.input)
    presets = cfg["presets"]
    if args.preset not in presets:
        raise VeditError(f"unknown preset {args.preset!r}. Available: {', '.join(sorted(presets))}")
    p = dict(presets[args.preset])
    if args.fit:
        p["fit"] = args.fit
    w, h = int(p["width"]), int(p["height"])
    fit = p.get("fit", "pad")
    fps = p.get("fps")
    info = probe(cfg, src)
    if info["video"] is None:
        raise VeditError("input has no video stream")
    flt, complex_graph = fit_filter(w, h, fit, fps)
    out = output_path(cfg, src, args.preset, ".mp4", args.output)
    a = ["-i", str(src)]
    warnings = []
    max_d = p.get("max_duration")
    if max_d and info["duration"] > max_d:
        if args.allow_long:
            warnings.append(f"duration {info['duration']}s is over the {max_d}s limit for {args.preset}")
        else:
            a += ["-t", fmt_time(max_d)]
            warnings.append(f"cut to the first {max_d}s ({args.preset} limit); use --allow-long to keep it all")
    if complex_graph:
        a += ["-filter_complex", flt, "-map", "[v]", "-map", "0:a?"]
    else:
        a += ["-vf", flt, "-map", "0:v:0", "-map", "0:a?"]
    a += [*video_encode_args(cfg, p.get("crf")), *audio_encode_args(cfg), *mp4_flags(out), str(out)]
    cmd = run_ffmpeg(cfg, a, args.dry_run)
    return result(output=str(out), preset=args.preset, width=w, height=h, fit=fit, warnings=warnings,
                  **({"command": cmd} if args.dry_run else {}))


def cmd_compress(cfg, args, *_):
    src = require_input(args.input)
    info = probe(cfg, src)
    out = output_path(cfg, src, "compressed", ".mp4", args.output)
    scale = []
    if args.max_height and info["video"] and info["video"]["height"] > args.max_height:
        scale = ["-vf", f"scale=-2:{args.max_height}"]
    v = cfg["video"]
    if args.target_mb:
        dur = info["duration"]
        if dur <= 0:
            raise VeditError("cannot read duration; use --crf instead of --target-mb")
        audio_kbps = 128 if info["audio"] else 0
        total_kbps = args.target_mb * 8 * 1024 / dur * 0.97    # 3% container overhead
        video_kbps = int(total_kbps - audio_kbps)
        if video_kbps < 100:
            raise VeditError(f"{args.target_mb} MB is too small for {dur:.0f}s of video "
                             f"(would be {video_kbps} kbps). Pick a bigger target or trim first.")
        passlog = os.path.join(tempfile.gettempdir(), f"vedit2pass_{os.getpid()}")
        common = ["-i", str(src), *scale, "-c:v", v["codec"], "-b:v", f"{video_kbps}k",
                  "-preset", v["preset"], "-pix_fmt", v["pix_fmt"], "-passlogfile", passlog]
        try:
            cmd1 = run_ffmpeg(cfg, [*common, "-pass", "1", "-an", "-f", "mp4", os.devnull], args.dry_run)
            audio = ["-c:a", "aac", "-b:a", "128k"] if info["audio"] else ["-an"]
            cmd2 = run_ffmpeg(cfg, [*common, "-pass", "2", *audio, *mp4_flags(out), str(out)], args.dry_run)
        finally:
            for f in Path(tempfile.gettempdir()).glob(f"vedit2pass_{os.getpid()}*"):
                try:
                    f.unlink()
                except OSError:
                    pass
        res = result(output=str(out), mode="target-size", target_mb=args.target_mb, video_kbps=video_kbps)
        if args.dry_run:
            res["command"] = [cmd1, cmd2]
    else:
        crf = args.crf if args.crf is not None else 28
        cmd = run_ffmpeg(cfg, ["-i", str(src), *scale, *video_encode_args(cfg, crf),
                               "-c:a", "aac", "-b:a", "128k", *mp4_flags(out), str(out)], args.dry_run)
        res = result(output=str(out), mode="crf", crf=crf)
        if args.dry_run:
            res["command"] = cmd
    if not args.dry_run:
        res["size_before_mb"] = info["size_mb"]
        res["size_after_mb"] = round(out.stat().st_size / 1_048_576, 2)
    return res


def ass_style(cfg: dict) -> str:
    s = cfg["subtitles"]
    return (f"FontName={s['font']},FontSize={s['font_size']},PrimaryColour={s['primary_color']},"
            f"OutlineColour={s['outline_color']},Outline={s['outline']},BorderStyle=1,MarginV={s['margin_v']}")


def cmd_subtitles(cfg, args, *_):
    src = require_input(args.input)
    subs = require_input(args.subs)
    if subs.suffix.lower() not in (".srt", ".ass", ".vtt"):
        raise VeditError("subtitle file must be .srt, .ass or .vtt")
    if args.mode == "soft":
        out = output_path(cfg, src, "subs", ".mkv" if src.suffix.lower() == ".mkv" else ".mp4", args.output)
        scodec = "srt" if out.suffix == ".mkv" else "mov_text"
        cmd = run_ffmpeg(cfg, ["-i", str(src), "-i", str(subs), "-map", "0:v?", "-map", "0:a?", "-map", "1:0",
                               "-c:v", "copy", "-c:a", "copy", "-c:s", scodec,
                               "-metadata:s:s:0", f"language={args.language}", *mp4_flags(out), str(out)],
                         args.dry_run)
        return result(output=str(out), mode="soft", **({"command": cmd} if args.dry_run else {}))

    # Burn-in. The subtitles filter is picky about Windows paths, so copy the
    # subtitle file into a temp folder and run ffmpeg from there by bare name.
    out = output_path(cfg, src, "subbed", ".mp4", args.output)
    with tempfile.TemporaryDirectory() as tmpdir:
        local = "subs" + subs.suffix.lower()
        shutil.copyfile(subs, os.path.join(tmpdir, local))
        vf = f"subtitles={local}"
        if subs.suffix.lower() != ".ass":
            vf += f":force_style='{ass_style(cfg)}'"
        cmd = run_ffmpeg(cfg, ["-i", str(src), "-vf", vf, "-map", "0:v:0", "-map", "0:a?",
                               *video_encode_args(cfg), "-c:a", "copy", *mp4_flags(out), str(out)],
                         args.dry_run, cwd=tmpdir)
    return result(output=str(out), mode="burn", **({"command": cmd} if args.dry_run else {}))


AUDIO_FORMATS = {
    "mp3": (".mp3", ["-c:a", "libmp3lame", "-q:a", "2"]),
    "wav": (".wav", ["-c:a", "pcm_s16le"]),
    "aac": (".m4a", ["-c:a", "aac", "-b:a", "192k"]),
    "flac": (".flac", ["-c:a", "flac"]),
}


def cmd_audio(cfg, args, *_):
    src = require_input(args.input)
    if args.action == "extract":
        ext, codec = AUDIO_FORMATS[args.format]
        out = output_path(cfg, src, "audio", ext, args.output)
        cmd = run_ffmpeg(cfg, ["-i", str(src), "-vn", "-map", "0:a:0", *codec, str(out)], args.dry_run)
    elif args.action == "remove":
        out = output_path(cfg, src, "muted", None, args.output)
        cmd = run_ffmpeg(cfg, ["-i", str(src), "-map", "0:v", "-c", "copy", "-an", *mp4_flags(out), str(out)],
                         args.dry_run)
    elif args.action == "replace":
        if not args.audio_file:
            raise VeditError("audio replace needs --audio-file")
        aud = require_input(args.audio_file)
        out = output_path(cfg, src, "newaudio", None, args.output)
        a = ["-i", str(src), "-i", str(aud), "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
             *audio_encode_args(cfg)]
        if not args.keep_length:
            a += ["-shortest"]
        cmd = run_ffmpeg(cfg, [*a, *mp4_flags(out), str(out)], args.dry_run)
    elif args.action == "normalize":
        out = output_path(cfg, src, "normalized", None, args.output)
        cmd = run_ffmpeg(cfg, ["-i", str(src), "-map", "0:v?", "-map", "0:a", "-c:v", "copy",
                               "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", *audio_encode_args(cfg),
                               *mp4_flags(out), str(out)], args.dry_run)
    else:
        raise VeditError(f"unknown audio action {args.action}")
    return result(output=str(out), action=args.action, **({"command": cmd} if args.dry_run else {}))


def cmd_speed(cfg, args, *_):
    src = require_input(args.input)
    f = args.factor
    if not 0.25 <= f <= 4:
        raise VeditError("speed factor must be between 0.25 and 4")
    info = probe(cfg, src)
    out = output_path(cfg, src, f"x{f:g}", None, args.output)
    a = ["-i", str(src), "-filter:v", f"setpts=PTS/{f}"]
    if info["audio"]:
        # atempo accepts 0.5-2.0 per instance; chain for wider ranges.
        chain, rem = [], f
        while rem > 2.0:
            chain.append("atempo=2.0"); rem /= 2.0
        while rem < 0.5:
            chain.append("atempo=0.5"); rem /= 0.5
        chain.append(f"atempo={rem:.6f}")
        a += ["-filter:a", ",".join(chain), *audio_encode_args(cfg)]
    a += [*video_encode_args(cfg), *mp4_flags(out), str(out)]
    cmd = run_ffmpeg(cfg, a, args.dry_run)
    return result(output=str(out), factor=f, **({"command": cmd} if args.dry_run else {}))


def cmd_thumbnail(cfg, args, *_):
    src = require_input(args.input)
    at = parse_time(args.at) or 0.0
    out = output_path(cfg, src, "thumb", ".jpg" if args.format == "jpg" else ".png", args.output)
    a = ["-ss", fmt_time(at), "-i", str(src), "-frames:v", "1"]
    if args.width:
        a += ["-vf", f"scale={args.width}:-2"]
    if args.format == "jpg":
        a += ["-q:v", "2"]
    cmd = run_ffmpeg(cfg, [*a, str(out)], args.dry_run)
    return result(output=str(out), at=at, **({"command": cmd} if args.dry_run else {}))


def cmd_gif(cfg, args, *_):
    src = require_input(args.input)
    start = parse_time(args.start) or 0.0
    dur = parse_time(args.duration) or 5.0
    fps = args.fps or cfg["gif"]["fps"]
    width = args.width or cfg["gif"]["width"]
    out = output_path(cfg, src, "clip", ".gif", args.output)
    graph = (f"fps={fps},scale={width}:-1:flags=lanczos,split[s0][s1];"
             f"[s0]palettegen=max_colors=128[p];[s1][p]paletteuse=dither=bayer")
    cmd = run_ffmpeg(cfg, ["-ss", fmt_time(start), "-t", fmt_time(dur), "-i", str(src),
                           "-filter_complex", graph, "-loop", "0", str(out)], args.dry_run)
    return result(output=str(out), start=start, duration=dur, fps=fps, width=width,
                  **({"command": cmd} if args.dry_run else {}))


# ----------------------------------------------------------------- CLI

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="vedit", description="Safe ffmpeg wrapper for the Kiro video-editor power.")
    p.add_argument("--config", help=f"config file (default: ${ENV_CONFIG} or {USER_CONFIG})")
    p.add_argument("--version", action="version", version=f"vedit {VERSION}")
    sub = p.add_subparsers(dest="command", required=True)

    def add(name, fn, help_, output=True, dry=True):
        sp = sub.add_parser(name, help=help_)
        sp.set_defaults(fn=fn)
        if output:
            sp.add_argument("-o", "--output", help="output file (default: <input>_<op>.<ext>)")
        if dry:
            sp.add_argument("--dry-run", action="store_true", help="print the ffmpeg command without running it")
        return sp

    add("doctor", cmd_doctor, "check ffmpeg, ffprobe and the config file", output=False, dry=False)
    sp = add("config", cmd_config, "show or create the config file", output=False, dry=False)
    sp.add_argument("action", choices=["show", "path", "init"])
    sp.add_argument("--force", action="store_true", help="with init: replace an existing config")
    add("presets", cmd_presets, "list export presets", output=False, dry=False)
    sp = add("probe", cmd_probe, "show duration, resolution, codecs", output=False, dry=False)
    sp.add_argument("input")

    sp = add("trim", cmd_trim, "cut a section")
    sp.add_argument("input")
    sp.add_argument("--start", default="0", help="start time (seconds or HH:MM:SS)")
    sp.add_argument("--end", help="end time")
    sp.add_argument("--duration", help="length instead of --end")
    sp.add_argument("--copy", action="store_true", help="fast stream copy (cuts land on keyframes)")

    sp = add("join", cmd_join, "join clips end to end")
    sp.add_argument("inputs", nargs="+")
    sp.add_argument("--copy", action="store_true", help="fast concat; clips must share codec/resolution")
    sp.add_argument("--width", type=int)
    sp.add_argument("--height", type=int)
    sp.add_argument("--fps", type=float)

    sp = add("export", cmd_export, "render with a platform preset")
    sp.add_argument("input")
    sp.add_argument("--preset", required=True)
    sp.add_argument("--fit", choices=["pad", "crop", "blur", "stretch"], help="override the preset's fit mode")
    sp.add_argument("--allow-long", action="store_true", help="don't cut to the preset's max_duration")

    sp = add("compress", cmd_compress, "shrink file size")
    sp.add_argument("input")
    g = sp.add_mutually_exclusive_group()
    g.add_argument("--target-mb", type=float, help="aim for this file size (two-pass)")
    g.add_argument("--crf", type=int, help="quality 18 (best) to 32 (smallest); default 28")
    sp.add_argument("--max-height", type=int, help="downscale to this height if larger, e.g. 720")

    sp = add("subtitles", cmd_subtitles, "burn in or attach subtitles")
    sp.add_argument("input")
    sp.add_argument("--subs", required=True, help=".srt, .ass or .vtt file")
    sp.add_argument("--mode", choices=["burn", "soft"], default="burn")
    sp.add_argument("--language", default="eng", help="soft subtitles language tag")

    sp = add("audio", cmd_audio, "extract, remove, replace or normalize audio")
    sp.add_argument("action", choices=["extract", "remove", "replace", "normalize"])
    sp.add_argument("input")
    sp.add_argument("--format", choices=sorted(AUDIO_FORMATS), default="mp3", help="for extract")
    sp.add_argument("--audio-file", help="for replace")
    sp.add_argument("--keep-length", action="store_true", help="for replace: don't cut to the shorter stream")

    sp = add("speed", cmd_speed, "speed up or slow down")
    sp.add_argument("input")
    sp.add_argument("--factor", type=float, required=True, help="2 = twice as fast, 0.5 = half speed")

    sp = add("thumbnail", cmd_thumbnail, "save one frame as an image")
    sp.add_argument("input")
    sp.add_argument("--at", default="0", help="time of the frame")
    sp.add_argument("--width", type=int)
    sp.add_argument("--format", choices=["jpg", "png"], default="jpg")

    sp = add("gif", cmd_gif, "make a GIF from a section")
    sp.add_argument("input")
    sp.add_argument("--start", default="0")
    sp.add_argument("--duration", default="5")
    sp.add_argument("--fps", type=int)
    sp.add_argument("--width", type=int)
    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    try:
        cfg, cfg_path, cfg_exists = load_config(args.config)
        res = args.fn(cfg, args, cfg_path, cfg_exists)
    except VeditError as e:
        res = {"ok": False, "error": str(e)}
    except KeyboardInterrupt:
        res = {"ok": False, "error": "interrupted"}
    print(json.dumps(res, indent=2, default=str))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())

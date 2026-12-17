"""Non-destructive timeline editor: project model, validation and export.

A project is a small JSON document kept under ``<data>/editor``. It stores
the *decision* (which clip, which range, which order, what volume, which
titles), never a copy of the media, so editing a project never rewrites a
generated clip. Export is the only step that produces a new file, and it
does so with one ffmpeg pass.

Scope on purpose: one video track built from trimmed clips, an audio track
mixed under it, and text titles. That covers cutting, reordering, sound and
captions — the parts a generated clip needs before it is published.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any

FPS = 24
MAX_CLIPS = 200
MAX_TITLES = 50
MAX_DURATION = 3600.0
MIN_CLIP_SECONDS = 0.2

ASPECTS = ("16:9", "9:16", "1:1", "21:9", "4:3", "3:4")
QUALITIES = (352, 480, 608, 736, 768, 1088)

_ID = re.compile(r"[0-9a-f]{32}")
_JOB_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")

MEDIA_SUFFIXES = (".mp4", ".mov", ".mkv", ".webm", ".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg")


class EditorError(ValueError):
    """A request the editor can explain and refuse."""


def _now() -> float:
    return time.time()


def _new_id() -> str:
    return uuid.uuid4().hex


def _finite(value: Any, field: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise EditorError(f"Invalid {field}") from None
    if not math.isfinite(number):
        raise EditorError(f"Invalid {field}")
    return number


def _text(value: Any, field: str, limit: int) -> str:
    if not isinstance(value, str):
        raise EditorError(f"Invalid {field}")
    cleaned = value.strip()
    if not cleaned:
        raise EditorError(f"{field} cannot be empty")
    return cleaned[:limit]


def _ffmpeg() -> str:
    binary = shutil.which("ffmpeg")
    if not binary:
        raise EditorError("ffmpeg was not found on PATH")
    return binary


def _ffprobe() -> str:
    binary = shutil.which("ffprobe")
    if not binary:
        raise EditorError("ffprobe was not found on PATH")
    return binary


def probe(path: Path) -> dict[str, Any]:
    """Stream and container facts for one media file."""
    try:
        result = subprocess.run(
            [_ffprobe(), "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise EditorError(f"Could not read the media file: {exc}") from exc
    if result.returncode:
        raise EditorError("Could not read the media file")
    try:
        info = json.loads(result.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise EditorError("Could not read the media file") from exc
    duration = _finite((info.get("format") or {}).get("duration", 0), "media duration")
    if duration <= 0:
        raise EditorError("The media file reports no duration")
    streams = info.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    return {
        "duration": round(duration, 3),
        "has_video": video is not None,
        "has_audio": audio is not None,
        "width": int(video.get("width") or 0) if video else 0,
        "height": int(video.get("height") or 0) if video else 0,
    }


# --------------------------------------------------------------------------- #
# storage
# --------------------------------------------------------------------------- #

def projects_dir(data_dir: Path) -> Path:
    folder = Path(data_dir) / "editor"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def exports_dir(data_dir: Path) -> Path:
    folder = Path(data_dir) / "editor_exports"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _project_path(data_dir: Path, project_id: str) -> Path:
    if not _ID.fullmatch(str(project_id or "")):
        raise EditorError("Invalid project")
    return projects_dir(data_dir) / f"{project_id}.json"


def _write(path: Path, project: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(project, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(temp, path)


def new_project(name: str = "Untitled", aspect: str = "16:9", quality: int | str = 736) -> dict[str, Any]:
    if aspect not in ASPECTS:
        raise EditorError("Unsupported aspect ratio")
    try:
        short_edge = int(quality)
    except (TypeError, ValueError):
        raise EditorError("Unsupported resolution") from None
    if short_edge not in QUALITIES:
        raise EditorError("Unsupported resolution")
    now = _now()
    return {
        "id": _new_id(),
        "name": _text(name, "Project name", 120),
        "aspect": aspect,
        "quality": short_edge,
        "created_at": now,
        "updated_at": now,
        "clips": [],
        "audio": [],
        "titles": [],
    }


def save(data_dir: Path, project: dict[str, Any]) -> dict[str, Any]:
    project["updated_at"] = _now()
    _write(_project_path(data_dir, project["id"]), project)
    return project


def load(data_dir: Path, project_id: str) -> dict[str, Any]:
    path = _project_path(data_dir, project_id)
    if not path.is_file():
        raise EditorError("Project not found")
    try:
        project = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise EditorError("Project file is unreadable") from exc
    if not isinstance(project, dict) or project.get("id") != project_id:
        raise EditorError("Project file is unreadable")
    return project


def list_projects(data_dir: Path) -> list[dict[str, Any]]:
    out = []
    for path in sorted(projects_dir(data_dir).glob("*.json")):
        try:
            project = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(project, dict) or not _ID.fullmatch(str(project.get("id") or "")):
            continue
        out.append({
            "id": project["id"],
            "name": project.get("name") or "Untitled",
            "aspect": project.get("aspect"),
            "quality": project.get("quality"),
            "clip_count": len(project.get("clips") or []),
            "duration": round(timeline_duration(project), 3),
            "updated_at": project.get("updated_at") or 0,
        })
    out.sort(key=lambda item: item["updated_at"], reverse=True)
    return out


def delete(data_dir: Path, project_id: str) -> None:
    path = _project_path(data_dir, project_id)
    if not path.is_file():
        raise EditorError("Project not found")
    path.unlink()


# --------------------------------------------------------------------------- #
# media resolution
# --------------------------------------------------------------------------- #

def allowed_roots(data_dir: Path, comfy_output: Path | None = None) -> list[Path]:
    data_dir = Path(data_dir)
    roots = [data_dir / "clips", data_dir / "gallery", data_dir / "refs", data_dir / "editor_media"]
    if comfy_output is not None:
        roots.append(Path(comfy_output))
    return [root.resolve() for root in roots]


def resolve_media(
    data_dir: Path,
    *,
    job_id: str | None = None,
    local_path: str | None = None,
    comfy_output: Path | None = None,
) -> Path:
    """Find the file behind a job id or an explicit path.

    Every candidate must live inside a known media folder, so a project
    cannot be used to read arbitrary files from the machine.
    """
    roots = allowed_roots(data_dir, comfy_output)
    candidates: list[Path] = []
    if job_id:
        job = str(job_id)
        if not _JOB_ID.fullmatch(job):
            raise EditorError("Invalid clip reference")
        candidates.append(Path(data_dir) / "clips" / f"{job}.mp4")
        candidates.append(Path(data_dir) / "gallery" / f"{job}.mp4")
    if local_path:
        candidates.append(Path(str(local_path)))
    if not candidates:
        raise EditorError("A clip needs a job id or a file path")
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if not any(resolved.is_relative_to(root) for root in roots):
            raise EditorError("The clip is outside the Studio media folders")
        if resolved.is_file() and resolved.suffix.lower() in MEDIA_SUFFIXES:
            return resolved
    raise EditorError("The clip file is missing")


# --------------------------------------------------------------------------- #
# model operations
# --------------------------------------------------------------------------- #

def canvas_size(project: dict[str, Any]) -> tuple[int, int]:
    """Even pixel size for the project's aspect ratio and short edge."""
    short = int(project.get("quality") or 736)
    try:
        wide, tall = (float(part) for part in str(project.get("aspect") or "16:9").split(":"))
    except ValueError:
        wide, tall = 16.0, 9.0
    if wide >= tall:
        height = short
        width = round(short * wide / tall)
    else:
        width = short
        height = round(short * tall / wide)
    return max(2, width // 2 * 2), max(2, height // 2 * 2)


def clip_duration(clip: dict[str, Any]) -> float:
    return max(0.0, float(clip.get("out", 0)) - float(clip.get("in", 0)))


def timeline_duration(project: dict[str, Any]) -> float:
    video = sum(clip_duration(clip) for clip in project.get("clips") or [])
    audio = max(
        (float(item.get("start", 0)) + clip_duration(item) for item in project.get("audio") or []),
        default=0.0,
    )
    titles = max(
        (float(item.get("start", 0)) + float(item.get("duration", 0)) for item in project.get("titles") or []),
        default=0.0,
    )
    return max(video, audio, titles)


def _find(items: list[dict[str, Any]], item_id: str, label: str) -> dict[str, Any]:
    for item in items:
        if item.get("id") == item_id:
            return item
    raise EditorError(f"{label} not found")


def add_clip(
    data_dir: Path,
    project: dict[str, Any],
    *,
    job_id: str | None = None,
    local_path: str | None = None,
    label: str | None = None,
    comfy_output: Path | None = None,
) -> dict[str, Any]:
    clips = project.setdefault("clips", [])
    if len(clips) >= MAX_CLIPS:
        raise EditorError(f"A project holds at most {MAX_CLIPS} clips")
    path = resolve_media(data_dir, job_id=job_id, local_path=local_path, comfy_output=comfy_output)
    info = probe(path)
    if not info["has_video"]:
        raise EditorError("The selected file has no video stream")
    clip = {
        "id": _new_id(),
        "job_id": str(job_id) if job_id else None,
        "source": str(path),
        "label": (label or path.name)[:120],
        "in": 0.0,
        "out": info["duration"],
        "source_duration": info["duration"],
        "has_audio": info["has_audio"],
        "volume": 1.0,
        "muted": False,
        "width": info["width"],
        "height": info["height"],
    }
    clips.append(clip)
    return clip


def update_clip(project: dict[str, Any], clip_id: str, changes: dict[str, Any]) -> dict[str, Any]:
    clip = _find(project.setdefault("clips", []), clip_id, "Clip")
    if "label" in changes:
        clip["label"] = _text(changes["label"], "Clip label", 120)
    source_duration = float(clip.get("source_duration") or 0)
    start = clip["in"] if "in" not in changes else _finite(changes["in"], "trim start")
    end = clip["out"] if "out" not in changes else _finite(changes["out"], "trim end")
    if start < 0 or end > source_duration + 0.05:
        raise EditorError("The trim range is outside the clip")
    if end - start < MIN_CLIP_SECONDS:
        raise EditorError(f"A clip must stay at least {MIN_CLIP_SECONDS}s long")
    clip["in"], clip["out"] = round(start, 3), round(min(end, source_duration), 3)
    if "volume" in changes:
        volume = _finite(changes["volume"], "volume")
        if not 0.0 <= volume <= 2.0:
            raise EditorError("Volume must be between 0 and 2")
        clip["volume"] = round(volume, 3)
    if "muted" in changes:
        clip["muted"] = bool(changes["muted"])
    return clip


def move_clip(project: dict[str, Any], clip_id: str, index: Any) -> list[dict[str, Any]]:
    clips = project.setdefault("clips", [])
    clip = _find(clips, clip_id, "Clip")
    try:
        target = int(index)
    except (TypeError, ValueError):
        raise EditorError("Invalid position") from None
    if not 0 <= target < len(clips):
        raise EditorError("Invalid position")
    clips.remove(clip)
    clips.insert(target, clip)
    return clips


def remove_clip(project: dict[str, Any], clip_id: str) -> None:
    clips = project.setdefault("clips", [])
    clips.remove(_find(clips, clip_id, "Clip"))


def add_audio(
    data_dir: Path,
    project: dict[str, Any],
    *,
    job_id: str | None = None,
    local_path: str | None = None,
    label: str | None = None,
    start: float = 0.0,
    comfy_output: Path | None = None,
) -> dict[str, Any]:
    track = project.setdefault("audio", [])
    if len(track) >= MAX_CLIPS:
        raise EditorError(f"A project holds at most {MAX_CLIPS} audio clips")
    path = resolve_media(data_dir, job_id=job_id, local_path=local_path, comfy_output=comfy_output)
    info = probe(path)
    if not info["has_audio"]:
        raise EditorError("The selected file has no audio stream")
    offset = _finite(start, "start")
    if offset < 0:
        raise EditorError("An audio clip cannot start before the timeline")
    item = {
        "id": _new_id(),
        "job_id": str(job_id) if job_id else None,
        "source": str(path),
        "label": (label or path.name)[:120],
        "in": 0.0,
        "out": info["duration"],
        "source_duration": info["duration"],
        "start": round(offset, 3),
        "volume": 1.0,
        "muted": False,
    }
    track.append(item)
    return item


def update_audio(project: dict[str, Any], audio_id: str, changes: dict[str, Any]) -> dict[str, Any]:
    item = _find(project.setdefault("audio", []), audio_id, "Audio clip")
    if "label" in changes:
        item["label"] = _text(changes["label"], "Audio label", 120)
    source_duration = float(item.get("source_duration") or 0)
    start = item["in"] if "in" not in changes else _finite(changes["in"], "trim start")
    end = item["out"] if "out" not in changes else _finite(changes["out"], "trim end")
    if start < 0 or end > source_duration + 0.05:
        raise EditorError("The trim range is outside the audio clip")
    if end - start < MIN_CLIP_SECONDS:
        raise EditorError(f"An audio clip must stay at least {MIN_CLIP_SECONDS}s long")
    item["in"], item["out"] = round(start, 3), round(min(end, source_duration), 3)
    if "start" in changes:
        offset = _finite(changes["start"], "start")
        if offset < 0:
            raise EditorError("An audio clip cannot start before the timeline")
        item["start"] = round(offset, 3)
    if "volume" in changes:
        volume = _finite(changes["volume"], "volume")
        if not 0.0 <= volume <= 2.0:
            raise EditorError("Volume must be between 0 and 2")
        item["volume"] = round(volume, 3)
    if "muted" in changes:
        item["muted"] = bool(changes["muted"])
    return item


def remove_audio(project: dict[str, Any], audio_id: str) -> None:
    track = project.setdefault("audio", [])
    track.remove(_find(track, audio_id, "Audio clip"))


def add_title(project: dict[str, Any], text: str, *, start: float = 0.0, duration: float = 3.0, size: int = 48) -> dict[str, Any]:
    titles = project.setdefault("titles", [])
    if len(titles) >= MAX_TITLES:
        raise EditorError(f"A project holds at most {MAX_TITLES} titles")
    offset = _finite(start, "start")
    length = _finite(duration, "duration")
    if offset < 0 or length < MIN_CLIP_SECONDS:
        raise EditorError("A title needs a valid start and duration")
    try:
        font_size = int(size)
    except (TypeError, ValueError):
        raise EditorError("Invalid title size") from None
    title = {
        "id": _new_id(),
        "text": _text(text, "Title text", 200),
        "start": round(offset, 3),
        "duration": round(length, 3),
        "size": min(200, max(12, font_size)),
    }
    titles.append(title)
    return title


def update_title(project: dict[str, Any], title_id: str, changes: dict[str, Any]) -> dict[str, Any]:
    title = _find(project.setdefault("titles", []), title_id, "Title")
    if "text" in changes:
        title["text"] = _text(changes["text"], "Title text", 200)
    start = title["start"] if "start" not in changes else _finite(changes["start"], "start")
    length = title["duration"] if "duration" not in changes else _finite(changes["duration"], "duration")
    if start < 0 or length < MIN_CLIP_SECONDS:
        raise EditorError("A title needs a valid start and duration")
    title["start"], title["duration"] = round(start, 3), round(length, 3)
    if "size" in changes:
        try:
            title["size"] = min(200, max(12, int(changes["size"])))
        except (TypeError, ValueError):
            raise EditorError("Invalid title size") from None
    return title


def remove_title(project: dict[str, Any], title_id: str) -> None:
    titles = project.setdefault("titles", [])
    titles.remove(_find(titles, title_id, "Title"))


def update_project(project: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    if "name" in changes:
        project["name"] = _text(changes["name"], "Project name", 120)
    if "aspect" in changes:
        if changes["aspect"] not in ASPECTS:
            raise EditorError("Unsupported aspect ratio")
        project["aspect"] = changes["aspect"]
    if "quality" in changes:
        try:
            short_edge = int(changes["quality"])
        except (TypeError, ValueError):
            raise EditorError("Unsupported resolution") from None
        if short_edge not in QUALITIES:
            raise EditorError("Unsupported resolution")
        project["quality"] = short_edge
    return project


# --------------------------------------------------------------------------- #
# export
# --------------------------------------------------------------------------- #

def _escape_drawtext(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
        .replace("%", "\\%")
        .replace(",", "\\,")
        .replace("[", "\\[")
        .replace("]", "\\]")
    )


def _find_font() -> str | None:
    candidates = (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    )
    for candidate in candidates:
        if Path(candidate).is_file():
            return candidate
    return None


_DRAWTEXT: bool | None = None


def has_drawtext() -> bool:
    """Whether this ffmpeg build can burn text into the picture.

    Some static builds ship without libfreetype, and a title that silently
    disappears from an export is worse than a warning.
    """
    global _DRAWTEXT
    if _DRAWTEXT is None:
        try:
            result = subprocess.run(
                [_ffmpeg(), "-hide_banner", "-filters"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
            )
        except (EditorError, OSError, subprocess.SubprocessError):
            _DRAWTEXT = False
        else:
            _DRAWTEXT = " drawtext " in (result.stdout or "")
    return _DRAWTEXT


def build_export_plan(project: dict[str, Any]) -> dict[str, Any]:
    """Validate the project and describe the ffmpeg graph it needs."""
    clips = project.get("clips") or []
    if not clips:
        raise EditorError("Add at least one video clip before exporting")
    for clip in clips:
        if not Path(str(clip.get("source") or "")).is_file():
            raise EditorError(f"Clip '{clip.get('label') or ''}' is missing its file")
        if clip_duration(clip) < MIN_CLIP_SECONDS:
            raise EditorError(f"Clip '{clip.get('label') or ''}' is too short")
    audio = [item for item in (project.get("audio") or []) if not item.get("muted")]
    for item in audio:
        if not Path(str(item.get("source") or "")).is_file():
            raise EditorError(f"Audio '{item.get('label') or ''}' is missing its file")
    total = timeline_duration(project)
    if total > MAX_DURATION:
        raise EditorError("The timeline is longer than the one-hour export limit")
    width, height = canvas_size(project)
    return {
        "width": width,
        "height": height,
        "duration": round(total, 3),
        "clips": clips,
        "audio": audio,
        "titles": project.get("titles") or [],
    }


def export(data_dir: Path, project: dict[str, Any], key: str | None = None) -> tuple[Path, float, list[str]]:
    """Render the project to one MP4 and return its path, duration and warnings."""
    plan = build_export_plan(project)
    if not _ID.fullmatch(str(key or "")):
        key = _new_id()
    width, height = plan["width"], plan["height"]
    output = exports_dir(data_dir) / f"{key}.mp4"
    warnings: list[str] = []

    inputs: list[str] = []
    graph: list[str] = []
    concat_labels: list[str] = []
    for index, clip in enumerate(plan["clips"]):
        inputs += ["-i", str(clip["source"])]
        start, end = float(clip["in"]), float(clip["out"])
        length = end - start
        graph.append(
            f"[{index}:v]trim=start={start:.3f}:end={end:.3f},setpts=PTS-STARTPTS,"
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={FPS}[v{index}]"
        )
        if clip.get("has_audio") and not clip.get("muted"):
            volume = float(clip.get("volume", 1.0))
            graph.append(
                f"[{index}:a]atrim=start={start:.3f}:end={end:.3f},asetpts=PTS-STARTPTS,"
                f"aresample=48000,aformat=channel_layouts=stereo,volume={volume:.3f}[a{index}]"
            )
        else:
            graph.append(
                f"anullsrc=r=48000:cl=stereo,atrim=duration={length:.3f},asetpts=PTS-STARTPTS[a{index}]"
            )
        concat_labels.append(f"[v{index}][a{index}]")
    graph.append(f"{''.join(concat_labels)}concat=n={len(plan['clips'])}:v=1:a=1[vc][ac]")

    video_label = "vc"
    font = _find_font()
    titles = plan["titles"]
    if titles and not font:
        warnings.append("Titles were not rendered: no usable font was found on this machine.")
        titles = []
    elif titles and not has_drawtext():
        warnings.append("Titles were not rendered: this ffmpeg build has no drawtext filter.")
        titles = []
    if titles:
        chain = []
        for title in titles:
            start = float(title["start"])
            end = start + float(title["duration"])
            chain.append(
                "drawtext=fontfile='%s':text='%s':fontsize=%d:fontcolor=white:borderw=2:bordercolor=black:"
                "x=(w-text_w)/2:y=h-(text_h*2):enable='between(t,%.3f,%.3f)'"
                % (font.replace("\\", "/").replace(":", "\\:"), _escape_drawtext(str(title["text"])), int(title["size"]), start, end)
            )
        graph.append(f"[vc]{','.join(chain)}[vt]")
        video_label = "vt"

    audio_label = "ac"
    for offset, item in enumerate(plan["audio"]):
        index = len(plan["clips"]) + offset
        inputs += ["-i", str(item["source"])]
        start, end = float(item["in"]), float(item["out"])
        delay = int(round(float(item.get("start", 0)) * 1000))
        graph.append(
            f"[{index}:a]atrim=start={start:.3f}:end={end:.3f},asetpts=PTS-STARTPTS,"
            f"aresample=48000,aformat=channel_layouts=stereo,volume={float(item.get('volume', 1.0)):.3f},"
            f"adelay={delay}|{delay}[m{offset}]"
        )
        graph.append(f"[{audio_label}][m{offset}]amix=inputs=2:normalize=0:dropout_transition=0[a{offset}m]")
        audio_label = f"a{offset}m"

    command = [
        _ffmpeg(), "-v", "error", "-y",
        *inputs,
        "-filter_complex", ";".join(graph),
        "-map", f"[{video_label}]", "-map", f"[{audio_label}]",
        "-t", f"{plan['duration']:.3f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
        str(output),
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3600)
    except (OSError, subprocess.SubprocessError) as exc:
        raise EditorError(f"Export failed: {exc}") from exc
    if result.returncode or not output.is_file():
        raise EditorError(f"Export failed: {(result.stderr or '')[-800:]}")
    return output, plan["duration"], warnings


def export_media(data_dir: Path, project: dict[str, Any]) -> dict[str, Any]:
    """Export and describe the result for the HTTP layer."""
    key = _new_id()
    path, duration, warnings = export(data_dir, project, key)
    return {
        "id": key,
        "url": f"/api/editor/exports/{key}",
        "duration": duration,
        "path": str(path),
        "warnings": warnings,
    }

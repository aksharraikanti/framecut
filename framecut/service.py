from dataclasses import dataclass
from fractions import Fraction
import math
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from .clipping import clip_range
from .export import export, _probe, _streams, _program, _number
from .formats import Format, select_formats
from .retrieval import extract, normalize_url, retrieve


@dataclass(frozen=True)
class Video:
    url: str
    title: str
    duration: float
    formats: list[Format]
    local_path: Path | None = None
    cache: TemporaryDirectory | None = None


def inspect_local(path: Path):
    path = path.resolve()
    if not path.is_file():
        raise ValueError("Select an existing video file.")
    data = _probe(_program("ffprobe"), path, "-format_whitelist",
                  "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm", "-show_streams", "-show_format")
    videos, audio = _streams(data)
    if not videos or not audio:
        raise ValueError("Choose a video with an audio track.")
    duration = _number(data["format"].get("duration"), 0)
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("The file needs a known duration.")
    v = videos[0]
    rate = v.get("avg_frame_rate", "0/0")
    fps = f"{float(Fraction(rate)):.3g} fps" if rate != "0/0" else "unknown fps"
    label = (f"Original · {v['width']}×{v['height']} · {fps} · "
             f"{v['codec_name']} + {audio[0]['codec_name']}")
    return Video("", path.stem, duration, [Format("local", label)], path)


def parse_time(raw):
    value = raw.strip()
    if not re.fullmatch(r"(?:[0-9]+:){0,2}[0-9]+(?:\.[0-9]+)?", value):
        raise ValueError("Enter seconds, MM:SS or HH:MM:SS with optional decimal seconds.")
    fields = list(map(float, value.split(":")))
    seconds = sum(n * 60 ** i for i, n in enumerate(reversed(fields)))
    if any(n >= 60 for n in fields[1:]) or not math.isfinite(seconds):
        raise ValueError("Use values below 60 after each colon.")
    return seconds


def inspect_video(url, session=None):
    url = normalize_url(url)
    info = extract(url, session=session)
    duration = float(info.get("duration") or 0)
    if info.get("is_live") or not math.isfinite(duration) or duration <= 0:
        raise ValueError("Select a recorded video with a known duration.")
    return Video(url, info.get("title") or "Video", duration, select_formats(info))


def save_video(video, choice, folder, start, end, precise, progress, session=None):
    span = clip_range(start, end, video.duration)
    if choice not in video.formats or not folder.is_dir():
        raise ValueError("Refresh formats and choose an existing output folder.")
    title = re.sub(r"[^\w .-]", "_", video.title).strip(". ")[:45] or "Video"
    suffix = ".mp4" if precise and not span.whole else ".mkv"
    name = title if span.whole else f"{title} ({start:.3f}-{end:.3f})"
    target = folder / (name + suffix)
    i = 1
    while target.exists():
        target = folder / f"{name} ({i}){suffix}"
        i += 1
    if video.local_path is not None:
        return export(video.local_path, target, start, end, video.duration, precise, progress)
    with TemporaryDirectory(dir=folder, prefix=".framecut-") as temp:
        progress(0, "Refreshing stream links…")
        source = retrieve(normalize_url(video.url), choice.selector, Path(temp),
                          lambda f, msg: progress(.75 * f, msg),
                          **({'session': session} if session is not None else {}))
        progress(.75, "Preparing export…")
        export(source, target, start, end, video.duration, precise,
               lambda f, msg: progress(.75 + .25 * f, msg))
    return target

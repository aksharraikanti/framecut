"""Export a local video or clip without replacing an existing file."""

from collections.abc import Callable
from contextlib import suppress
import json
from math import isfinite
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from .clipping import ClipRange, clip_range


class ExportError(RuntimeError):
    """An input, dependency, or rendering error that can be shown in the UI."""


def _program(name: str) -> str:
    path = shutil.which(name)
    if path is None:
        raise ExportError(f"{name} is required for export. Install FFmpeg and make it available on PATH.")
    return path


def _probe(program: str, source: Path, *options: str) -> dict:
    result = subprocess.run(
        [program, "-v", "error", *options, "-of", "json", "-protocol_whitelist", "file", "-i", str(source)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode:
        raise ExportError(result.stderr.strip() or f"Cannot inspect {source.name}.")
    try:
        return json.loads(result.stdout)
    except ValueError as exc:
        raise ExportError(f"Could not read media information for {source.name}.") from exc


def _number(value: object, fallback: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return fallback
    return number if isfinite(number) else fallback


def _streams(probe: dict) -> tuple[list[dict], list[dict]]:
    video = [
        stream for stream in probe.get("streams", [])
        if stream.get("codec_type") == "video" and not stream.get("disposition", {}).get("attached_pic")
    ]
    audio = [stream for stream in probe.get("streams", []) if stream.get("codec_type") == "audio"]
    return video, audio


def _previous_keyframe(program: str, source: Path, origin: float, requested: float) -> float:
    # Stream packet metadata so hours of high-frame-rate footage fit in bounded memory.
    command = [program, "-v", "error", "-select_streams", "V:0", "-show_packets",
               "-show_entries", "packet=pts_time,dts_time,flags", "-of", "compact=p=0",
               "-read_intervals", f"%{requested + origin + 2:.6f}", "-protocol_whitelist", "file", "-i", str(source)]
    presentation, seek = 0.0, 0.0
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as probe:
        for line in probe.stdout:
            if "flags=K" not in line:
                continue
            packet = dict(field.split("=", 1) for field in line.strip().split("|") if "=" in field)
            pts = _number(packet.get("pts_time"), float("inf")) - origin
            if presentation < pts <= requested + 1e-7:
                # Output seeking uses decode timestamps, which can precede display.
                dts = _number(packet.get("dts_time"), pts + origin) - origin
                presentation = pts
                seek = max(0.0, min(pts, dts) - 0.000001)
        if probe.wait():
            raise ExportError("Could not locate a keyframe. Try precise clipping.")
    return seek


def _render(
    command: list[str],
    length: float,
    progress: Callable[[float, str], None],
    status: str,
) -> None:
    with tempfile.TemporaryFile() as errors:
        with subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=errors, text=True, encoding="utf-8",
            errors="replace",
        ) as process:
            try:
                for line in process.stdout:
                    key, _, value = line.strip().partition("=")
                    if key == "out_time_us":
                        seconds = _number(value, 0.0) / 1_000_000
                        progress(max(0.05, min(0.9, 0.05 + 0.85 * seconds / length)), status)
                code = process.wait()
            except BaseException:
                with suppress(ProcessLookupError):
                    process.kill()
                raise
        if code or errors.tell():
            errors.seek(max(0, errors.tell() - 4096))
            raise ExportError(errors.read().decode("utf-8", errors="replace").strip() or "FFmpeg export failed.")


def _verify(
    ffmpeg: str,
    ffprobe: str,
    output: Path,
    expected: float,
    precise: bool,
) -> None:
    result = _probe(ffprobe, output, "-show_streams", "-show_format")
    videos, audios = _streams(result)
    if len(videos) != 1 or len(audios) != 1:
        raise ExportError("The exported file is missing one or more selected streams.")
    if any(stream.get("codec_type") == "subtitle" for stream in result.get("streams", [])):
        raise ExportError("The exported file unexpectedly contains subtitles.")
    if precise and (
        videos[0].get("codec_name") != "h264"
        or audios[0].get("codec_name") != "aac"
    ):
        raise ExportError("The exported file does not contain the expected H.264/AAC streams.")
    video_start = _number(videos[0].get("start_time"), 0.0)
    audio_start = _number(audios[0].get("start_time"), 0.0)
    if abs(video_start - audio_start) > 0.25:
        raise ExportError("The exported audio and video start too far apart. Try a precise clip.")
    actual = _number(result.get("format", {}).get("duration"), 0.0)
    rate = videos[0].get("avg_frame_rate", "0/0")
    numerator, _, denominator = rate.partition("/")
    fps = _number(numerator, 0.0) / max(_number(denominator, 1.0), 1.0)
    tolerance = max(0.2 if precise else 0.75, 2 / fps if fps > 0 else 0)
    if actual <= 0 or abs(actual - expected) > tolerance:
        raise ExportError(f"The exported duration was {actual:.2f}s, expected about {expected:.2f}s.")

    decoded = subprocess.run(
        [ffmpeg, "-hide_banner", "-nostdin", "-v", "error", "-xerror", "-i", str(output),
         "-map", "0:V:0", "-map", "0:a:0", "-t", "0.5", "-f", "null", "-"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if decoded.returncode:
        raise ExportError(decoded.stderr.strip() or "The exported file could not be decoded.")


def export(
    source: Path,
    destination: Path,
    start: float,
    end: float,
    duration: float,
    precise: bool,
    progress: Callable[[float, str], None],
) -> Path:
    """Export the range in seconds. Fast clips may start at an earlier keyframe."""
    requested: ClipRange = clip_range(start, end, duration)
    source = source.absolute()
    destination = destination.absolute()
    reencode = precise and not requested.whole
    suffix = ".mp4" if reencode else ".mkv"
    if destination.suffix.lower() != suffix:
        raise ExportError(f"Choose a {suffix} extension for this export mode.")
    if os.path.lexists(destination):
        raise ExportError(f"The output already exists: {destination.name}")
    if not source.is_file():
        raise ExportError(f"Cannot find the source file: {source.name}")
    if not destination.parent.is_dir():
        raise ExportError(f"Cannot find the output folder: {destination.parent}")

    ffmpeg = _program("ffmpeg")
    ffprobe = _program("ffprobe")
    progress(0, "Inspecting source")
    metadata = _probe(ffprobe, source, "-show_streams", "-show_format")
    videos, audios = _streams(metadata)
    if not videos:
        raise ExportError("The source has no playable video stream.")
    if not audios:
        raise ExportError("The source has no audio stream.")
    actual_start = requested.start
    if not requested.whole and not reencode and requested.start > 0:
        progress(0.02, "Finding the preceding video keyframe")
        origin = _number(metadata.get("format", {}).get("start_time"), 0.0)
        actual_start = _previous_keyframe(ffprobe, source, origin, requested.start)
    length = requested.end - actual_start
    if length <= 0:
        raise ExportError("Choose a longer clip.")

    try:
        with tempfile.TemporaryDirectory(prefix=".framecut-", dir=destination.parent) as directory:
            staging = Path(directory) / f"export{suffix}"
            command = [ffmpeg, "-hide_banner", "-nostdin", "-v", "error", "-xerror", "-n",
                       "-progress", "pipe:1", "-nostats"]
            if reencode and actual_start > 0:
                command += ["-ss", f"{actual_start:.9f}"]
            command += ["-protocol_whitelist", "file", "-i", str(source)]
            if not reencode and actual_start > 0:
                command += ["-ss", f"{actual_start:.9f}"]
            command += ["-map", "0:V:0", "-map", "0:a:0",
                        "-sn", "-dn", "-map_chapters", "-1", "-map_metadata", "-1"]
            if not requested.whole:
                command += ["-t", f"{length:.9f}"]
            if reencode:
                command += ["-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-c:v", "libx264",
                            "-pix_fmt", "yuv420p", "-preset", "fast", "-crf", "20",
                            "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart"]
                status = "Encoding precise clip"
            else:
                command += ["-c", "copy", "-avoid_negative_ts", "make_zero"]
                status = "Copying original streams" if requested.whole else "Copying from the preceding keyframe"
            # MP4 HE-AAC priming can otherwise become a second skip-samples
            # delay on the first packet of a trimmed Matroska stream.
            bridge = (not reencode and actual_start > 0
                      and audios[0].get("profile", "").startswith("HE-AAC")
                      and "mp4" in metadata["format"].get("format_name", ""))
            if bridge:
                intermediate = Path(directory) / "cut.mp4"
                _render(command + [str(intermediate)], length,
                        lambda f, msg: progress(f * .8, msg), status)
                _render([ffmpeg, "-nostdin", "-v", "error", "-xerror", "-n",
                         "-progress", "pipe:1", "-i", str(intermediate),
                         "-map", "0:V:0", "-map", "0:a:0", "-c", "copy", str(staging)],
                        length, lambda f, msg: progress(.72 + f * .2, msg), "Remuxing clip")
            else:
                _render(command + [str(staging)], length, progress, status)
            progress(0.95, "Verifying export")
            _verify(ffmpeg, ffprobe, staging, length, reencode)
            # Publish a complete file and fail atomically if the name appeared during export.
            os.link(staging, destination)
    except FileExistsError as exc:
        raise ExportError(f"The output already exists: {destination.name}") from exc
    except OSError as exc:
        raise ExportError(f"Could not save {destination.name}: {exc.strerror or exc}") from exc

    progress(1, "Export complete")
    return destination

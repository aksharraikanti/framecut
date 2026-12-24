from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Format:
    selector: str
    label: str


def select_formats(info):
    available = [f for f in info.get("formats", []) if not f.get("has_drm")
                 and re.fullmatch(r"[\w.-]+", str(f.get("format_id") or ""))]
    audio = max((f for f in available if f.get("vcodec") == "none"
                 and f.get("acodec") not in (None, "none")),
                key=lambda f: (f.get("language_preference") or 0,
                               f.get("abr") or f.get("tbr") or 0), default=None)
    choices = []
    for f in available:
        h, w = f.get("height"), f.get("width")
        if not h or f.get("vcodec") in (None, "none"):
            continue
        separate = f.get("acodec") in (None, "none")
        if separate and not audio:
            continue
        sound = audio if separate else f
        selector = str(f["format_id"]) + ("+" + str(sound["format_id"]) if separate else "")
        fps = f.get("fps") or 0
        size = f"{w}×{h}" if w else f"{h}p"
        rate = f"{fps:g} fps" if fps else "unknown fps"
        label = f"{size} · {rate} · {f.get('ext','?')} · {f['vcodec']} + {sound['acodec']} · {selector}"
        choices.append(((h, fps, w or 0, f.get("vbr") or f.get("tbr") or 0), Format(selector, label)))
    if not choices:
        raise ValueError("No usable video with audio found. Check availability or try another video.")
    return [item for _, item in sorted(choices, key=lambda pair: pair[0], reverse=True)]

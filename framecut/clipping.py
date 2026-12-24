"""Clip range validation and timing helpers."""

from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class ClipRange:
    start: float
    end: float
    duration: float

    def __post_init__(self) -> None:
        if not all(isfinite(value) for value in (self.start, self.end, self.duration)):
            raise ValueError("Clip times must be finite.")
        if self.duration <= 0 or not 0 <= self.start < self.end <= self.duration:
            raise ValueError("Choose a clip with a start before its end, within the video.")

    @property
    def whole(self) -> bool:
        return self.start == 0 and self.end == self.duration

    @property
    def length(self) -> float:
        return self.end - self.start


def clip_range(start: float, end: float, duration: float) -> ClipRange:
    """Validate an absolute range in seconds."""
    return ClipRange(start, end, duration)

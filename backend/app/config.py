import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Settings:
    room_lifetime: float = 1800
    reservation_lifetime: float = 30
    word_seconds: float = 10
    drawing_seconds: float = 90
    transition_seconds: float = 3
    min_ink_allowance: int = 10000
    max_ink_allowance: int = 20000
    draw_multiplier: float = field(default_factory=lambda: float(os.getenv("DRAW_MULTIPLIER", "1")))
    erase_multiplier: float = field(default_factory=lambda: float(os.getenv("ERASE_MULTIPLIER", "0.5")))
    close_thresholds: tuple[int, int] = field(default_factory=lambda: (
        int(os.getenv("CLOSE_SHORT_THRESHOLD", "1")),
        int(os.getenv("CLOSE_LONG_THRESHOLD", "2")),
    ))
    origins: tuple[str, ...] = field(default_factory=lambda: tuple(
        origin.strip() for origin in os.getenv(
            "ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
        ).split(",") if origin.strip()
    ))
    max_message_bytes: int = 8192
    queue_size: int = 512

    def __post_init__(self):
        import math
        for value in (self.min_ink_allowance, self.max_ink_allowance, self.draw_multiplier, self.erase_multiplier,
                      self.room_lifetime, self.reservation_lifetime, self.word_seconds,
                      self.drawing_seconds, self.transition_seconds):
            if not math.isfinite(value) or value <= 0:
                raise ValueError("Game configuration must contain finite positive values")
        if self.min_ink_allowance > self.max_ink_allowance:
            raise ValueError("Minimum ink allowance must not exceed the maximum")

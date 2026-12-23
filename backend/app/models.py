import asyncio
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Phase(StrEnum):
    WAITING = "WAITING"
    WORD_SELECTION = "WORD_SELECTION"
    DRAWING = "DRAWING"
    ROUND_END = "ROUND_END"
    GAME_OVER = "GAME_OVER"
    EXPIRED = "EXPIRED"


@dataclass
class Connection:
    queue: asyncio.Queue[dict[str, Any] | None]
    closed: asyncio.Event = field(default_factory=asyncio.Event)
    close_code: int = 1000

    def send(self, message: dict[str, Any]):
        if self.closed.is_set():
            return
        try:
            self.queue.put_nowait(message)
        except asyncio.QueueFull:
            self.close(1013)

    def close(self, code: int = 1000):
        self.close_code = code
        self.closed.set()
        # Wake a sender waiting on an empty queue.
        if self.queue.empty():
            self.queue.put_nowait(None)


@dataclass
class Player:
    id: str
    name: str
    token: str
    reservation_deadline: float
    score: int = 0
    connection: Connection | None = None
    ever_connected: bool = False
    departed: bool = False
    rate: dict[str, list[float]] = field(default_factory=dict)
    reservation_task: asyncio.Task | None = None

    @property
    def connected(self) -> bool:
        return self.connection is not None and not self.connection.closed.is_set()

    def public(self) -> dict:
        return {"id": self.id, "name": self.name, "score": self.score, "connected": self.connected}


@dataclass
class Round:
    id: str
    number: int
    artist_id: str
    options: tuple[str, str]
    ink_allowance: int
    ink: float = field(init=False)
    word: str | None = None
    started_at: float | None = None
    ended_at: float | None = None
    guessed: dict[str, int] = field(default_factory=dict)
    events: list[dict] = field(default_factory=list)
    actions: dict[str, dict] = field(default_factory=dict)
    open_stroke: str | None = None
    completed_strokes: list[str] = field(default_factory=list)
    used_strokes: set[str] = field(default_factory=set)

    def __post_init__(self):
        self.ink = self.ink_allowance


@dataclass
class Game:
    id: str
    rotation: list[str]
    player_names: dict[str, str]
    rounds: list[Round] = field(default_factory=list)
    index: int = 0
    final_scores: list[dict] = field(default_factory=list)


@dataclass
class Room:
    code: str
    expires_at: float
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    players: dict[str, Player] = field(default_factory=dict)
    host_id: str | None = None
    phase: Phase = Phase.WAITING
    deadline: float | None = None
    game: Game | None = None
    chat: list[dict] = field(default_factory=list)
    timer: asyncio.Task | None = None
    expiry_task: asyncio.Task | None = None
    version: int = 0

    @property
    def current_round(self) -> Round | None:
        return self.game.rounds[-1] if self.game and self.game.rounds else None

    @property
    def active(self) -> bool:
        return self.phase in (Phase.WORD_SELECTION, Phase.DRAWING, Phase.ROUND_END)

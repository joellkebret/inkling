"""Wire contracts for authoritative server events and private state projections."""
from typing import Annotated, Literal

from pydantic import Field, TypeAdapter

from .models import Phase
from .schemas import Message, Point


class Score(Message):
    id: str
    name: str
    score: int


class PublicPlayer(Score):
    connected: bool


class ChatEntry(Message):
    id: str
    text: str
    player_id: str | None
    name: str
    system: bool


class RecordedOperation(Message):
    seq: int
    action_id: str
    stroke_id: str
    elapsed_ms: int
    cost: float
    ink: float


class RecordedStroke(RecordedOperation):
    kind: Literal["draw", "erase"]
    start: Point
    end: Point
    width: int
    color: str


class RecordedUndo(RecordedOperation):
    kind: Literal["undo"]


DrawingRecord = Annotated[RecordedStroke | RecordedUndo, Field(discriminator="kind")]


class RoomEvent(Message):
    room_code: str
    game_id: str | None = None
    round_id: str | None = None


class Authenticated(Message):
    type: Literal["authenticated"]
    room_code: str
    player_id: str


class RoomExpired(Message):
    type: Literal["room_expired"]
    room_code: str


class RoomState(RoomEvent):
    type: Literal["room_state", "state_sync"]
    version: int
    phase: Phase
    host_id: str | None
    players: list[PublicPlayer]
    server_time: float
    expires_at: float
    deadline: float | None
    round_number: int
    total_rounds: int
    artist_id: str | None
    ink: float
    ink_allowance: float
    guessed_ids: list[str]
    participating: bool
    chat: list[ChatEntry]
    word_options: list[str] | None
    word: str | None
    final_scores: list[Score]
    events: list[DrawingRecord] | None = None


class DrawingEvent(RoomEvent):
    type: Literal["drawing_event"]
    event: DrawingRecord
    ink: float


class DrawingRejected(RoomEvent):
    type: Literal["drawing_rejected"]
    action_id: str
    code: str
    message: str
    ink: float


class GuessClose(RoomEvent):
    type: Literal["guess_close"]
    text: str


class ReplayRound(Message):
    id: str
    number: int
    artist: str
    word: str
    events: list[DrawingRecord]
    ink: float
    duration_ms: int


class ReplayData(RoomEvent):
    type: Literal["replay_data"]
    rounds: list[ReplayRound]
    final_scores: list[Score]


class ErrorEvent(Message):
    type: Literal["error"]
    code: str
    message: str
    room_code: str | None = None
    game_id: str | None = None
    round_id: str | None = None


ServerEvent = Annotated[
    Authenticated | RoomExpired | RoomState | DrawingEvent | DrawingRejected | GuessClose | ReplayData | ErrorEvent,
    Field(discriminator="type"),
]
server_adapter = TypeAdapter(ServerEvent)


def server_message(payload: dict) -> dict:
    message = server_adapter.validate_python(payload)
    # Routine state updates intentionally omit the potentially large drawing history.
    excluded = {"events"} if isinstance(message, RoomState) and message.type == "room_state" else None
    return message.model_dump(mode="json", exclude=excluded)

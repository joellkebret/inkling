from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter, field_validator


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class JoinRequest(Message):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=24)]

    @field_validator("name")
    @classmethod
    def printable_name(cls, value: str) -> str:
        if not value.isprintable():
            raise ValueError("Display name must be printable")
        return value


class Authenticate(Message):
    type: Literal["authenticate"]
    token: Annotated[str, StringConstraints(min_length=32, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")]


class StartGame(Message):
    type: Literal["start_game"]


class RoundAction(Message):
    game_id: str = Field(min_length=1, max_length=64)
    round_id: str = Field(min_length=1, max_length=64)


class SelectWord(RoundAction):
    type: Literal["select_word"]
    word: str = Field(min_length=1, max_length=80)


class Point(Message):
    x: float = Field(ge=0, le=800, allow_inf_nan=False)
    y: float = Field(ge=0, le=600, allow_inf_nan=False)


class Draw(RoundAction):
    type: Literal["draw", "erase"]
    action_id: str = Field(min_length=1, max_length=64)
    stroke_id: str = Field(min_length=1, max_length=64)
    start: Point
    end: Point
    width: int = Field(ge=1, le=24)
    color: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")


class EndStroke(RoundAction):
    type: Literal["end_stroke"]
    stroke_id: str = Field(min_length=1, max_length=64)


class Undo(RoundAction):
    type: Literal["undo"]
    action_id: str = Field(min_length=1, max_length=64)


class Guess(RoundAction):
    type: Literal["submit_guess"]
    text: str = Field(min_length=1, max_length=200)


class Chat(Message):
    type: Literal["send_chat"]
    text: str = Field(min_length=1, max_length=200)


class Sync(Message):
    type: Literal["request_sync"]


class Replay(Message):
    type: Literal["request_replay"]
    game_id: str = Field(min_length=1, max_length=64)


class Leave(Message):
    type: Literal["leave_room"]


Action = Annotated[
    Authenticate | StartGame | SelectWord | Draw | EndStroke | Undo | Guess | Chat | Sync | Replay | Leave,
    Field(discriminator="type"),
]
action_adapter = TypeAdapter(Action)

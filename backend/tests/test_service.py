import asyncio
from dataclasses import replace

import pytest
import pytest_asyncio

from app.config import Settings
from app.models import Connection, Phase
from app.schemas import Draw, EndStroke, Guess, SelectWord, StartGame, Undo
from app.service import GameError, RoomService


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


@pytest_asyncio.fixture
async def service():
    instance = RoomService(Settings(), Clock())
    yield instance
    await instance.shutdown()


async def connect(service, room, credentials):
    connection = Connection(asyncio.Queue(maxsize=512))
    player = await service.authenticate(room, credentials["token"], connection)
    return player, connection


async def make_room(service, count=2):
    host = await service.create("Host")
    room = service.get_room(host["room_code"])
    players = [await connect(service, room, host)]
    for i in range(1, count):
        credentials = await service.join(room.code, f"Player {i}")
        players.append(await connect(service, room, credentials))
    return room, players


async def act(service, room, pair, action):
    await service.handle(room, pair[0], pair[1], action)


def round_ref(room):
    return {"game_id": room.game.id, "round_id": room.current_round.id}


async def start_drawing(service, room, players):
    await act(service, room, players[0], StartGame(type="start_game"))
    await act(service, room, players[0], SelectWord(type="select_word", word=room.current_round.options[0], **round_ref(room)))


def draw(room, action_id="a", stroke_id="s", width=4, distance=10, kind="draw"):
    return Draw(type=kind, action_id=action_id, stroke_id=stroke_id, width=width, color="#123456",
                start={"x": 0, "y": 0}, end={"x": distance, "y": 0}, **round_ref(room))


def drain(connection):
    messages = []
    while not connection.queue.empty():
        messages.append(connection.queue.get_nowait())
    return messages


async def test_code_collision_and_capacity(service, monkeypatch):
    codes = iter(["AAAA", "AAAA", "BBBB"])
    monkeypatch.setattr(service, "generate_code", lambda: next(codes))
    first, second = await asyncio.gather(service.create("Alice"), service.create("Bob"))
    assert (first["room_code"], second["room_code"]) == ("AAAA", "BBBB")
    results = await asyncio.gather(*(service.join("AAAA", str(i)) for i in range(5)), return_exceptions=True)
    assert sum(isinstance(result, dict) for result in results) == 4
    assert len(service.rooms["AAAA"].players) == 5


async def test_expired_code_can_be_reused(service, monkeypatch):
    monkeypatch.setattr(service, "generate_code", lambda: "AAAA")
    original = await service.create("Ada")
    room = service.get_room(original["room_code"])
    service.clock.now = room.expires_at
    replacement = await service.create("Bob")
    await asyncio.sleep(0)
    assert replacement["room_code"] == original["room_code"]
    assert service.rooms["AAAA"] is not room
    assert room.phase == Phase.EXPIRED


async def test_session_host_and_lobby_disconnect(service):
    room, players = await make_room(service, 3)
    host, connection = players[0]
    assert room.host_id == host.id
    with pytest.raises(GameError, match="already connected"):
        await connect(service, room, {"token": host.token})
    with pytest.raises(GameError, match="no longer valid"):
        await connect(service, room, {"token": "invalid"})
    await service.disconnect(room, host, connection)
    assert room.host_id == players[1][0].id
    assert host.id not in room.players
    with pytest.raises(GameError):
        await connect(service, room, {"token": host.token})


async def test_rotation_word_privacy_timeout_and_scoring(service, monkeypatch):
    allowances = iter([10000, 20000])
    monkeypatch.setattr("app.service.random.randint", lambda low, high: next(allowances))
    room, players = await make_room(service, 3)
    await act(service, room, players[1], StartGame(type="start_game"))
    assert room.phase == Phase.WAITING
    await act(service, room, players[0], StartGame(type="start_game"))
    assert room.game.rotation == [p.id for p, _ in players]
    assert room.current_round.ink == room.current_round.ink_allowance == 10000
    assert service.snapshot(room, players[1][0])["word_options"] is None
    service.clock.now += 10
    async with room.lock:
        service.advance_deadline(room)
    assert room.phase == Phase.DRAWING
    assert service.snapshot(room, players[1][0])["word"] is None
    assert room.current_round.word in room.current_round.options
    service.clock.now += 30
    guess = Guess(type="submit_guess", text=room.current_round.word.upper(), **round_ref(room))
    await asyncio.gather(*(act(service, room, players[1], guess) for _ in range(2)))
    assert players[1][0].score == 300
    assert room.phase == Phase.DRAWING
    service.clock.now += 10
    await act(service, room, players[2], guess)
    assert room.phase == Phase.ROUND_END
    assert players[2][0].score == 250
    assert players[0][0].score == 275
    assert all(item["system"] for item in room.chat)
    service.advance_deadline(room)
    assert room.current_round.artist_id == players[1][0].id
    assert room.current_round.ink == room.current_round.ink_allowance == 20000


async def test_words_do_not_repeat_within_game(service, monkeypatch):
    monkeypatch.setattr("app.rules.random.sample", lambda population, count: population[:count])
    room, players = await make_room(service, 5)
    await act(service, room, players[0], StartGame(type="start_game"))
    offered = set()
    selected = set()
    for index in range(5):
        round_ = room.current_round
        assert len(set(round_.options)) == 2
        assert offered.isdisjoint(round_.options)
        offered.update(round_.options)
        if index % 2 == 0:
            await act(service, room, players[index], SelectWord(
                type="select_word", word=round_.options[0], **round_ref(room)))
        else:
            service.advance_deadline(room)
        assert round_.word not in selected
        selected.add(round_.word)
        service.advance_deadline(room)
        service.advance_deadline(room)
    assert room.phase == Phase.GAME_OVER
    assert len(offered) == 10
    assert len(selected) == 5


@pytest.mark.parametrize("first_seconds,second_seconds,expected_scores", [
    (60, 30, (300, 375)),
    (30, 60, (375, 300)),
    (60, 60, (450, 450)),
    (60, 0, (150, 300)),
])
async def test_two_player_game_scores(service, first_seconds, second_seconds, expected_scores):
    room, players = await make_room(service)
    await start_drawing(service, room, players)
    service.clock.now += 90 - first_seconds
    await act(service, room, players[1], Guess(
        type="submit_guess", text=room.current_round.word, **round_ref(room)))
    assert room.phase == Phase.ROUND_END
    service.advance_deadline(room)
    await act(service, room, players[1], SelectWord(
        type="select_word", word=room.current_round.options[0], **round_ref(room)))
    service.clock.now += 90 - second_seconds
    if second_seconds:
        await act(service, room, players[0], Guess(
            type="submit_guess", text=room.current_round.word, **round_ref(room)))
    else:
        service.advance_deadline(room)
    service.advance_deadline(room)
    assert room.phase == Phase.GAME_OVER
    assert tuple(player.score for player, _ in players) == expected_scores


async def test_drawing_permissions_ink_undo_and_concurrency(service):
    room, players = await make_room(service)
    await start_drawing(service, room, players)
    round_ = room.current_round
    await act(service, room, players[1], draw(room))
    assert not round_.events
    await act(service, room, players[0], draw(room))
    await act(service, room, players[0], draw(room, action_id="b", kind="erase"))
    await act(service, room, players[0], EndStroke(type="end_stroke", stroke_id="s", **round_ref(room)))
    assert round_.ink == round_.ink_allowance - 15
    await act(service, room, players[0], Undo(type="undo", action_id="undo", **round_ref(room)))
    assert round_.events[-1]["kind"] == "undo"
    assert round_.ink == round_.ink_allowance - 15
    round_.ink = 15
    await asyncio.gather(
        act(service, room, players[0], draw(room, "c", "second")),
        act(service, room, players[0], draw(room, "d", "third")),
    )
    assert round_.ink == 5
    assert [e["seq"] for e in round_.events] == [1, 2, 3, 4]
    await act(service, room, players[0], draw(room, "c", "second"))
    assert round_.ink == 5
    await act(service, room, players[0], draw(room, "e", "second", distance=0))
    assert round_.ink == 4
    assert any(msg["type"] == "drawing_rejected" for msg in drain(players[0][1]))


async def test_artist_disconnect_skip_reconnect_and_expiration(service):
    room, players = await make_room(service, 4)
    await start_drawing(service, room, players)
    await act(service, room, players[0], draw(room))
    await service.disconnect(room, *players[1])
    assert room.phase == Phase.DRAWING
    restored, conn = await connect(service, room, {"token": players[1][0].token})
    assert restored is players[1][0]
    sync = next(message for message in drain(conn) if message["type"] == "state_sync")
    assert len(sync["events"]) == 1 and sync["ink"] == room.current_round.ink_allowance - 10
    assert sync["ink_allowance"] == room.current_round.ink_allowance
    await service.disconnect(room, restored, conn)
    await service.disconnect(room, *players[0])
    assert room.phase == Phase.ROUND_END
    assert room.host_id == players[2][0].id
    service.advance_deadline(room)
    assert room.current_round.number == 3
    assert room.current_round.artist_id == players[2][0].id
    code = room.code
    await service.expire(room)
    assert code not in service.rooms and not room.players
    assert players[2][1].closed.is_set()
    assert any(message["type"] == "room_expired" for message in drain(players[2][1]))


async def test_deadline_rejects_late_guesses(service):
    room, players = await make_room(service)
    await start_drawing(service, room, players)
    service.clock.now += 90
    await act(service, room, players[1], Guess(type="submit_guess", text=room.current_round.word, **round_ref(room)))
    assert players[1][0].score == 0
    assert room.phase == Phase.ROUND_END


async def test_connected_guessers_end_round(service):
    room, players = await make_room(service, 3)
    await start_drawing(service, room, players)
    await act(service, room, players[1], Guess(type="submit_guess", text=room.current_round.word, **round_ref(room)))
    await service.disconnect(room, *players[2])
    assert room.phase == Phase.ROUND_END


async def test_private_close_guess_and_chat_permissions(service, monkeypatch):
    monkeypatch.setattr("app.service.word_options", lambda excluded: ("apple", "banana"))
    room, players = await make_room(service, 3)
    await start_drawing(service, room, players)
    for _, connection in players:
        drain(connection)
    await act(service, room, players[1], Guess(type="submit_guess", text="aple", **round_ref(room)))
    assert any(m["type"] == "guess_close" for m in drain(players[1][1]))
    assert not any(m["type"] == "guess_close" for m in drain(players[2][1]))
    await act(service, room, players[1], Guess(type="submit_guess", text=" APPLE ", **round_ref(room)))
    score = players[1][0].score
    await act(service, room, players[1], Guess(type="submit_guess", text="different", **round_ref(room)))
    await act(service, room, players[0], Guess(type="submit_guess", text="apple", **round_ref(room)))
    assert players[1][0].score == score
    assert not any(item["text"].strip().lower() in ("apple", "different") for item in room.chat)
    assert room.phase == Phase.DRAWING


async def test_real_expiration_timer():
    service = RoomService(replace(Settings(), room_lifetime=0.03))
    try:
        credentials = await service.create("Host")
        room = service.get_room(credentials["room_code"])
        _, connection = await connect(service, room, credentials)
        await asyncio.wait_for(connection.closed.wait(), timeout=1)
        assert room.code not in service.rooms
    finally:
        await service.shutdown()

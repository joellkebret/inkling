from dataclasses import replace
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

ORIGIN = {"origin": "http://localhost:5173"}


def receive(socket, type_, phase=None):
    for _ in range(40):
        data = socket.receive_json()
        if data["type"] == type_ and (phase is None or data.get("phase") == phase):
            return data
    raise AssertionError(f"Did not receive {type_} {phase}")


def authenticate(socket, session):
    socket.send_json({"type": "authenticate", "token": session["token"]})
    receive(socket, "authenticated")
    return receive(socket, "state_sync")


def ref(state):
    return {"game_id": state["game_id"], "round_id": state["round_id"]}


def test_complete_game_and_replay():
    app = create_app(replace(Settings(), transition_seconds=0.05))
    with TestClient(app) as client:
        assert client.get("/health").json() == {"status": "ok"}
        host = client.post("/rooms", json={"name": "Ada"}).json()
        code = host["room_code"]
        guest = client.post(f"/rooms/{code}/join", json={"name": "Bob"}).json()
        with client.websocket_connect(f"/ws/{code}", headers=ORIGIN) as a:
            authenticate(a, host)
            with client.websocket_connect(f"/ws/{code}", headers=ORIGIN) as b:
                authenticate(b, guest)
                a.send_json({"type": "start_game"})
                selecting = receive(a, "room_state", "WORD_SELECTION")
                public = receive(b, "room_state", "WORD_SELECTION")
                assert public["word_options"] is None
                assert host["token"] not in str(public) and guest["token"] not in str(selecting)
                assert len(selecting["word_options"]) == 2
                assert client.post(f"/rooms/{code}/join", json={"name": "Late"}).status_code == 409
                word = selecting["word_options"][0]
                a.send_json({"type": "select_word", "word": word, **ref(selecting)})
                drawing = receive(a, "room_state", "DRAWING")
                assert 10000 <= drawing["ink"] == drawing["ink_allowance"] <= 20000
                assert public["ink_allowance"] == drawing["ink_allowance"]
                assert receive(b, "room_state", "DRAWING")["word"] is None
                a.send_json({"type": "draw", **ref(drawing), "action_id": "a", "stroke_id": "s",
                             "start": {"x": 1, "y": 1}, "end": {"x": 11, "y": 1},
                             "width": 4, "color": "#123456"})
                assert receive(a, "drawing_event")["event"]["seq"] == 1
                event = receive(b, "drawing_event")
                assert event["ink"] == drawing["ink_allowance"] - 10
                b.send_json({"type": "request_sync"})
                assert receive(b, "state_sync")["events"] == [event["event"]]
                b.send_json({"type": "submit_guess", "text": word.upper(), **ref(drawing)})
                ended = receive(a, "room_state", "ROUND_END")
                assert ended["word"] == word
                second = receive(b, "room_state", "WORD_SELECTION")
                assert second["round_number"] == 2
                word = second["word_options"][0]
                b.send_json({"type": "select_word", "word": word, **ref(second)})
                receive(a, "room_state", "DRAWING")
                a.send_json({"type": "submit_guess", "text": word, **ref(second)})
                final = receive(a, "room_state", "GAME_OVER")
                assert len(final["final_scores"]) == 2
                assert all(player["score"] > 0 for player in final["final_scores"])
                a.send_json({"type": "request_replay", "game_id": final["game_id"]})
                replay = receive(a, "replay_data")
                assert len(replay["rounds"]) == 2
                assert replay["rounds"][0]["events"][0]["seq"] == 1
                a.send_json({"type": "start_game"})
                restarted = receive(a, "room_state", "WORD_SELECTION")
                assert restarted["game_id"] != final["game_id"]
                assert all(player["score"] == 0 for player in restarted["players"])


def test_reconnect_and_canvas_recovery():
    app = create_app()
    with TestClient(app) as client:
        host = client.post("/rooms", json={"name": "Ada"}).json()
        code = host["room_code"]
        guest = client.post(f"/rooms/{code}/join", json={"name": "Bob"}).json()
        third = client.post(f"/rooms/{code}/join", json={"name": "Cy"}).json()
        with client.websocket_connect(f"/ws/{code}", headers=ORIGIN) as a, client.websocket_connect(f"/ws/{code}", headers=ORIGIN) as c:
            authenticate(a, host)
            authenticate(c, third)
            with client.websocket_connect(f"/ws/{code}", headers=ORIGIN) as b:
                authenticate(b, guest)
                a.send_json({"type": "start_game"})
                selection = receive(a, "room_state", "WORD_SELECTION")
                a.send_json({"type": "select_word", "word": selection["word_options"][0], **ref(selection)})
                drawing = receive(a, "room_state", "DRAWING")
                a.send_json({"type": "draw", **ref(drawing), "action_id": "a", "stroke_id": "s",
                             "start": {"x": 0, "y": 0}, "end": {"x": 10, "y": 0},
                             "width": 2, "color": "#123456"})
                receive(b, "drawing_event")
            with client.websocket_connect(f"/ws/{code}", headers=ORIGIN) as restored:
                sync = authenticate(restored, guest)
                assert sync["phase"] == "DRAWING"
                assert sync["players"][1]["id"] == guest["player_id"]
                assert sync["events"][0]["seq"] == 1 and sync["ink"] == drawing["ink_allowance"] - 10
                assert sync["ink_allowance"] == drawing["ink_allowance"]


def test_expired_room_closes_websocket():
    app = create_app(replace(Settings(), room_lifetime=0.15))
    with TestClient(app) as client:
        session = client.post("/rooms", json={"name": "Ada"}).json()
        with client.websocket_connect(f"/ws/{session['room_code']}", headers=ORIGIN) as socket:
            authenticate(socket, session)
            receive(socket, "room_expired")
        assert client.post(f"/rooms/{session['room_code']}/join", json={"name": "Late"}).status_code == 404


def test_scheduled_word_and_round_timeouts():
    app = create_app(replace(Settings(), word_seconds=0.08, drawing_seconds=0.12, transition_seconds=0.05))
    with TestClient(app) as client:
        host = client.post("/rooms", json={"name": "Ada"}).json()
        code = host["room_code"]
        guest = client.post(f"/rooms/{code}/join", json={"name": "Bob"}).json()
        with client.websocket_connect(f"/ws/{code}", headers=ORIGIN) as a:
            authenticate(a, host)
            with client.websocket_connect(f"/ws/{code}", headers=ORIGIN) as b:
                authenticate(b, guest)
                a.send_json({"type": "start_game"})
                selecting = receive(a, "room_state", "WORD_SELECTION")
                drawing = receive(a, "room_state", "DRAWING")
                assert drawing["word"] in selecting["word_options"]
                assert receive(b, "room_state", "DRAWING")["word"] is None
                assert receive(a, "room_state", "ROUND_END")["word"] == drawing["word"]
                final = receive(a, "room_state", "GAME_OVER")
                assert all(player["score"] == 0 for player in final["final_scores"])

"""Load test one real four-player game per Locust user."""
import json
import logging
import math
import os
import random
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import gevent
from gevent.queue import Empty, Queue
from locust import HttpUser, constant, events, task
from locust.runners import MasterRunner
from websocket import WebSocket, WebSocketException, create_connection


PLAYERS = 4
DRAW_HZ = float(os.getenv("LOCUST_DRAW_HZ", "5"))
if not math.isfinite(DRAW_HZ) or not 0 < DRAW_HZ <= 60:
    raise ValueError("LOCUST_DRAW_HZ must be between 0 and 60")
GUESS_INTERVAL = 5
TIMEOUT = 10
DEADLINE_MARGIN = 0.25
ORIGIN = os.getenv("LOCUST_WS_ORIGIN", "http://localhost:5173")
# Complete a circle about every two seconds, using at most 7,070 ink per round.
CIRCLE_SEGMENTS = max(3, round(DRAW_HZ * 2))
CIRCLE = [
    {"x": 400 + 25 * math.cos(2 * math.pi * i / CIRCLE_SEGMENTS),
     "y": 300 + 25 * math.sin(2 * math.pi * i / CIRCLE_SEGMENTS)}
    for i in range(CIRCLE_SEGMENTS)
]
logger = logging.getLogger(__name__)
worker_drawing_rooms = {}


@dataclass
class Broadcast:
    started: float
    recipients: set[str]
    size: int = 0


@dataclass
class Player:
    id: str
    socket: WebSocket
    state: dict = field(default_factory=dict)
    state_received: float = 0


class GameFailure(Exception):
    pass


class GameUser(HttpUser):
    """One user owns four independent sockets and repeatedly plays full games."""

    wait_time = constant(1)
    drawing_rooms = 0
    peak_drawing_rooms = 0

    def on_start(self):
        self.players = []
        self.readers = []
        self.inbox = Queue()
        self.pending = {}
        self.drawing = False

    def metric(self, name, started, size=0, error=None, received=None):
        self.environment.events.request.fire(
            request_type="WS", name=name,
            response_time=((received if received is not None else time.perf_counter()) - started) * 1000,
            response_length=size, exception=error,
        )

    def send(self, player, message):
        player.socket.send(json.dumps(message, separators=(",", ":")))

    def receive(self, player):
        try:
            while True:
                raw = player.socket.recv()
                if not raw:
                    raise GameFailure("WebSocket closed")
                self.inbox.put((player, json.loads(raw), len(raw), time.perf_counter()))
        except (OSError, ValueError, WebSocketException, GameFailure) as error:
            self.inbox.put((player, error, 0, time.perf_counter()))

    def open_room(self):
        url = urlsplit(self.host)
        scheme = "wss" if url.scheme == "https" else "ws"
        for index in range(PLAYERS):
            path = "/rooms" if index == 0 else f"/rooms/{self.code}/join"
            name = "/rooms" if index == 0 else "/rooms/:code/join"
            with self.client.post(path, json={"name": f"Player {index + 1}"},
                                  name=name, timeout=TIMEOUT, catch_response=True) as response:
                if not response.ok:
                    response.failure(f"Room setup failed: {response.status_code}")
                    raise GameFailure(f"Room setup failed: {response.status_code}")
                try:
                    credentials = response.json()
                    self.code = credentials["room_code"]
                    token = credentials["token"]
                    player_id = credentials["player_id"]
                except (KeyError, ValueError) as error:
                    response.failure("Invalid room credentials")
                    raise GameFailure("Invalid room credentials") from error
            ws_url = urlunsplit((scheme, url.netloc, f"/ws/{self.code}", "", ""))
            started = time.perf_counter()
            try:
                socket = create_connection(ws_url, origin=ORIGIN, timeout=TIMEOUT)
                player = Player(player_id, socket)
                self.players.append(player)
                self.readers.append(gevent.spawn(self.receive, player))
                self.send(player, {"type": "authenticate", "token": token})
                # The server sends a private state snapshot after authentication.
                self.wait_until(lambda: player.state)
            except (OSError, WebSocketException, GameFailure) as error:
                self.metric("connect and authenticate", started, error=error)
                raise
            self.metric("connect and authenticate", started)
        self.wait_until(lambda: all(len(p.state["players"]) == PLAYERS and
                                    all(member["connected"] for member in p.state["players"])
                                    for p in self.players))

    def track(self, name, key, player, message):
        self.pending[(name, key)] = Broadcast(time.perf_counter(), {p.id for p in self.players})
        self.send(player, message)

    def acknowledge(self, name, key, player, size, received):
        broadcast = self.pending.get((name, key))
        if broadcast is None or player.id not in broadcast.recipients:
            return
        broadcast.recipients.remove(player.id)
        broadcast.size += size
        if not broadcast.recipients:
            self.metric(name, broadcast.started, broadcast.size, received=received)
            del self.pending[(name, key)]

    def process_message(self, timeout):
        try:
            player, message, size, received = self.inbox.get(timeout=max(0, timeout))
        except Empty:
            return
        if isinstance(message, Exception):
            raise GameFailure("WebSocket receive failed") from message
        kind = message["type"]
        if kind in ("error", "drawing_rejected", "room_expired"):
            raise GameFailure(f"{kind}: {message.get('code', 'room_expired')}")
        if kind in ("room_state", "state_sync"):
            player.state = message
            player.state_received = received
            for entry in message["chat"]:
                self.acknowledge("guess broadcast", entry["text"], player, size, received)
        elif kind == "drawing_event":
            self.acknowledge("draw broadcast", message["event"]["action_id"], player, size, received)

    def check_pending(self):
        now = time.perf_counter()
        for broadcast in self.pending.values():
            if now - broadcast.started > TIMEOUT:
                raise GameFailure("Broadcast did not reach all four players within 10 seconds")

    def wait_until(self, condition, timeout=TIMEOUT):
        deadline = time.perf_counter() + timeout
        while not condition():
            remaining = deadline - time.perf_counter()
            if remaining <= 0:
                raise GameFailure("Timed out waiting for game state")
            self.process_message(min(remaining, 0.25))
            self.check_pending()

    def phase(self, phase):
        return all(player.state.get("phase") == phase for player in self.players)

    def set_drawing(self, drawing):
        if drawing != self.drawing:
            self.drawing = drawing
            GameUser.drawing_rooms += 1 if drawing else -1
            GameUser.peak_drawing_rooms = max(GameUser.peak_drawing_rooms, GameUser.drawing_rooms)

    def draw_round(self, artist, ref):
        now = time.perf_counter()
        # Convert the server's wall-clock deadline to a local monotonic deadline.
        end = artist.state_received + (artist.state["deadline"] - artist.state["server_time"]) / 1000
        next_draw = now + random.uniform(0, 1 / DRAW_HZ)
        guessers = [player for player in self.players if player is not artist]
        next_guesses = {player.id: now + random.uniform(0, GUESS_INTERVAL) for player in guessers}
        segment = 0
        stroke_id = uuid4().hex
        self.set_drawing(True)
        try:
            while self.phase("DRAWING") and time.perf_counter() < end - DEADLINE_MARGIN:
                now = time.perf_counter()
                if now >= next_draw:
                    action_id = uuid4().hex
                    self.track("draw broadcast", action_id, artist, {
                        **ref, "type": "draw", "action_id": action_id, "stroke_id": stroke_id,
                        "start": CIRCLE[segment], "end": CIRCLE[(segment + 1) % len(CIRCLE)],
                        "width": 4, "color": "#22252b",
                    })
                    segment = (segment + 1) % len(CIRCLE)
                    if segment == 0:
                        self.send(artist, {**ref, "type": "end_stroke", "stroke_id": stroke_id})
                        stroke_id = uuid4().hex
                    # Preserve the average cadence despite timer jitter, without replaying a backlog.
                    next_draw = max(next_draw + 1 / DRAW_HZ, now)
                for player in guessers:
                    if now >= next_guesses[player.id]:
                        # Independent guess timing avoids making all three players act simultaneously.
                        guess = f"guess-{uuid4().hex[:12]}"
                        self.track("guess broadcast", guess, player,
                                   {**ref, "type": "submit_guess", "text": guess})
                        next_guesses[player.id] = now + GUESS_INTERVAL
                next_action = min(next_draw, min(next_guesses.values()), end - DEADLINE_MARGIN)
                self.process_message(next_action - time.perf_counter())
                self.check_pending()
            self.wait_until(lambda: not self.pending)
        finally:
            self.set_drawing(False)

    def play_game(self):
        self.send(self.players[0], {"type": "start_game"})
        for _ in range(PLAYERS):
            self.wait_until(lambda: self.phase("WORD_SELECTION"))
            state = self.players[0].state
            artist = next(p for p in self.players if p.id == state["artist_id"])
            ref = {"game_id": state["game_id"], "round_id": state["round_id"]}
            self.send(artist, {**ref, "type": "select_word", "word": artist.state["word_options"][0]})
            self.wait_until(lambda: self.phase("DRAWING"))
            self.draw_round(artist, ref)
            self.wait_until(lambda: self.phase("ROUND_END"))
        self.wait_until(lambda: self.phase("GAME_OVER"))

    @task
    def game(self):
        started = time.perf_counter()
        try:
            if not self.players:
                self.open_room()
            self.play_game()
            self.metric("complete game", started)
        except (OSError, ValueError, KeyError, WebSocketException, GameFailure) as error:
            self.metric("game failure", started, error=error)
            self.close_room(error)

    def close_room(self, error=None):
        self.set_drawing(False)
        if error is not None:
            for (name, _), broadcast in self.pending.items():
                self.metric(name, broadcast.started, broadcast.size, error)
        self.pending.clear()
        gevent.killall(self.readers)
        for player in self.players:
            player.socket.shutdown()
        self.players.clear()
        self.readers.clear()
        self.inbox = Queue()

    def on_stop(self):
        self.close_room()


@events.test_start.add_listener
def report_concurrency(environment, **kwargs):
    GameUser.peak_drawing_rooms = 0
    worker_drawing_rooms.clear()

    def report():
        while True:
            gevent.sleep(5)
            drawing_rooms = GameUser.drawing_rooms
            if isinstance(environment.runner, MasterRunner):
                workers = environment.runner.clients.running + environment.runner.clients.spawning
                drawing_rooms = sum(worker_drawing_rooms.get(worker.id, 0) for worker in workers)
                GameUser.peak_drawing_rooms = max(GameUser.peak_drawing_rooms, drawing_rooms)
            logger.info("Drawing games: %d (peak %d)", drawing_rooms, GameUser.peak_drawing_rooms)

    environment.drawing_reporter = gevent.spawn(report)


@events.report_to_master.add_listener
def report_worker_concurrency(client_id, data, **kwargs):
    data["drawing_rooms"] = GameUser.drawing_rooms


@events.worker_report.add_listener
def receive_worker_concurrency(client_id, data, **kwargs):
    worker_drawing_rooms[client_id] = data.get("drawing_rooms", 0)


@events.test_stop.add_listener
def stop_reporting(environment, **kwargs):
    environment.drawing_reporter.kill()
    logger.info("Peak drawing games: %d", GameUser.peak_drawing_rooms)

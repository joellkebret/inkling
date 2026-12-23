"""Room state and lifecycle. All room mutations run under the room lock."""
import asyncio
import random
import secrets
import string
import time
from typing import Callable

from .config import Settings
from .models import Connection, Game, Phase, Player, Room, Round
from .rules import artist_score, guesser_score, ink_cost, levenshtein, normalize, remaining_seconds, word_options
from .schemas import Chat, Draw, EndStroke, Guess, Leave, Replay, SelectWord, StartGame, Sync, Undo
from .server_schemas import server_message


class GameError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


class RoomService:
    def __init__(self, settings: Settings, clock: Callable[[], float] = time.monotonic):
        self.settings = settings
        self.clock = clock
        self.rooms: dict[str, Room] = {}
        self.registry_lock = asyncio.Lock()
        self.tasks: set[asyncio.Task] = set()

    def task(self, coroutine):
        # Keep track of background tasks so they can be stopped on shutdown
        task = asyncio.create_task(coroutine)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return task

    async def shutdown(self):
        tasks = list(self.tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        for room in self.rooms.values():
            for player in room.players.values():
                if player.connection:
                    player.connection.close(1001)
        self.rooms.clear()

    def generate_code(self) -> str:
        return "".join(secrets.choice(string.ascii_uppercase) for _ in range(4))

    async def create(self, name: str) -> dict:
        # Hold the registry lock while generating and reserving a room code
        async with self.registry_lock:
            for _ in range(100):
                code = self.generate_code()
                existing = self.rooms.get(code)
                if existing is None:
                    break
                if existing.expires_at <= self.clock():
                    # Expired codes can be reused even if cleanup hasn't run yet
                    self.task(self.expire(existing))
                    break
            else:
                raise GameError("capacity", "Room code capacity reached. Try again.", 503)
            room = Room(code, self.clock() + self.settings.room_lifetime)
            self.rooms[code] = room
            player = self.reserve(room, name)
            room.host_id = player.id
            room.expiry_task = self.task(self.expire_after(room))
        return self.credentials(room, player)

    async def join(self, code: str, name: str) -> dict:
        room = self.get_room(code)
        async with room.lock:
            self.ensure_live(room)
            self.prune_reservations(room)
            if room.active:
                raise GameError("game_active", "This game is already underway.", 409)
            if len(room.players) >= 5:
                raise GameError("room_full", "This room is full.", 409)
            player = self.reserve(room, name)
            self.publish_state(room)
            return self.credentials(room, player)

    def reserve(self, room: Room, name: str) -> Player:
        # Reserve a seat until the player's WebSocket connects
        player = Player(secrets.token_hex(8), name, secrets.token_urlsafe(32),
                        self.clock() + self.settings.reservation_lifetime)
        room.players[player.id] = player
        player.reservation_task = self.task(self.expire_reservation(room, player))
        return player

    @staticmethod
    def cancel_reservation(player: Player):
        if player.reservation_task and player.reservation_task is not asyncio.current_task():
            player.reservation_task.cancel()
        player.reservation_task = None

    @staticmethod
    def credentials(room: Room, player: Player) -> dict:
        return {"room_code": room.code, "token": player.token, "player_id": player.id}

    def get_room(self, code: str) -> Room:
        room = self.rooms.get(code.upper())
        if room is None or room.expires_at <= self.clock():
            raise GameError("room_unavailable", "Room has expired or does not exist.", 404)
        return room

    def ensure_live(self, room: Room):
        if room.phase == Phase.EXPIRED or self.clock() >= room.expires_at:
            raise GameError("room_expired", "This room has expired.", 410)

    def prune_reservations(self, room: Room):
        for player in list(room.players.values()):
            if not player.ever_connected and player.reservation_deadline <= self.clock():
                self.cancel_reservation(player)
                room.players.pop(player.id)
        self.transfer_host(room)

    async def expire_reservation(self, room: Room, player: Player):
        await asyncio.sleep(max(0, player.reservation_deadline - self.clock()))
        async with room.lock:
            if room.phase != Phase.EXPIRED and not player.ever_connected and room.players.get(player.id) is player:
                self.cancel_reservation(player)
                room.players.pop(player.id)
                self.transfer_host(room)
                self.publish_state(room)

    async def expire_after(self, room: Room):
        await asyncio.sleep(max(0, room.expires_at - self.clock()))
        await self.expire(room)

    async def expire(self, room: Room):
        async with room.lock:
            if room.phase == Phase.EXPIRED:
                return
            room.phase = Phase.EXPIRED
            self.cancel_timer(room)
            if room.expiry_task and room.expiry_task is not asyncio.current_task():
                room.expiry_task.cancel()
            room.expiry_task = None
            for player in room.players.values():
                self.cancel_reservation(player)
                if player.connection:
                    player.connection.send(server_message({"type": "room_expired", "room_code": room.code}))
                    player.connection.close(4004)
            room.players.clear()
            room.game = None
            room.chat.clear()
            async with self.registry_lock:
                # The same code may already belong to a new room
                if self.rooms.get(room.code) is room:
                    del self.rooms[room.code]

    def transfer_host(self, room: Room):
        # Players are kept in join order, so use the next connected player
        host = room.players.get(room.host_id or "")
        if host is None or not host.connected:
            room.host_id = next((p.id for p in room.players.values() if p.connected), None)

    async def authenticate(self, room: Room, token: str, connection: Connection) -> Player:
        async with room.lock:
            self.ensure_live(room)
            player = next((p for p in room.players.values()
                           if not p.departed and secrets.compare_digest(p.token.encode(), token.encode())), None)
            if player is None or (not player.ever_connected and player.reservation_deadline <= self.clock()):
                raise GameError("invalid_session", "Your session is no longer valid.", 401)
            if player.connected:
                raise GameError("duplicate_connection", "This player is already connected.", 409)
            player.connection = connection
            player.ever_connected = True
            self.cancel_reservation(player)
            self.transfer_host(room)
            # Send the full state and drawing history when a player connects
            connection.send(server_message({"type": "authenticated", "room_code": room.code, "player_id": player.id}))
            connection.send(self.snapshot(room, player, sync=True))
            self.publish_state(room)
            return player

    async def disconnect(self, room: Room, player: Player, connection: Connection, leave: bool = False):
        async with room.lock:
            # An old socket shouldn't disconnect a newer session
            if player.connection is not connection:
                return
            self.disconnect_locked(room, player, leave)

    def disconnect_locked(self, room: Room, player: Player, leave: bool = False):
        if player.connection:
            player.connection.close()
        player.connection = None
        if room.phase == Phase.EXPIRED:
            return
        if leave:
            player.departed = True
            player.token = ""
        # Keep disconnected players in the game so they can reconnect
        if not room.active:
            room.players.pop(player.id, None)
        self.transfer_host(room)
        round_ = room.current_round
        if round_ and room.phase in (Phase.WORD_SELECTION, Phase.DRAWING):
            if player.id == round_.artist_id:
                self.end_round(room)
                return
            if room.phase == Phase.DRAWING and self.all_guessed(room):
                self.end_round(room)
                return
        self.publish_state(room)

    def envelope(self, room: Room, type_: str, **payload) -> dict:
        return server_message({"type": type_, "room_code": room.code,
                               "game_id": room.game.id if room.game else None,
                               "round_id": room.current_round.id if room.current_round else None, **payload})

    def broadcast(self, room: Room, message: dict):
        # Queue the message for each player without waiting on their socket
        for player in room.players.values():
            if player.connection:
                player.connection.send(message)

    def snapshot(self, room: Room, player: Player, sync: bool = False) -> dict:
        round_ = room.current_round
        now = self.clock()
        # Convert monotonic deadlines to timestamps the browser can use
        wall = time.time() * 1000
        artist = round_ is not None and round_.artist_id == player.id
        state = self.envelope(
            room, "state_sync" if sync else "room_state",
            version=room.version, phase=room.phase, host_id=room.host_id,
            players=[p.public() for p in room.players.values() if p.ever_connected],
            server_time=wall, expires_at=wall + (room.expires_at - now) * 1000,
            deadline=wall + (room.deadline - now) * 1000 if room.deadline is not None else None,
            round_number=room.game.index + 1 if room.game and room.phase != Phase.GAME_OVER else
                         len(room.game.rotation) if room.game else 0,
            total_rounds=len(room.game.rotation) if room.game else 0,
            artist_id=round_.artist_id if round_ else None,
            ink=round_.ink if round_ else 0,
            ink_allowance=round_.ink_allowance if round_ else 0,
            guessed_ids=list(round_.guessed) if round_ else [],
            participating=bool(room.game and player.id in room.game.rotation),
            chat=list(room.chat),
            # Only the artist can see the word until the round ends
            word_options=list(round_.options) if artist and room.phase == Phase.WORD_SELECTION else None,
            word=round_.word if round_ and (artist or room.phase in (Phase.ROUND_END, Phase.GAME_OVER)) else None,
            final_scores=list(room.game.final_scores) if room.game and room.phase == Phase.GAME_OVER else [],
            events=list(round_.events) if sync and round_ else [] if sync else None,
        )
        return state

    def publish_state(self, room: Room):
        room.version += 1
        round_ = room.current_round
        snapshots = {}
        for player in room.players.values():
            if player.connection:
                # Players with the same role and participation status receive identical state.
                projection = (round_ is not None and round_.artist_id == player.id,
                              bool(room.game and player.id in room.game.rotation))
                if projection not in snapshots:
                    snapshots[projection] = self.snapshot(room, player)
                player.connection.send(snapshots[projection])

    def add_chat(self, room: Room, text: str, player: Player | None = None):
        room.chat.append({"id": secrets.token_hex(8), "text": text,
                          "player_id": player.id if player else None,
                          "name": player.name if player else "Inkling", "system": player is None})
        room.chat = room.chat[-100:]

    def cancel_timer(self, room: Room):
        if room.timer and room.timer is not asyncio.current_task():
            room.timer.cancel()
        room.timer = None

    def schedule(self, room: Room, phase: Phase, duration: float):
        self.cancel_timer(room)
        room.phase = phase
        room.deadline = self.clock() + duration
        room.timer = self.task(self.phase_timer(room, phase, room.deadline, room.current_round))

    async def phase_timer(self, room: Room, phase: Phase, deadline: float, round_: Round | None):
        await asyncio.sleep(max(0, deadline - self.clock()))
        async with room.lock:
            # Make sure this timer still belongs to the current phase and round
            if room.phase == phase and room.deadline == deadline and room.current_round is round_:
                if self.clock() >= room.expires_at:
                    return
                self.advance_deadline(room)

    def advance_deadline(self, room: Room):
        if room.phase == Phase.WORD_SELECTION:
            self.start_drawing(room, random.choice(room.current_round.options))
        elif room.phase == Phase.DRAWING:
            self.end_round(room)
        elif room.phase == Phase.ROUND_END:
            room.game.index += 1
            self.next_round(room)

    def start_game(self, room: Room, player: Player):
        if room.active or room.host_id != player.id:
            raise GameError("forbidden", "Only the host can start a waiting game.")
        participants = [p for p in room.players.values() if p.connected]
        if len(participants) < 2:
            raise GameError("not_enough_players", "At least two connected players are required.")
        for pending in list(room.players.values()):
            if not pending.connected:
                self.cancel_reservation(pending)
                room.players.pop(pending.id, None)
        for p in room.players.values():
            p.score = 0
        # Save the original player rotation for the entire game
        room.game = Game(secrets.token_hex(8), [p.id for p in participants], {p.id: p.name for p in participants})
        room.chat.clear()
        if len(participants) == 2:
            self.add_chat(room, "Two-player game: the artist earns half the usual points.")
        self.next_round(room)

    def next_round(self, room: Room):
        game = room.game
        # Skip players who are disconnected when their turn comes up
        while game.index < len(game.rotation):
            player = room.players.get(game.rotation[game.index])
            if player and player.connected:
                break
            self.add_chat(room, f"{game.player_names[game.rotation[game.index]]}'s turn was skipped.")
            game.index += 1
        if game.index >= len(game.rotation):
            self.finish_game(room)
            return
        # Exclude both words offered in every previous round
        offered_words = {word for previous in game.rounds for word in previous.options}
        round_ = Round(secrets.token_hex(8), game.index + 1, game.rotation[game.index],
                       word_options(offered_words),
                       random.randint(self.settings.min_ink_allowance, self.settings.max_ink_allowance))
        game.rounds.append(round_)
        self.schedule(room, Phase.WORD_SELECTION, self.settings.word_seconds)
        self.add_chat(room, f"{game.player_names[round_.artist_id]} is choosing a word.")
        self.publish_state(room)

    def start_drawing(self, room: Room, word: str):
        round_ = room.current_round
        round_.word = word
        round_.started_at = self.clock()
        self.schedule(room, Phase.DRAWING, self.settings.drawing_seconds)
        self.publish_state(room)
        if self.all_guessed(room):
            self.end_round(room)

    def all_guessed(self, room: Room) -> bool:
        round_ = room.current_round
        return all(pid in round_.guessed for pid in room.game.rotation
                   if pid != round_.artist_id and pid in room.players and room.players[pid].connected)

    def end_round(self, room: Room):
        round_ = room.current_round
        if room.phase not in (Phase.DRAWING, Phase.WORD_SELECTION):
            return
        self.complete_stroke(round_)
        round_.ended_at = self.clock()
        if round_.word is None:
            round_.word = random.choice(round_.options)
        artist = room.players.get(round_.artist_id)
        if artist:
            artist.score += artist_score(list(round_.guessed.values()), len(room.game.rotation))
        self.add_chat(room, f"The word was {round_.word}.")
        self.schedule(room, Phase.ROUND_END, self.settings.transition_seconds)
        self.publish_state(room)

    def finish_game(self, room: Room):
        self.cancel_timer(room)
        room.deadline = None
        room.phase = Phase.GAME_OVER
        game = room.game
        game.final_scores = sorted([
            {"id": pid, "name": game.player_names[pid], "score": room.players[pid].score}
            for pid in game.rotation
        ], key=lambda p: -p["score"])
        for player in list(room.players.values()):
            if not player.connected and player.ever_connected:
                room.players.pop(player.id, None)
        self.transfer_host(room)
        self.publish_state(room)

    @staticmethod
    def complete_stroke(round_: Round):
        if round_.open_stroke is not None:
            round_.completed_strokes.append(round_.open_stroke)
            round_.open_stroke = None

    def validate_round(self, room: Room, action, phase: Phase, player: Player, artist: bool, received_at: float | None = None):
        # Reject actions from an old round or from the wrong player
        if not room.game or not room.current_round or action.game_id != room.game.id or action.round_id != room.current_round.id:
            raise GameError("stale_round", "This action belongs to an earlier round.")
        if room.phase != phase or room.deadline is None or (self.clock() if received_at is None else received_at) >= room.deadline:
            raise GameError("wrong_phase", "This action is no longer available.")
        if player.id not in room.game.rotation or (player.id == room.current_round.artist_id) != artist:
            raise GameError("forbidden", "Your role cannot perform this action.")

    def rate_limit(self, player: Player, category: str, limit: int):
        now = self.clock()
        recent = [t for t in player.rate.get(category, []) if now - t < 1]
        if len(recent) >= limit:
            raise GameError("rate_limited", "Please slow down.")
        recent.append(now)
        player.rate[category] = recent

    def draw(self, room: Room, player: Player, action: Draw | Undo):
        self.validate_round(room, action, Phase.DRAWING, player, artist=True)
        round_ = room.current_round
        # Resend the accepted event if the client already sent this action
        if action.action_id in round_.actions:
            player.connection.send(self.envelope(room, "drawing_event", event=round_.actions[action.action_id], ink=round_.ink))
            return
        self.rate_limit(player, "draw", 120)
        if isinstance(action, Undo):
            # Undo the whole stroke, but don't refund the ink
            self.complete_stroke(round_)
            if not round_.completed_strokes:
                raise GameError("nothing_to_undo", "There is no stroke to undo.")
            event = {"kind": "undo", "stroke_id": round_.completed_strokes.pop(), "cost": 0}
        else:
            if action.stroke_id in round_.used_strokes and round_.open_stroke != action.stroke_id:
                raise GameError("invalid_stroke", "That stroke has already ended.")
            multiplier = self.settings.erase_multiplier if action.type == "erase" else self.settings.draw_multiplier
            cost = ink_cost(action, multiplier)
            if cost > round_.ink:
                raise GameError("insufficient_ink", "Not enough ink for that action.")
            if round_.open_stroke != action.stroke_id:
                self.complete_stroke(round_)
                round_.open_stroke = action.stroke_id
                round_.used_strokes.add(action.stroke_id)
            round_.ink = max(0, round_.ink - cost)
            event = {"kind": action.type, "stroke_id": action.stroke_id,
                     "start": action.start.model_dump(), "end": action.end.model_dump(),
                     "width": action.width, "color": action.color.lower(), "cost": cost}
        # Give the event a sequence number for synchronization and replay
        event.update(action_id=action.action_id, seq=len(round_.events) + 1,
                     elapsed_ms=round((self.clock() - round_.started_at) * 1000), ink=round_.ink)
        round_.events.append(event)
        round_.actions[action.action_id] = event
        self.broadcast(room, self.envelope(room, "drawing_event", event=event, ink=round_.ink))

    def guess(self, room: Room, player: Player, action: Guess, received_at: float):
        self.validate_round(room, action, Phase.DRAWING, player, artist=False, received_at=received_at)
        round_ = room.current_round
        if player.id in round_.guessed:
            raise GameError("already_guessed", "You have already guessed correctly.")
        self.rate_limit(player, "chat", 5)
        text = action.text.strip()
        if not text:
            return
        word = normalize(round_.word)
        if normalize(text) == word:
            # Award points without sending the actual answer to the chat
            seconds = remaining_seconds(room.deadline, received_at)
            round_.guessed[player.id] = seconds
            player.score += guesser_score(seconds)
            self.add_chat(room, f"{player.name} guessed correctly!")
            if self.all_guessed(room):
                self.end_round(room)
            else:
                self.publish_state(room)
            return
        self.add_chat(room, text, player)
        # Send close guess hints to the player who made the guess
        threshold = 0 if len(word) < 4 else self.settings.close_thresholds[0 if len(word) <= 6 else 1]
        if threshold and levenshtein(normalize(text), word) <= threshold:
            player.connection.send(self.envelope(room, "guess_close", text="You're close!"))
        self.publish_state(room)

    def chat(self, room: Room, player: Player, action: Chat):
        if room.phase in (Phase.WORD_SELECTION, Phase.DRAWING):
            raise GameError("wrong_phase", "Use the guess input during the drawing phase.")
        self.rate_limit(player, "chat", 5)
        if action.text.strip():
            self.add_chat(room, action.text.strip(), player)
            self.publish_state(room)

    def replay(self, room: Room, player: Player, action: Replay):
        if room.phase != Phase.GAME_OVER or not room.game or action.game_id != room.game.id:
            raise GameError("replay_unavailable", "Replays are available after the game.")
        player.connection.send(self.envelope(room, "replay_data", rounds=[
            {"id": r.id, "number": r.number, "artist": room.game.player_names[r.artist_id],
             "word": r.word, "events": list(r.events), "ink": r.ink,
             "duration_ms": round(max(0, (r.ended_at - (r.started_at or r.ended_at))) * 1000)}
            for r in room.game.rounds
        ], final_scores=room.game.final_scores))

    async def handle(self, room: Room, player: Player, connection: Connection, action):
        # Capture the time before waiting for the lock so guesses are scored fairly
        received_at = self.clock()
        async with room.lock:
            self.ensure_live(room)
            if player.connection is not connection or not player.connected:
                raise GameError("invalid_session", "Connection is no longer active.")
            try:
                # Check the deadline in case the timer hasn't run yet
                if room.deadline is not None and received_at >= room.deadline:
                    self.advance_deadline(room)
                if isinstance(action, StartGame):
                    self.start_game(room, player)
                elif isinstance(action, SelectWord):
                    self.validate_round(room, action, Phase.WORD_SELECTION, player, artist=True)
                    if action.word not in room.current_round.options:
                        raise GameError("invalid_word", "Choose one of the offered words.")
                    self.start_drawing(room, action.word)
                elif isinstance(action, (Draw, Undo)):
                    self.draw(room, player, action)
                elif isinstance(action, EndStroke):
                    self.validate_round(room, action, Phase.DRAWING, player, artist=True)
                    if action.stroke_id == room.current_round.open_stroke:
                        self.complete_stroke(room.current_round)
                elif isinstance(action, Guess):
                    self.guess(room, player, action, received_at)
                elif isinstance(action, Chat):
                    self.chat(room, player, action)
                elif isinstance(action, Sync):
                    self.rate_limit(player, "sync", 2)
                    connection.send(self.snapshot(room, player, sync=True))
                elif isinstance(action, Replay):
                    self.rate_limit(player, "replay", 2)
                    self.replay(room, player, action)
                elif isinstance(action, Leave):
                    self.disconnect_locked(room, player, leave=True)
                else:
                    raise GameError("invalid_action", "Unsupported action.")
            except GameError as error:
                if isinstance(action, (Draw, Undo)):
                    connection.send(self.envelope(room, "drawing_rejected", action_id=action.action_id,
                                                  code=error.code, message=error.message,
                                                  ink=room.current_round.ink if room.current_round else 0))
                else:
                    connection.send(self.envelope(room, "error", code=error.code, message=error.message))

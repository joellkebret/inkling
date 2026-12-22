import asyncio
from contextlib import asynccontextmanager, suppress

from anyio import CancelScope
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from .config import Settings
from .models import Connection
from .schemas import Authenticate, JoinRequest, action_adapter
from .server_schemas import server_message
from .service import GameError, RoomService


async def receive_action(websocket: WebSocket, limit: int):
    # Validate each incoming message before passing it to the game logic
    packet = await websocket.receive()
    if packet["type"] == "websocket.disconnect":
        raise WebSocketDisconnect(packet.get("code", 1000))
    data = packet.get("text")
    if not isinstance(data, str):
        raise GameError("invalid_message", "Send a JSON text message.")
    if len(data.encode("utf-8")) > limit:
        raise GameError("message_too_large", "Message exceeds the size limit.")
    try:
        return action_adapter.validate_json(data)
    except (ValidationError, ValueError):
        raise GameError("invalid_message", "Invalid action or message fields.") from None


async def send_messages(websocket: WebSocket, connection: Connection):
    # Each client has its own sender task so a slow socket can't hold up the room
    while not connection.closed.is_set():
        get = asyncio.create_task(connection.queue.get())
        closed = asyncio.create_task(connection.closed.wait())
        try:
            done, _ = await asyncio.wait((get, closed), return_when=asyncio.FIRST_COMPLETED)
            if get in done:
                message = get.result()
                if message:
                    await asyncio.wait_for(websocket.send_json(message), timeout=5)
        finally:
            for task in (get, closed):
                if not task.done():
                    task.cancel()
            await asyncio.gather(get, closed, return_exceptions=True)
    if connection.close_code == 4004:
        # Make sure the client gets the room expired message before closing
        while not connection.queue.empty():
            message = connection.queue.get_nowait()
            if message and message["type"] == "room_expired":
                await asyncio.wait_for(websocket.send_json(message), timeout=2)
                break
    with suppress(RuntimeError, WebSocketDisconnect):
        await websocket.close(connection.close_code)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    service = RoomService(settings)

    @asynccontextmanager
    async def lifespan(_app):
        yield
        await service.shutdown()

    app = FastAPI(title="Inkling", lifespan=lifespan)
    app.state.rooms = service
    app.add_middleware(CORSMiddleware, allow_origins=list(settings.origins),
                       allow_methods=["GET", "POST"], allow_headers=["Content-Type"])

    @app.exception_handler(GameError)
    async def game_error(_request: Request, error: GameError):
        return JSONResponse(status_code=error.status, content={"code": error.code, "message": error.message})

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, _error: RequestValidationError):
        return JSONResponse(status_code=422, content={"code": "invalid_request", "message": "Check your display name and request fields."})

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    @app.post("/rooms", status_code=201)
    async def create_room(body: JoinRequest):
        return await service.create(body.name)

    @app.post("/rooms/{room_code}/join")
    async def join_room(room_code: str, body: JoinRequest):
        return await service.join(room_code.upper(), body.name)

    @app.websocket("/ws/{room_code}")
    async def websocket_room(websocket: WebSocket, room_code: str):
        # Check the origin separately since CORS doesn't protect WebSockets
        origin = websocket.headers.get("origin")
        if origin not in settings.origins:
            await websocket.close(1008)
            return
        await websocket.accept()
        connection = Connection(asyncio.Queue(maxsize=settings.queue_size))
        player = None
        room = None
        sender = None
        receiver = None
        try:
            room = service.get_room(room_code)
            # Give the client 10 seconds to authenticate with its session token
            auth = await asyncio.wait_for(receive_action(websocket, settings.max_message_bytes), timeout=10)
            if not isinstance(auth, Authenticate):
                raise GameError("authentication_required", "Authenticate first.", 401)
            player = await service.authenticate(room, auth.token, connection)
            sender = asyncio.create_task(send_messages(websocket, connection))

            async def read_messages():
                while not connection.closed.is_set():
                    try:
                        service.rate_limit(player, "messages", 200)
                        action = await receive_action(websocket, settings.max_message_bytes)
                        await service.handle(room, player, connection, action)
                    except GameError as error:
                        connection.send(service.envelope(room, "error", code=error.code, message=error.message))
                        if error.code in ("room_expired", "invalid_session", "message_too_large", "rate_limited"):
                            connection.close(4004 if error.code == "room_expired" else 1008)
                            return

            receiver = asyncio.create_task(read_messages())
            # Stop the connection if either the reader or sender finishes
            done, _ = await asyncio.wait((sender, receiver), return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        except GameError as error:
            with suppress(RuntimeError, WebSocketDisconnect):
                await websocket.send_json(server_message({"type": "error", "code": error.code, "message": error.message, "room_code": room_code}))
                await websocket.close(4004 if error.code in ("room_unavailable", "room_expired") else
                                      4009 if error.code == "duplicate_connection" else 4001)
        except (WebSocketDisconnect, RuntimeError, TimeoutError):
            pass
        finally:
            # Clean up the socket and player even if the request was cancelled
            with CancelScope(shield=True):
                if player is not None and room is not None:
                    await service.disconnect(room, player, connection)
                for task in (sender, receiver):
                    if task and not task.done():
                        task.cancel()
                await asyncio.gather(*(t for t in (sender, receiver) if t), return_exceptions=True)
                with suppress(RuntimeError, WebSocketDisconnect):
                    await websocket.close()

    return app


app = create_app()

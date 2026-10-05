"""Outbound-only local browser connection. No cloud request is sent to localhost."""
import asyncio
import base64
import hashlib
import json
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import HTTPException, Request

from tester.backend.models import ActionResult, Observation
from tester.backend.local_target import local_origin


@dataclass
class Connection:
    visitor: str
    payload: object
    token_hash: str
    id: str = field(default_factory=lambda: secrets.token_hex(16))
    created: float = field(default_factory=time.monotonic)
    client: str | None = None
    run_id: str | None = None
    closed: bool = False
    error: str | None = None
    command: dict | None = None
    reply: asyncio.Future | None = None
    last_reply: str | None = None
    changed: asyncio.Event = field(default_factory=asyncio.Event)

    async def call(self, method, **arguments):
        if self.closed:
            raise RuntimeError("The local connection has closed. Create a new connection code.")
        self.reply = asyncio.get_running_loop().create_future()
        self.command = {"id": secrets.token_hex(16), "method": method, "arguments": arguments}
        self.changed.set()
        try:
            result = await asyncio.wait_for(self.reply, timeout=90)
            if result.get("error"):
                raise RuntimeError("Local browser: " + str(result["error"])[:1000])
            return result["result"]
        finally:
            self.command = None
            self.reply = None
            self.changed.clear()

    def close(self, error=None):
        self.closed = True
        if error:
            self.error = error
        self.changed.set()
        if self.reply and not self.reply.done():
            self.reply.set_exception(RuntimeError("Local connection was cancelled."))


CONNECTIONS = {}


def prune():
    now = time.monotonic()
    for key, connection in list(CONNECTIONS.items()):
        # Finite lifetime also bounds disconnected/abandoned sessions in memory.
        if now - connection.created > (2100 if connection.client else 600):
            connection.close()
            del CONNECTIONS[key]


class RemoteBrowser:
    def __init__(self, connection, artifact_dir):
        self.connection = connection
        self.artifact_dir = Path(artifact_dir)
        self.artifact_dir.mkdir(parents=True, exist_ok=True)
        self.step = 0
        self.image_bytes = 0

    async def start(self):
        await self.connection.call("start")

    async def observation(self, method, **arguments):
        data = await self.connection.call(method, **arguments)
        raw = data["observation"]
        if len(json.dumps(raw)) > 100000:
            raise ValueError("Local page observation is too large.")
        observation = Observation.model_validate(raw)
        self.step += 1
        if self.step > 100:
            raise ValueError("Local observation limit reached.")
        image = base64.b64decode(data["screenshot"], validate=True)
        self.image_bytes += len(image)
        if not image.startswith(b"\x89PNG\r\n\x1a\n") or len(image) > 2_000_000 or self.image_bytes > 32_000_000:
            raise ValueError("Local screenshot exceeds the upload limit or is not a PNG.")
        path = self.artifact_dir / f"step_{self.step:03d}.png"
        path.write_bytes(image)
        # Never use a filesystem path supplied by the remote client.
        return observation.model_copy(update={"step": self.step, "screenshot_path": str(path)})

    async def navigate(self, url):
        return await self.observation("navigate", url=url)

    async def observe(self):
        return await self.observation("observe")

    async def execute(self, action):
        result = await self.connection.call("execute", action=action.model_dump())
        return ActionResult.model_validate(result).model_copy(update={"action": action})

    async def close(self):
        self.connection.close()


def browser_for_run(run_id, artifact_dir):
    connection = next((item for item in CONNECTIONS.values() if item.run_id == run_id), None)
    if connection is None:
        raise RuntimeError("Local connection was lost. Generate a new connection code.")
    return RemoteBrowser(connection, artifact_dir)


def install_routes(app):
    # Imported after API initialization; RUNS remains patchable in tests.
    from tester.backend import api, settings

    def public_only():
        if not settings.PUBLIC_TRIAL:
            raise HTTPException(404, "Local connections are disabled on this deployment.")

    def owned(request, pair_id):
        public_only()
        prune()
        connection = CONNECTIONS.get(pair_id)
        if connection is None or connection.visitor != getattr(request.state, "visitor_id", None):
            raise HTTPException(404, "Connection expired or belongs to another browser.")
        return connection

    def authenticate(request, claimed=True):
        public_only()
        prune()
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        if len(token) != 64:
            raise HTTPException(401, "Invalid connection code.")
        digest = hashlib.sha256(token.encode()).hexdigest()
        connection = next((item for item in CONNECTIONS.values() if secrets.compare_digest(item.token_hash, digest)), None)
        if connection is None:
            raise HTTPException(401, "Connection code expired. Generate a new code on the website.")
        if claimed and (not connection.client or not secrets.compare_digest(connection.client, request.headers.get("x-local-client", ""))):
            raise HTTPException(403, "Connection belongs to another local program.")
        return connection

    @app.post("/api/local/pair", status_code=201)
    async def create_pair(request: Request, payload: api.TestRunRequest):
        public_only()
        try:
            local_origin(payload.url)
            api.resolve_scope(payload.risk_areas, payload.max_scenarios)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        prune()
        visitor = request.state.visitor_id
        for connection in list(CONNECTIONS.values()):
            if connection.visitor == visitor and not connection.client:
                connection.close()
                del CONNECTIONS[connection.id]
        if len(CONNECTIONS) >= 256:
            raise HTTPException(429, "Too many pending connections. Try again later.")
        if any(run.get("visitor_id") == visitor for _, run in api.RUNS.pending()):
            raise HTTPException(429, "Wait for your current test to finish.")
        token = secrets.token_hex(32)
        connection = Connection(visitor, payload, hashlib.sha256(token.encode()).hexdigest())
        CONNECTIONS[connection.id] = connection
        return {"pair_id": connection.id, "connection_code": token, "expires_in": 600}

    @app.get("/api/local/pair/{pair_id}")
    async def pair_status(pair_id: str, request: Request):
        connection = owned(request, pair_id)
        return {"run_id": connection.run_id, "closed": connection.closed, "error": connection.error}

    @app.post("/api/local/pair/{pair_id}/cancel")
    async def cancel_pair(pair_id: str, request: Request):
        connection = owned(request, pair_id)
        connection.close()
        if connection.run_id and api.RUNS[connection.run_id]["status"] == "queued":
            api.RUNS.update_run(connection.run_id, status="failed", message="Local connection cancelled.", error="The local connection was cancelled before testing started.")
        return {"closed": True}

    @app.get("/api/local/agent/info")
    async def agent_info(request: Request):
        connection = authenticate(request, claimed=False)
        if connection.closed or connection.client:
            raise HTTPException(409, "This connection code has already been used or cancelled.")
        return {"url": connection.payload.url, "risks": api.resolve_scope(connection.payload.risk_areas, connection.payload.max_scenarios)}

    @app.post("/api/local/agent/claim")
    async def claim(request: Request):
        connection = authenticate(request, claimed=False)
        client = request.headers.get("x-local-client", "")
        if not secrets.compare_digest(client, client.strip()) or len(client) != 64:
            raise HTTPException(400, "Invalid local client ID.")
        if connection.closed or (connection.client and connection.client != client):
            raise HTTPException(409, "This connection code has already been used or cancelled.")
        if connection.run_id:
            return {"run_id": connection.run_id}
        # Enqueue is synchronous: quota reservation and claiming cannot interleave.
        try:
            result = api.enqueue_run(connection.payload, connection.visitor, local=True)
        except HTTPException as exc:
            connection.close(str(exc.detail))
            raise
        connection.client = client
        connection.run_id = result["run_id"]
        return result

    @app.post("/api/local/agent/disconnect")
    async def disconnect(request: Request):
        connection = authenticate(request, claimed=False)
        if connection.client:
            authenticate(request)
        connection.close("The local connector stopped or could not launch. Check its terminal, then create a new connection code.")
        if connection.run_id and api.RUNS[connection.run_id]["status"] == "queued":
            api.RUNS.update_run(connection.run_id, status="failed", message="Local connector disconnected.", error=connection.error)
        return {"closed": True}

    @app.get("/api/local/agent/command")
    async def command(request: Request):
        connection = authenticate(request)
        if not connection.command and not connection.closed:
            try:
                await asyncio.wait_for(connection.changed.wait(), 15)
            except TimeoutError:
                pass
        if connection.closed:
            return {"closed": True}
        return {"command": connection.command}

    @app.post("/api/local/agent/reply")
    async def reply(request: Request):
        connection = authenticate(request)
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > 3_000_000:
                raise HTTPException(413, "Local upload exceeds 3 MB.")
        try:
            data = json.loads(body)
            if not isinstance(data, dict) or not isinstance(data.get("id"), str):
                raise ValueError()
        except (ValueError, TypeError):
            raise HTTPException(400, "Invalid local reply.") from None
        if data["id"] == connection.last_reply:
            return {"accepted": True}
        if not connection.command or data["id"] != connection.command["id"] or connection.reply.done():
            raise HTTPException(409, "The browser command has expired.")
        connection.last_reply = data["id"]
        connection.reply.set_result(data)
        return {"accepted": True}

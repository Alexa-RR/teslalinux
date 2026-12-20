"""grok's MCP endpoint, on the official MCP Python SDK: Streamable HTTP at /mcp, stateless, JSON
answers. The SDK serves every protocol revision it knows, the current one (no handshake) and the
earlier ones with initialize, so Grok's connector works whichever it speaks.

Optional by design. Importing this module costs nothing. The SDK (pydantic, starlette, uvicorn:
about 40 MB of memory and 3-4 s of a Pi 4's CPU to import) is loaded by start(), which grok.py calls
only once remote control is turned on, and from a thread of its own, so the settings API never
waits for it. A device that never uses Grok never loads it. The dist ships it in
/opt/teslalinux/lib/python (tools/mcpsdk, build-dist.sh step mcpsdk); without it the endpoint
reports itself unavailable and the rest of grok works as before.

Every request goes through the guard first: grok.py's check (remote control on and set up, the
Origin allowed, a valid Cloudflare Access token, the path) runs before the SDK sees the request,
and who the token names reaches the tools.
"""
import importlib.util
import json
import os
import socket
import sys
import threading

SDK_DIR = os.environ.get("TESLALINUX_PYTHON_LIB", "/opt/teslalinux/lib/python")
MAX_BODY = 1 << 20
SCOPE_WHO = "teslalinux.who"


class Tool:
    """One tool: its name, title, description, input schema (JSON Schema, given as it is), hints,
    and run(arguments, context) -> (text, structured or None, is_error)."""

    def __init__(self, name, title, description, input_schema, run, annotations=None):
        self.name = name
        self.title = title
        self.description = description
        self.input_schema = input_schema
        self.run = run
        self.annotations = annotations or {}


def _sdk_path():
    if os.path.isdir(os.path.join(SDK_DIR, "mcp", "server")) and SDK_DIR not in sys.path:
        # first: the SDK's own dependencies (pydantic, typing_extensions, ...) win over any older
        # copies the system may have
        sys.path.insert(0, SDK_DIR)


def available():
    """Whether the SDK can be loaded (without loading it)."""
    _sdk_path()
    try:
        spec = importlib.util.find_spec("mcp.server.lowlevel")
    except (ImportError, ValueError):
        return False
    return spec is not None


def build(name, version, instructions, tools, check, on_request):
    """The ASGI app: the guard in front of the SDK's Streamable HTTP app.

    check(headers, path) -> (status, message, who): 200 lets the request through.
    on_request(ok, status, who, method): told the outcome of every request (the settings page's
    "last request")."""
    _sdk_path()
    import anyio
    import mcp_types as t
    from mcp.server.lowlevel import Server
    from mcp.server.transport_security import TransportSecuritySettings
    from mcp.shared.exceptions import MCPError

    by_name = {x.name: x for x in tools}

    def listing(x):
        return t.Tool(name=x.name, title=x.title, description=x.description, input_schema=x.input_schema,
                      annotations=t.ToolAnnotations.model_validate(dict(x.annotations, title=x.title)) if x.annotations else None)

    listed = [listing(x) for x in tools]

    async def list_tools(ctx, params):
        return t.ListToolsResult(tools=listed)

    async def call_tool(ctx, params):
        tool = by_name.get(params.name)
        if tool is None:
            raise MCPError(t.INVALID_PARAMS, "Unknown tool: %r" % (params.name,))
        args = params.arguments if params.arguments is not None else {}
        if not isinstance(args, dict):
            raise MCPError(t.INVALID_PARAMS, "arguments must be an object")
        req = getattr(ctx, "request", None)
        who = req.scope.get(SCOPE_WHO) if req is not None and hasattr(req, "scope") else None
        # the tools block (they wait on Waze's screens for seconds): a worker thread each
        text, structured, err = await anyio.to_thread.run_sync(tool.run, args, {"who": who})
        return t.CallToolResult(content=[t.TextContent(type="text", text=text)], structured_content=structured,
                                is_error=bool(err))

    server = Server(name, version=version, instructions=instructions, on_list_tools=list_tools,
                    on_call_tool=call_tool,
                    get_tool_input_schema=lambda n: by_name[n].input_schema if n in by_name else None)
    # the SDK's DNS-rebinding guard assumes a local client: requests come through the tunnel with
    # the public hostname, and the guard below checks their Origin and token instead
    app = server.streamable_http_app(stateless_http=True, json_response=True, max_request_body_size=MAX_BODY,
                                     transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))
    return Guard(app, check, on_request)


class Guard:
    """ASGI middleware: grok's own checks before the SDK, and the outcome of each request."""

    def __init__(self, app, check, on_request):
        self.app = app
        self.check = check
        self.on_request = on_request

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        import anyio
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers") or []}
        body, too_big = b"", False
        while True:
            m = await receive()
            if m["type"] == "http.disconnect":
                return
            body += m.get("body", b"")
            if len(body) > MAX_BODY:
                too_big = True
                break
            if not m.get("more_body"):
                break
        # the token check may fetch Access's signing keys: not on the event loop
        status, why, who = await anyio.to_thread.run_sync(self.check, headers, scope.get("path") or "")
        if status == 200 and too_big:
            status, why = 413, "request body too large"
        if status != 200:
            self.on_request(False, status, who, why)
            return await _refuse(send, status, why)
        method = None
        try:
            msg = json.loads(body.decode()) if body else None
            method = msg.get("method") if isinstance(msg, dict) else ("batch" if isinstance(msg, list) else None)
        except ValueError:
            pass
        scope = dict(scope)
        scope[SCOPE_WHO] = who
        sent = {"status": 0}

        async def replay():
            nonlocal body
            b, body = body, b""
            return {"type": "http.request", "body": b, "more_body": False}

        async def watch(m):
            if m["type"] == "http.response.start":
                sent["status"] = m["status"]
            await send(m)

        await self.app(scope, replay, watch)
        self.on_request(0 < sent["status"] < 400, int(sent["status"]), who, method)


async def _refuse(send, status, message):
    body = json.dumps({"jsonrpc": "2.0", "id": None, "error": {
        "code": -32001 if status in (401, 403) else -32000, "message": message}}).encode()
    await send({"type": "http.response.start", "status": status, "headers": [
        (b"content-type", b"application/json"), (b"cache-control", b"no-store"),
        (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})


def serve(app, host, port):
    """Serves app on host:port from a daemon thread; the bound port (0 picks one)."""
    import uvicorn
    sock = socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((host, port))
    sock.listen(64)
    config = uvicorn.Config(app, log_level="warning", access_log=False, lifespan="on", timeout_keep_alive=30)
    srv = uvicorn.Server(config)
    # uvicorn installs signal handlers only on the main thread: grok's main thread keeps its own
    threading.Thread(target=srv.run, kwargs={"sockets": [sock]}, daemon=True, name="mcp-http").start()
    for _ in range(300):
        if srv.started:
            break
        threading.Event().wait(0.1)
    else:
        raise OSError("the MCP endpoint did not start")
    return sock.getsockname()[1]


def start(name, version, instructions, tools, check, on_request, host, port):
    """Loads the SDK, builds the endpoint and serves it; the bound port. Raises ImportError when the
    SDK is not there, OSError when the port is taken."""
    app = build(name, version, instructions, tools, check, on_request)
    return serve(app, host, port)

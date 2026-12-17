"""Agent Access: a local MCP server that exposes H3 Studio as tools.

An MCP client (an AI agent) starts this module as a subprocess and speaks
JSON-RPC 2.0 over stdin/stdout, one message per line. The server itself
holds no model and no GPU: every tool is a thin, validated call to the
running Studio HTTP API, so an agent can only do what the Studio already
allows a browser to do.

It is dependency-free on purpose. The Studio venv belongs to ComfyUI, and
adding an MCP framework there would mean one more package to keep in step
with a CUDA stack; the protocol surface used here is small and stable.

Run it with the Studio's own interpreter:

    cd studio && python -m lib.mcp_server

The Studio address comes from ``H3_STUDIO_URL`` (default
``http://127.0.0.1:8787``). Only local addresses are used; nothing is
published and no state is written outside the Studio.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "h3-studio"
SERVER_VERSION = "1.0.0"
DEFAULT_STUDIO_URL = "http://127.0.0.1:8787"
REQUEST_TIMEOUT = 120.0

# JSON-RPC error codes
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603


class StudioError(RuntimeError):
    """The Studio refused or could not serve a request."""


class StudioClient:
    """Minimal JSON client for the Studio HTTP API."""

    def __init__(self, base_url: str | None = None, timeout: float = REQUEST_TIMEOUT, token: str | None = None):
        self.base_url = (base_url or os.environ.get("H3_STUDIO_URL") or DEFAULT_STUDIO_URL).rstrip("/")
        self.timeout = timeout
        self.token = (token if token is not None else os.environ.get("H3_STUDIO_TOKEN") or "").strip()

    def request(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        url = f"{self.base_url}{path}"
        data = None
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:600]
            raise StudioError(f"Studio returned HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            raise StudioError(f"Could not reach H3 Studio at {self.base_url}: {exc}") from exc
        if not raw:
            return {}
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {"text": raw[:2000]}


# --------------------------------------------------------------------------- #
# tools
# --------------------------------------------------------------------------- #

def _text_result(payload: Any) -> dict[str, Any]:
    text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False, indent=2)
    return {"content": [{"type": "text", "text": text}], "isError": False}


def _tool(name: str, description: str, schema: dict[str, Any]) -> dict[str, Any]:
    return {"name": name, "description": description, "inputSchema": schema}


def _object(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
        "additionalProperties": False,
    }


TOOLS: list[dict[str, Any]] = [
    _tool(
        "h3_studio_status",
        "Check whether H3 Studio and its ComfyUI backend are running, and read GPU and queue state.",
        _object({}),
    ),
    _tool(
        "h3_generate",
        "Queue one H3 video render. Returns the job id; the render runs in the Studio queue.",
        _object(
            {
                "prompt": {"type": "string", "description": "What the clip shows, in plain language."},
                "duration": {"type": "integer", "enum": [2, 3, 4, 5, 6, 8, 10, 15], "default": 5},
                "aspect": {"type": "string", "enum": ["16:9", "9:16", "1:1", "21:9", "4:3", "3:4"], "default": "16:9"},
                "quality": {"type": "string", "enum": ["352", "480", "608", "736", "768", "1088"], "default": "736"},
                "steps": {"type": "integer", "minimum": 1, "maximum": 60, "default": 20},
                "seed": {"type": "integer", "default": -1, "description": "-1 picks a random seed."},
                "mode": {"type": "string", "enum": ["t2v", "ref", "face", "v2v"], "default": "t2v"},
            },
            ["prompt"],
        ),
    ),
    _tool(
        "h3_autotune",
        "Recommend starting settings for this machine before rendering. Call it when the user has not chosen settings.",
        _object(
            {
                "goal": {"type": "string", "enum": ["draft", "balanced", "quality"], "default": "balanced"},
                "mode": {"type": "string", "enum": ["t2v", "i2v", "ref", "face", "v2v", "continue"], "default": "t2v"},
                "duration": {"type": "integer", "minimum": 2, "maximum": 15},
                "quality": {"type": "integer", "minimum": 352, "maximum": 1088},
            }
        ),
    ),
    _tool(
        "h3_list_jobs",
        "List queued, running and recently finished render jobs.",
        _object({}),
    ),
    _tool(
        "h3_get_job",
        "Read one render job: status, progress and the finished clip's URL.",
        _object({"job_id": {"type": "string"}}, ["job_id"]),
    ),
    _tool(
        "h3_cancel_job",
        "Cancel one queued job, or stop the job that is currently rendering.",
        _object({"job_id": {"type": "string"}}, ["job_id"]),
    ),
    _tool(
        "h3_continue_job",
        "Continue an existing clip with a new prompt, keeping its motion and audio context.",
        _object(
            {
                "job_id": {"type": "string"},
                "prompt": {"type": "string"},
                "duration": {"type": "integer", "enum": [2, 3, 4, 5, 6, 8, 10, 15], "default": 5},
            },
            ["job_id", "prompt"],
        ),
    ),
    _tool(
        "h3_list_gallery",
        "List finished clips kept in the permanent gallery.",
        _object({}),
    ),
    _tool(
        "h3_editor_projects",
        "List timeline projects in the editor.",
        _object({}),
    ),
    _tool(
        "h3_editor_export",
        "Export one timeline project to a single MP4 and return its download URL.",
        _object({"project_id": {"type": "string"}}, ["project_id"]),
    ),
]

_TOOL_NAMES = {tool["name"] for tool in TOOLS}


def _require_string(args: dict[str, Any], key: str) -> str:
    value = args.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"'{key}' must be a non-empty string")
    return value.strip()


def _optional_int(args: dict[str, Any], key: str, minimum: int, maximum: int) -> int | None:
    if key not in args or args[key] is None:
        return None
    value = args[key]
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"'{key}' must be an integer")
    if not minimum <= value <= maximum:
        raise ValueError(f"'{key}' must be between {minimum} and {maximum}")
    return value


def _optional_choice(args: dict[str, Any], key: str, choices: tuple[str, ...], default: str) -> str:
    value = args.get(key, default)
    if value is None:
        return default
    if not isinstance(value, str) or value not in choices:
        raise ValueError(f"'{key}' must be one of: {', '.join(choices)}")
    return value


def _validate_against_schema(name: str, args: dict[str, Any]) -> None:
    schema = next(tool["inputSchema"] for tool in TOOLS if tool["name"] == name)
    for key in schema.get("required", []):
        if key not in args:
            raise ValueError(f"'{key}' is required")
    properties = schema.get("properties", {})
    for key, value in args.items():
        if key not in properties:
            raise ValueError(f"'{key}' is not a valid argument for {name}")
        spec = properties[key]
        kind = spec.get("type")
        if value is None:
            continue
        if kind == "string" and not isinstance(value, str):
            raise ValueError(f"'{key}' must be a string")
        if kind == "integer" and (isinstance(value, bool) or not isinstance(value, int)):
            raise ValueError(f"'{key}' must be an integer")
        if kind == "integer" and "minimum" in spec and value < spec["minimum"]:
            raise ValueError(f"'{key}' must be at least {spec['minimum']}")
        if kind == "integer" and "maximum" in spec and value > spec["maximum"]:
            raise ValueError(f"'{key}' must be at most {spec['maximum']}")
        if "enum" in spec and value not in spec["enum"]:
            raise ValueError(f"'{key}' must be one of: {', '.join(str(item) for item in spec['enum'])}")


def _call_tool(client: StudioClient, name: str, args: dict[str, Any]) -> Any:
    if name == "h3_studio_status":
        health = client.request("GET", "/api/health")
        system = client.request("GET", "/api/system")
        return {"health": health, "system": system}

    if name == "h3_generate":
        body: dict[str, Any] = {
            "prompt": _require_string(args, "prompt"),
            "duration": _optional_int(args, "duration", 2, 15) or 5,
            "aspect": _optional_choice(args, "aspect", ("16:9", "9:16", "1:1", "21:9", "4:3", "3:4"), "16:9"),
            "quality": _optional_choice(args, "quality", ("352", "480", "608", "736", "768", "1088"), "736"),
            "steps": _optional_int(args, "steps", 1, 60) or 20,
            "seed": args.get("seed", -1) if isinstance(args.get("seed", -1), int) else -1,
            "mode": _optional_choice(args, "mode", ("t2v", "ref", "face", "v2v"), "t2v"),
        }
        return client.request("POST", "/api/generate", body)

    if name == "h3_autotune":
        body = {
            "goal": _optional_choice(args, "goal", ("draft", "balanced", "quality"), "balanced"),
            "mode": _optional_choice(args, "mode", ("t2v", "i2v", "ref", "face", "v2v", "continue"), "t2v"),
        }
        duration = _optional_int(args, "duration", 2, 15)
        quality = _optional_int(args, "quality", 352, 1088)
        if duration is not None:
            body["duration"] = duration
        if quality is not None:
            body["quality"] = quality
        return client.request("POST", "/api/autotune/recommend", body)

    if name == "h3_list_jobs":
        return client.request("GET", "/api/jobs")

    if name == "h3_get_job":
        return client.request("GET", f"/api/jobs/{_require_string(args, 'job_id')}")

    if name == "h3_cancel_job":
        return client.request("POST", f"/api/jobs/{_require_string(args, 'job_id')}/cancel")

    if name == "h3_continue_job":
        job_id = _require_string(args, "job_id")
        body = {
            "prompt": _require_string(args, "prompt"),
            "duration": _optional_int(args, "duration", 2, 15) or 5,
        }
        return client.request("POST", f"/api/jobs/{job_id}/continue", body)

    if name == "h3_list_gallery":
        return client.request("GET", "/api/gallery")

    if name == "h3_editor_projects":
        return client.request("GET", "/api/editor/projects")

    if name == "h3_editor_export":
        project_id = _require_string(args, "project_id")
        return client.request("POST", f"/api/editor/projects/{project_id}/export")

    raise ValueError(f"Unknown tool: {name}")


# --------------------------------------------------------------------------- #
# protocol
# --------------------------------------------------------------------------- #

class MCPServer:
    """One JSON-RPC conversation over a pair of streams."""

    def __init__(self, client: StudioClient | None = None, tools: list[dict[str, Any]] | None = None):
        self.client = client or StudioClient()
        self.tools = TOOLS if tools is None else tools
        self.initialized = False

    def handle(self, message: Any) -> dict[str, Any] | None:
        """Process one incoming message and return the response, if any."""
        if not isinstance(message, dict):
            return _error(None, INVALID_REQUEST, "A message must be a JSON object")
        if message.get("jsonrpc") != "2.0":
            return _error(message.get("id"), INVALID_REQUEST, "Only JSON-RPC 2.0 is supported")
        method = message.get("method")
        if not isinstance(method, str):
            return _error(message.get("id"), INVALID_REQUEST, "A message needs a method")
        message_id = message.get("id")
        params = message.get("params") or {}
        if not isinstance(params, dict):
            return _error(message_id, INVALID_PARAMS, "Params must be an object")

        # Notifications carry no id and expect no reply.
        if message_id is None:
            if method == "notifications/initialized":
                self.initialized = True
            return None

        if method == "initialize":
            return _result(message_id, {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                "instructions": (
                    "H3 Studio renders MiniMax H3 video with native audio. "
                    "Call h3_studio_status first, h3_autotune when settings are unknown, "
                    "then h3_generate and poll h3_get_job."
                ),
            })
        if method == "ping":
            return _result(message_id, {})
        if method == "tools/list":
            return _result(message_id, {"tools": self.tools})
        if method == "tools/call":
            return self._call(message_id, params)
        return _error(message_id, METHOD_NOT_FOUND, f"Unknown method: {method}")

    def _call(self, message_id: Any, params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        args = params.get("arguments") or {}
        if not isinstance(name, str) or not name:
            return _error(message_id, INVALID_PARAMS, "A tool call needs a name")
        if not isinstance(args, dict):
            return _error(message_id, INVALID_PARAMS, "Tool arguments must be an object")
        if name not in _TOOL_NAMES:
            return _error(message_id, INVALID_PARAMS, f"Unknown tool: {name}")
        try:
            _validate_against_schema(name, args)
            payload = _call_tool(self.client, name, args)
        except ValueError as exc:
            return _error(message_id, INVALID_PARAMS, str(exc))
        except StudioError as exc:
            # A tool that fails at runtime is reported in the result, so the
            # agent can read the reason and try something else.
            return _result(message_id, {"content": [{"type": "text", "text": str(exc)}], "isError": True})
        except Exception as exc:  # pragma: no cover - defensive
            return _error(message_id, INTERNAL_ERROR, f"Tool failed: {exc}")
        return _result(message_id, _text_result(payload))

    def serve(self, instream, outstream) -> None:
        """Read newline-delimited messages until the client closes stdin."""
        for line in instream:
            line = line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                response = _error(None, PARSE_ERROR, "Invalid JSON")
            else:
                response = self.handle(message)
            if response is not None:
                outstream.write(json.dumps(response, ensure_ascii=False) + "\n")
                outstream.flush()


def _result(message_id: Any, result: Any) -> dict[str, Any]:    return {"jsonrpc": "2.0", "id": message_id, "result": result}


def _error(message_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": message_id, "error": {"code": code, "message": message}}


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    url = argv[0] if argv else None
    try:
        MCPServer(StudioClient(url)).serve(sys.stdin, sys.stdout)
    except BrokenPipeError:
        # The agent closed the pipe; that is a normal shutdown, not a crash.
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

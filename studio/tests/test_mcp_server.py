"""Agent Access MCP server: protocol, tool contracts and the HTTP client."""
from __future__ import annotations

import io
import json
import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib import mcp_server as mcp


class FakeClient:
    """Records every call instead of touching the network."""

    def __init__(self, payload=None, error: Exception | None = None):
        self.payload = payload if payload is not None else {"ok": True}
        self.error = error
        self.calls: list[tuple[str, str, dict | None]] = []

    def request(self, method, path, body=None):
        self.calls.append((method, path, body))
        if self.error:
            raise self.error
        return self.payload


def call(server: mcp.MCPServer, name: str, arguments: dict | None = None) -> dict:
    return server.handle({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments or {}},
    })


def tool_text(response: dict) -> str:
    return response["result"]["content"][0]["text"]


class Protocol(unittest.TestCase):
    def setUp(self):
        self.client = FakeClient({"status": "ok"})
        self.server = mcp.MCPServer(self.client)

    def test_initialize_reports_tools_capability(self):
        response = self.server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        result = response["result"]
        self.assertEqual(result["protocolVersion"], mcp.PROTOCOL_VERSION)
        self.assertIn("tools", result["capabilities"])
        self.assertEqual(result["serverInfo"]["name"], "h3-studio")

    def test_tools_list_is_well_formed(self):
        tools = self.server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]
        self.assertGreaterEqual(len(tools), 8)
        for tool in tools:
            self.assertIn("name", tool)
            self.assertIn("description", tool)
            self.assertEqual(tool["inputSchema"]["type"], "object")
            self.assertIn("properties", tool["inputSchema"])
        self.assertEqual(len({tool["name"] for tool in tools}), len(tools))

    def test_ping(self):
        self.assertEqual(self.server.handle({"jsonrpc": "2.0", "id": 3, "method": "ping"})["result"], {})

    def test_notification_gets_no_reply(self):
        self.assertIsNone(self.server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        self.assertTrue(self.server.initialized)

    def test_unknown_method(self):
        response = self.server.handle({"jsonrpc": "2.0", "id": 4, "method": "resources/list"})
        self.assertEqual(response["error"]["code"], mcp.METHOD_NOT_FOUND)

    def test_malformed_messages(self):
        self.assertEqual(self.server.handle("nope")["error"]["code"], mcp.INVALID_REQUEST)
        self.assertEqual(self.server.handle({"id": 1, "method": "ping"})["error"]["code"], mcp.INVALID_REQUEST)
        self.assertEqual(
            self.server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": []})["error"]["code"],
            mcp.INVALID_PARAMS,
        )

    def test_serve_reads_lines_and_skips_notifications(self):
        lines = [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
            "",
            "not json",
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"}),
        ]
        out = io.StringIO()
        mcp.MCPServer(FakeClient()).serve(io.StringIO("\n".join(lines) + "\n"), out)
        responses = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual([item["id"] for item in responses], [1, None, 2])
        self.assertEqual(responses[1]["error"]["code"], mcp.PARSE_ERROR)


class Tools(unittest.TestCase):
    def test_status_reads_health_and_system(self):
        client = FakeClient({"studio": True})
        response = call(mcp.MCPServer(client), "h3_studio_status")
        self.assertFalse(response["result"]["isError"])
        self.assertEqual([entry[1] for entry in client.calls], ["/api/health", "/api/system"])

    def test_generate_builds_the_expected_body(self):
        client = FakeClient({"id": "job-1"})
        response = call(mcp.MCPServer(client), "h3_generate", {
            "prompt": "a cat on a sofa", "duration": 6, "aspect": "9:16", "quality": "480", "steps": 8, "seed": 42,
        })
        self.assertFalse(response["result"]["isError"])
        method, path, body = client.calls[0]
        self.assertEqual((method, path), ("POST", "/api/generate"))
        self.assertEqual(body, {
            "prompt": "a cat on a sofa", "duration": 6, "aspect": "9:16",
            "quality": "480", "steps": 8, "seed": 42, "mode": "t2v",
        })

    def test_generate_defaults_are_conservative(self):
        client = FakeClient({})
        call(mcp.MCPServer(client), "h3_generate", {"prompt": "x"})
        body = client.calls[0][2]
        self.assertEqual(body["duration"], 5)
        self.assertEqual(body["quality"], "736")
        self.assertEqual(body["seed"], -1)

    def test_generate_requires_a_prompt(self):
        response = call(mcp.MCPServer(FakeClient()), "h3_generate", {})
        self.assertEqual(response["error"]["code"], mcp.INVALID_PARAMS)

    def test_arguments_are_checked_against_the_schema(self):
        server = mcp.MCPServer(FakeClient())
        cases = [
            ("h3_generate", {"prompt": "x", "duration": 7}),
            ("h3_generate", {"prompt": "x", "steps": 500}),
            ("h3_generate", {"prompt": "x", "aspect": "5:4"}),
            ("h3_generate", {"prompt": "x", "unknown": 1}),
            ("h3_generate", {"prompt": 12}),
            ("h3_get_job", {}),
            ("h3_cancel_job", {"job_id": "  "}),
            ("h3_editor_export", {"project_id": ""}),
        ]
        for name, args in cases:
            response = call(server, name, args)
            self.assertEqual(response["error"]["code"], mcp.INVALID_PARAMS, (name, args))

    def test_unknown_tool_is_rejected(self):
        response = call(mcp.MCPServer(FakeClient()), "h3_delete_everything")
        self.assertEqual(response["error"]["code"], mcp.INVALID_PARAMS)

    def test_job_tools_use_the_right_routes(self):
        client = FakeClient({"status": "running"})
        server = mcp.MCPServer(client)
        call(server, "h3_list_jobs")
        call(server, "h3_get_job", {"job_id": "abc"})
        call(server, "h3_cancel_job", {"job_id": "abc"})
        call(server, "h3_continue_job", {"job_id": "abc", "prompt": "keep walking", "duration": 4})
        self.assertEqual([entry[:2] for entry in client.calls], [
            ("GET", "/api/jobs"),
            ("GET", "/api/jobs/abc"),
            ("POST", "/api/jobs/abc/cancel"),
            ("POST", "/api/jobs/abc/continue"),
        ])
        self.assertEqual(client.calls[-1][2], {"prompt": "keep walking", "duration": 4})

    def test_autotune_forwards_only_given_values(self):
        client = FakeClient({"tier": "mainstream"})
        call(mcp.MCPServer(client), "h3_autotune", {"goal": "draft", "duration": 10})
        self.assertEqual(client.calls[0][2], {"goal": "draft", "mode": "t2v", "duration": 10})

    def test_gallery_and_editor_tools(self):
        client = FakeClient({"items": []})
        server = mcp.MCPServer(client)
        call(server, "h3_list_gallery")
        call(server, "h3_editor_projects")
        call(server, "h3_editor_export", {"project_id": "deadbeef"})
        self.assertEqual([entry[:2] for entry in client.calls], [
            ("GET", "/api/gallery"),
            ("GET", "/api/editor/projects"),
            ("POST", "/api/editor/projects/deadbeef/export"),
        ])

    def test_result_is_json_text(self):
        client = FakeClient({"tier": "mainstream", "settings": {"steps": 14}})
        payload = json.loads(tool_text(call(mcp.MCPServer(client), "h3_autotune", {})))
        self.assertEqual(payload["settings"]["steps"], 14)

    def test_studio_failure_becomes_a_tool_error_not_a_crash(self):
        client = FakeClient(error=mcp.StudioError("Studio returned HTTP 503: ComfyUI is not running"))
        response = call(mcp.MCPServer(client), "h3_list_jobs")
        self.assertTrue(response["result"]["isError"])
        self.assertIn("ComfyUI is not running", tool_text(response))


class _Handler(BaseHTTPRequestHandler):
    def _reply(self, payload, status=200):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        _Handler.last_headers = dict(self.headers)
        if self.path == "/api/health":
            self._reply({"studio": True, "comfy": True})
        else:
            self._reply({"detail": "nope"}, status=404)

    def do_POST(self):
        _Handler.last_headers = dict(self.headers)
        length = int(self.headers.get("Content-Length") or 0)
        self.last_body = json.loads(self.rfile.read(length) or b"{}")
        self._reply({"id": "job-9", "echo": self.last_body})

    def log_message(self, *args):
        pass


class StudioClientHTTP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = HTTPServer(("127.0.0.1", 0), _Handler)
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f"http://127.0.0.1:{cls.httpd.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def test_get_and_post_round_trip(self):
        client = mcp.StudioClient(self.url, timeout=10)
        self.assertEqual(client.request("GET", "/api/health"), {"studio": True, "comfy": True})
        self.assertEqual(client.request("POST", "/api/generate", {"prompt": "x"})["echo"], {"prompt": "x"})

    def test_http_error_becomes_studio_error(self):
        client = mcp.StudioClient(self.url, timeout=10)
        with self.assertRaises(mcp.StudioError) as ctx:
            client.request("GET", "/api/missing")
        self.assertIn("404", str(ctx.exception))

    def test_unreachable_studio_becomes_studio_error(self):
        client = mcp.StudioClient("http://127.0.0.1:9", timeout=2)
        with self.assertRaises(mcp.StudioError) as ctx:
            client.request("GET", "/api/health")
        self.assertIn("Could not reach", str(ctx.exception))

    def test_server_over_a_real_client(self):
        server = mcp.MCPServer(mcp.StudioClient(self.url, timeout=10))
        response = call(server, "h3_generate", {"prompt": "a cat"})
        self.assertFalse(response["result"]["isError"])
        self.assertEqual(json.loads(tool_text(response))["id"], "job-9")

    def test_no_authorization_header_without_a_token(self):
        with patch.dict(os.environ, {}, clear=True):
            mcp.StudioClient(self.url, timeout=10).request("GET", "/api/health")
        self.assertNotIn("Authorization", _Handler.last_headers)

    def test_configured_token_is_sent_as_a_bearer_header(self):
        mcp.StudioClient(self.url, timeout=10, token="abc123").request("GET", "/api/health")
        self.assertEqual(_Handler.last_headers.get("Authorization"), "Bearer abc123")

    def test_token_can_come_from_the_environment(self):
        with patch.dict(os.environ, {"H3_STUDIO_TOKEN": "  from-env  "}):
            mcp.StudioClient(self.url, timeout=10).request("POST", "/api/generate", {"prompt": "x"})
        self.assertEqual(_Handler.last_headers.get("Authorization"), "Bearer from-env")


if __name__ == "__main__":
    unittest.main()

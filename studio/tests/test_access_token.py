"""Optional Agent Access token: policy functions and the Studio middleware."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient

import server
from lib import access_token

REMOTE = ("203.0.113.5", 51000)
LOCAL = ("127.0.0.1", 51000)
TOKEN = "s3cret-token"


class Policy(unittest.TestCase):
    def test_unconfigured_token_allows_everything(self):
        self.assertTrue(access_token.allows("/api/jobs", "203.0.113.5", "", ""))

    def test_loopback_is_local(self):
        for host in ("127.0.0.1", "::1", "127.0.1.1", "localhost", "LOCALHOST"):
            self.assertTrue(access_token.is_local(host), host)
        for host in ("203.0.113.5", "192.168.1.10", "", "testclient", "not-an-ip"):
            self.assertFalse(access_token.is_local(host), host)

    def test_forwarded_header_wins_over_the_proxy_address(self):
        self.assertEqual(access_token.client_host("203.0.113.5, 10.0.0.1", "127.0.0.1"), "203.0.113.5")
        self.assertEqual(access_token.client_host("  198.51.100.7 ", "127.0.0.1"), "198.51.100.7")
        self.assertEqual(access_token.client_host(None, "127.0.0.1"), "127.0.0.1")
        self.assertEqual(access_token.client_host("", None), "")

    def test_remote_requests_need_a_matching_bearer_token(self):
        self.assertFalse(access_token.allows("/api/jobs", "203.0.113.5", "", TOKEN))
        self.assertFalse(access_token.allows("/api/jobs", "203.0.113.5", "Bearer wrong", TOKEN))
        self.assertFalse(access_token.allows("/api/jobs", "203.0.113.5", TOKEN, TOKEN))
        self.assertFalse(access_token.allows("/api/jobs", "203.0.113.5", "Basic abc", TOKEN))
        self.assertTrue(access_token.allows("/api/jobs", "203.0.113.5", f"Bearer {TOKEN}", TOKEN))
        self.assertTrue(access_token.allows("/api/jobs", "203.0.113.5", f"bearer  {TOKEN} ", TOKEN))

    def test_bootstrap_paths_never_need_a_token(self):
        for path in ("/", "/editor", "/favicon.ico", "/static/app.css", "/static/i18n/fr.json"):
            self.assertTrue(access_token.allows(path, "203.0.113.5", "", TOKEN), path)
        self.assertFalse(access_token.allows("/api/gallery", "203.0.113.5", "", TOKEN))

    def test_token_comes_from_the_environment(self):
        with patch.dict(os.environ, {access_token.ENV: "  spaced  "}):
            self.assertEqual(access_token.configured_token(), "spaced")
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(access_token.configured_token(), "")


class Middleware(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(server.app, client=REMOTE)

    def test_without_a_token_a_remote_client_is_served(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(self.client.get("/api/agent-access/info").status_code, 200)

    def test_remote_api_call_without_a_token_is_rejected(self):
        with patch.dict(os.environ, {access_token.ENV: TOKEN}):
            response = self.client.get("/api/agent-access/info")
        self.assertEqual(response.status_code, 401)
        self.assertIn("token", response.json()["detail"].lower())

    def test_remote_api_call_with_the_wrong_token_is_rejected(self):
        with patch.dict(os.environ, {access_token.ENV: TOKEN}):
            response = self.client.get("/api/agent-access/info", headers={"Authorization": "Bearer nope"})
        self.assertEqual(response.status_code, 401)

    def test_remote_api_call_with_the_token_is_served(self):
        with patch.dict(os.environ, {access_token.ENV: TOKEN}):
            response = self.client.get("/api/agent-access/info", headers={"Authorization": f"Bearer {TOKEN}"})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["token_required"])

    def test_a_local_client_needs_no_token(self):
        local = TestClient(server.app, client=LOCAL)
        with patch.dict(os.environ, {access_token.ENV: TOKEN}):
            self.assertEqual(local.get("/api/agent-access/info").status_code, 200)

    def test_a_proxy_on_loopback_does_not_make_a_remote_visitor_local(self):
        local = TestClient(server.app, client=LOCAL)
        with patch.dict(os.environ, {access_token.ENV: TOKEN}):
            blocked = local.get("/api/agent-access/info", headers={"X-Forwarded-For": "203.0.113.5"})
            allowed = local.get(
                "/api/agent-access/info",
                headers={"X-Forwarded-For": "203.0.113.5", "Authorization": f"Bearer {TOKEN}"},
            )
        self.assertEqual(blocked.status_code, 401)
        self.assertEqual(allowed.status_code, 200)

    def test_the_page_and_its_assets_load_without_a_token(self):
        with patch.dict(os.environ, {access_token.ENV: TOKEN}):
            self.assertEqual(self.client.get("/").status_code, 200)
            self.assertEqual(self.client.get("/editor").status_code, 200)
            self.assertEqual(self.client.get("/static/app.css").status_code, 200)

    def test_info_reports_whether_a_token_is_required(self):
        with patch.dict(os.environ, {}, clear=True):
            payload = self.client.get("/api/agent-access/info").json()
        self.assertFalse(payload["token_required"])
        self.assertEqual(payload["token_env"], access_token.ENV)


if __name__ == "__main__":
    unittest.main()

"""Local web login hardening, browser token bootstrap, and cloud callback cleanup."""
from __future__ import annotations

import contextlib
import http.client
import io
import json
import os
import secrets
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app import cloud_credentials
from app import main as app_main
from app.cloud import CloudService
from app.config import APP_VERSION
from app.main import run_electron
from app.net import lan_urls
from app.race_upload import UploadError
from app.webapp import (
    _hostname_allowed,
    _origin_matches_host,
    _parse_host_header,
    _tokens_equal,
    make_handler,
)

USER = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
CLUB = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"


class HostHelperTests(unittest.TestCase):
    def test_allowed_local_hosts_and_ports(self):
        cases = {
            "127.0.0.1": ("127.0.0.1", None),
            "127.0.0.1:4321": ("127.0.0.1", 4321),
            "localhost": ("localhost", None),
            "LOCALHOST:80": ("localhost", 80),
            "yurlaps-pc": ("yurlaps-pc", None),
            "yurlaps-pc:8080": ("yurlaps-pc", 8080),
            "yurlaps-pc.local": ("yurlaps-pc.local", None),
            "tv.lan:9000": ("tv.lan", 9000),
            "engine.home.arpa": ("engine.home.arpa", None),
            "[::1]": ("::1", None),
            "[::1]:8080": ("::1", 8080),
            "[0:0:0:0:0:0:0:1]:81": ("::1", 81),
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(_parse_host_header(raw), expected)

    def test_public_and_malformed_hosts_are_rejected(self):
        rejected = [
            "", "evil.example", "evil.example:8080", "localhost.evil.com",
            "yurlaps-pc.local.evil.test", "user@localhost", "localhost/path",
            "localhost\\path", "local host", " localhost", "localhost ",
            "localhost:0", "localhost:65536", "localhost:abc", "localhost:",
            "localhost.", "a..local", ".local", "localhost?x=1",
            "localhost#frag", "::1", "::1:8080", "[::1", "[::1]junk",
            "[127.0.0.1]:8080", "[localhost]:8080", "http://localhost",
            "münchen.local",
        ]
        for raw in rejected:
            with self.subTest(raw=raw):
                self.assertIsNone(_parse_host_header(raw))

    def test_hostname_suffix_rules_do_not_allow_lookalikes(self):
        for good in ("localhost", "engine", "local", "a.local", "b.lan",
                     "c.home.arpa"):
            self.assertTrue(_hostname_allowed(good), good)
        for bad in ("", ".local", "evil.local.test", "home.arpa",
                    "a" * 64 + ".local", "localhost.", "bad_host.local"):
            self.assertFalse(_hostname_allowed(bad), bad)

    def test_origin_must_match_http_scheme_hostname_and_effective_port(self):
        host = ("127.0.0.1", 8080)
        self.assertTrue(_origin_matches_host("http://127.0.0.1:8080", host))
        self.assertTrue(_origin_matches_host("http://127.0.0.1:8080/", host))
        self.assertTrue(_origin_matches_host("http://localhost", ("localhost", None)))
        self.assertTrue(_origin_matches_host("http://localhost:80", ("localhost", None)))
        self.assertTrue(_origin_matches_host("http://localhost", ("localhost", 80)))
        self.assertTrue(_origin_matches_host("http://[::1]:8080", ("::1", 8080)))
        for origin in (
            "", "null", "https://127.0.0.1:8080",
            "http://127.0.0.1:8081", "http://127.0.0.1",
            "http://localhost:8080", "http://user@127.0.0.1:8080",
            "http://127.0.0.1:8080/path", "http://127.0.0.1:8080?x=1",
            "http://127.0.0.1:8080#frag", "http://127.0.0.1:99999",
            "ftp://127.0.0.1:8080",
        ):
            with self.subTest(origin=origin):
                self.assertFalse(_origin_matches_host(origin, host))
        self.assertFalse(_origin_matches_host("http://127.0.0.1:8080", None))

    def test_token_comparison_rejects_empty_and_differs(self):
        self.assertTrue(_tokens_equal("rahasia", "rahasia"))
        self.assertTrue(_tokens_equal("a b/c", "a b/c"))
        self.assertFalse(_tokens_equal("rahasia", "rahasla"))
        self.assertFalse(_tokens_equal("rahasia", "rahasia2"))
        self.assertFalse(_tokens_equal("", ""))
        self.assertFalse(_tokens_equal(None, "rahasia"))


class LanAndElectronTests(unittest.TestCase):
    def test_lan_urls_put_token_in_fragment_only(self):
        with patch("app.net.lan_ips", return_value=["192.168.18.7"]):
            urls = lan_urls(8765, "a b/#?&")
        self.assertEqual(urls, ["http://192.168.18.7:8765/#t=a%20b%2F%23%3F%26"])
        parts = urllib.parse.urlsplit(urls[0])
        self.assertEqual(parts.query, "")
        self.assertEqual(parts.path, "/")
        self.assertEqual(parts.fragment, "t=a%20b%2F%23%3F%26")
        with patch("app.net.lan_ips", return_value=["10.0.0.2"]):
            self.assertEqual(lan_urls(8765), ["http://10.0.0.2:8765/"])

    def test_run_electron_ready_includes_token_only_when_configured(self):
        class FakeApp:
            def __init__(self, token):
                self.cfg = SimpleNamespace(access_token=token)
                self.stopped = False

            def start_electron(self):
                return "127.0.0.1", 4567

            def stop(self):
                self.stopped = True

        for token in ("rahasia", ""):
            with self.subTest(token=token):
                out = io.StringIO()
                fake = FakeApp(token)
                with patch("app.main.YurLaps", return_value=fake), \
                        patch("app.main.IS_WINDOWS", False), \
                        patch("sys.stdin", io.StringIO("")), \
                        patch("signal.signal"), \
                        contextlib.redirect_stdout(out):
                    self.assertEqual(run_electron(SimpleNamespace()), 0)
                lines = [line for line in out.getvalue().splitlines()
                         if line.strip()]
                payload = json.loads(lines[0])
                self.assertEqual(payload["event"], "ready")
                self.assertEqual(payload["host"], "127.0.0.1")
                self.assertEqual(payload["port"], 4567)
                self.assertEqual(payload["version"], APP_VERSION)
                if token:
                    self.assertEqual(payload["token"], token)
                else:
                    self.assertNotIn("token", payload)
                self.assertTrue(fake.stopped)

    def test_run_electron_watches_prepared_stdin_stream(self):
        class FakeApp:
            def __init__(self):
                self.cfg = SimpleNamespace(access_token="")
                self.stopped = False

            def start_electron(self):
                return "127.0.0.1", 4567

            def stop(self):
                self.stopped = True

        class FakeStream:
            def __init__(self):
                self.closed = False

            def readline(self):
                return ""

            def close(self):
                self.closed = True

        stream = FakeStream()
        fake = FakeApp()
        out = io.StringIO()
        with patch("app.main.YurLaps", return_value=fake), \
                patch("app.main._prepare_stdin_watch",
                      return_value=(stream, True)) as prepare, \
                patch("sys.stdin", io.StringIO("tidak dipakai")), \
                patch("signal.signal"), \
                contextlib.redirect_stdout(out):
            self.assertEqual(run_electron(SimpleNamespace()), 0)
        prepare.assert_called_once_with()
        self.assertTrue(stream.closed)
        self.assertTrue(fake.stopped)

    def test_prepare_stdin_watch_non_windows_returns_sys_stdin(self):
        sentinel = object()
        with patch.object(app_main, "IS_WINDOWS", False), \
                patch("sys.stdin", sentinel):
            stream, owned = app_main._prepare_stdin_watch()
        self.assertIs(stream, sentinel)
        self.assertFalse(owned)

    def test_prepare_stdin_watch_windows_duplicates_fd0_and_redirects_to_nul(self):
        fake_stream = object()
        with patch.object(app_main, "IS_WINDOWS", True), \
                patch.object(app_main.os, "dup", return_value=91) as dup, \
                patch.object(app_main.os, "fdopen",
                             return_value=fake_stream) as fdopen, \
                patch.object(app_main.os, "open", return_value=92) as open_fd, \
                patch.object(app_main.os, "dup2") as dup2, \
                patch.object(app_main.os, "close") as close:
            stream, owned = app_main._prepare_stdin_watch()
        self.assertIs(stream, fake_stream)
        self.assertTrue(owned)
        dup.assert_called_once_with(0)
        fdopen.assert_called_once_with(91, "r", encoding="utf-8",
                                       errors="replace")
        open_fd.assert_called_once_with(os.devnull, os.O_RDONLY)
        dup2.assert_called_once_with(92, 0)
        close.assert_called_once_with(92)

    def test_prepare_stdin_watch_windows_falls_back_when_dup_fails(self):
        sentinel = object()
        with patch.object(app_main, "IS_WINDOWS", True), \
                patch.object(app_main.os, "dup",
                             side_effect=OSError("gagal")), \
                patch("sys.stdin", sentinel):
            stream, owned = app_main._prepare_stdin_watch()
        self.assertIs(stream, sentinel)
        self.assertFalse(owned)

    def test_prepare_stdin_watch_windows_closes_duplicate_on_redirect_failure(self):
        sentinel = object()

        class FakeStream:
            def __init__(self):
                self.closed = False

            def close(self):
                self.closed = True

        fake_stream = FakeStream()
        with patch.object(app_main, "IS_WINDOWS", True), \
                patch.object(app_main.os, "dup", return_value=91), \
                patch.object(app_main.os, "fdopen", return_value=fake_stream), \
                patch.object(app_main.os, "open", return_value=92), \
                patch.object(app_main.os, "dup2",
                             side_effect=OSError("gagal")), \
                patch.object(app_main.os, "close"), \
                patch("sys.stdin", sentinel):
            stream, owned = app_main._prepare_stdin_watch()
        self.assertIs(stream, sentinel)
        self.assertFalse(owned)
        self.assertTrue(fake_stream.closed)


class Reply:
    def __init__(self, status, headers, body):
        self.status = status
        self.headers = headers
        self.body = body

    def json(self):
        return json.loads(self.body.decode("utf-8"))

    def header(self, name):
        values = self.headers_named(name)
        return values[0] if values else ""

    def headers_named(self, name):
        return [value for key, value in self.headers
                if key.lower() == name.lower()]


class LocalAuthHttpTests(unittest.TestCase):
    token = "rahasia"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfg = SimpleNamespace(access_token=self.token, ui_language="id",
                                   track_name="Track", port=0)
        self.engine = SimpleNamespace(session_name="sesi", decoder_online=False,
                                      drivers={})
        self.ctx = SimpleNamespace(cfg=self.cfg, engine=self.engine, start_time=0,
                                   decoder_manager=None, updater=None)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0),
                                         make_handler(self.ctx))
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(
            target=self.httpd.serve_forever, kwargs={"poll_interval": 0.02},
            daemon=True)
        self.thread.start()
        self.addCleanup(self._stop_server)

    def _stop_server(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)

    def request(self, method, path, *, host="default", headers=None, body=None):
        if host == "default":
            host = f"127.0.0.1:{self.port}"
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.putrequest(method, path, skip_host=True,
                            skip_accept_encoding=True)
            hosts = host if isinstance(host, (list, tuple)) else (
                [host] if host is not None else [])
            for value in hosts:
                conn.putheader("Host", value)
            data = None
            if body is not None:
                data = json.dumps(body).encode("utf-8")
                conn.putheader("Content-Type", "application/json")
                conn.putheader("Content-Length", str(len(data)))
            for key, value in (headers or {}).items():
                values = value if isinstance(value, (list, tuple)) else [value]
                for item in values:
                    conn.putheader(key, item)
            conn.endheaders(data)
            response = conn.getresponse()
            return Reply(response.status, response.getheaders(),
                         response.read())
        finally:
            conn.close()

    def test_health_and_i18n_accept_allowed_local_hosts(self):
        hosts = [
            f"127.0.0.1:{self.port}", f"localhost:{self.port}",
            f"yurlaps-pc:{self.port}", f"yurlaps-pc.local:{self.port}",
            f"studio.lan:{self.port}", f"yurlaps.home.arpa:{self.port}",
            f"[::1]:{self.port}",
        ]
        for host in hosts:
            with self.subTest(host=host):
                reply = self.request("GET", "/api/health", host=host)
                self.assertEqual(reply.status, 200)
                payload = reply.json()
                self.assertEqual(payload["app"], "YurLaps")
                self.assertEqual(payload["version"], APP_VERSION)
                self.assertFalse(payload["decoder_online"])

    def test_host_gate_blocks_public_dns_userinfo_paths_ports_and_duplicates(self):
        rejected = [
            None, "", "evil.example", f"evil.example:{self.port}",
            f"localhost.evil.com:{self.port}", f"user@localhost:{self.port}",
            f"localhost:{self.port}/path", f"local host:{self.port}",
            f"localhost:0", "localhost:65536", "localhost:abc",
            f"localhost.:{self.port}", "[::1" + str(self.port) + "]",
            f"::1:{self.port}", f"localhost\\x:{self.port}",
            [f"localhost:{self.port}", "evil.example"],
            [f"localhost:{self.port}", f"localhost:{self.port}"],
        ]
        for host in rejected:
            with self.subTest(host=host):
                for method, path in (("GET", "/api/i18n"),
                                     ("OPTIONS", "/api/state")):
                    reply = self.request(method, path, host=host,
                                         headers={"X-YurLaps-Token": self.token})
                    self.assertEqual(reply.status, 403)
                    payload = reply.json()
                    self.assertIn("Host tidak diizinkan", payload["error"])

    def test_origin_and_fetch_metadata_gate_get_options_and_post(self):
        good = f"http://127.0.0.1:{self.port}"
        bad_origins = [
            "null", "https://127.0.0.1:%d" % self.port,
            f"http://127.0.0.1:{self.port + 1}", "http://localhost:%d" % self.port,
            f"http://user@127.0.0.1:{self.port}",
            f"http://127.0.0.1:{self.port}/path",
            f"http://127.0.0.1:{self.port}?x=1", "http://evil.example",
            [good, "http://evil.example"],
        ]
        for origin in bad_origins:
            with self.subTest(origin=origin):
                reply = self.request("GET", "/api/i18n", host=f"127.0.0.1:{self.port}",
                                     headers={"Origin": origin,
                                              "X-YurLaps-Token": self.token})
                self.assertEqual(reply.status, 403)
                self.assertIn("Origin tidak diizinkan", reply.json()["error"])
                reply = self.request("OPTIONS", "/api/state",
                                     headers={"Origin": origin})
                self.assertEqual(reply.status, 403)
                reply = self.request("POST", "/api/session",
                                     headers={"Origin": origin},
                                     body={"token": self.token})
                self.assertEqual(reply.status, 403)

        reply = self.request("GET", "/api/i18n",
                             headers={"Origin": good,
                                      "X-YurLaps-Token": self.token})
        self.assertEqual(reply.status, 200)
        reply = self.request("OPTIONS", "/api/state",
                             headers={"Origin": good})
        self.assertEqual(reply.status, 204)
        reply = self.request("GET", "/api/i18n",
                             headers={"Origin": good,
                                      "Sec-Fetch-Site": "cross-site",
                                      "X-YurLaps-Token": self.token})
        self.assertEqual(reply.status, 403)
        reply = self.request("POST", "/api/session",
                             headers={"Origin": good,
                                      "Sec-Fetch-Site": "cross-site"},
                             body={"token": self.token})
        self.assertEqual(reply.status, 403)

    def test_cloud_controls_reject_non_loopback_hostnames_even_with_token(self):
        host = f"desktop.local:{self.port}"
        reply = self.request("GET", "/api/cloud/status", host=host,
                             headers={"Origin": f"http://{host}",
                                      "X-YurLaps-Token": self.token})
        self.assertEqual(reply.status, 403)
        self.assertIn("komputer YurLaps", reply.json()["error"])

    def test_session_endpoint_is_public_and_reports_requirement(self):
        reply = self.request("GET", "/api/session")
        self.assertEqual(reply.status, 200)
        self.assertEqual(reply.json(), {"ok": True, "required": True})
        self.assertEqual(self.request("GET", "/api/session").header("Set-Cookie"), "")

    def test_post_session_sets_http_only_same_site_cookie(self):
        reply = self.request("POST", "/api/session", body={"token": self.token})
        self.assertEqual(reply.status, 200)
        self.assertEqual(reply.json(), {"ok": True})
        cookie = reply.header("Set-Cookie")
        self.assertEqual(
            cookie,
            "yurlaps_token=rahasia; HttpOnly; SameSite=Lax; Path=/; Max-Age=604800")
        self.assertNotIn("Secure", cookie)
        reply = self.request("GET", "/api/i18n", headers={"Cookie": cookie.split(";")[0]})
        self.assertEqual(reply.status, 200)

    def test_post_session_cookie_encodes_and_unquotes_special_tokens(self):
        special = "a b/c;d=e"
        self.cfg.access_token = special
        try:
            reply = self.request("POST", "/api/session", body={"token": special})
            self.assertEqual(reply.status, 200)
            cookie = reply.header("Set-Cookie")
            self.assertEqual(
                cookie,
                "yurlaps_token=a%20b%2Fc%3Bd%3De; HttpOnly; SameSite=Lax; "
                "Path=/; Max-Age=604800")
            reply = self.request("GET", "/api/i18n",
                                 headers={"Cookie": "yurlaps_token=a%20b%2Fc%3Bd%3De"})
            self.assertEqual(reply.status, 200)
        finally:
            self.cfg.access_token = self.token

    def test_post_session_rejects_wrong_token_without_cookie(self):
        reply = self.request("POST", "/api/session", body={"token": "salah"})
        self.assertEqual(reply.status, 403)
        self.assertEqual(reply.header("Set-Cookie"), "")
        self.assertEqual(reply.json()["error"], "Token salah")
        reply = self.request("POST", "/api/session", body={})
        self.assertEqual(reply.status, 403)

    def test_token_gate_accepts_legacy_query_header_cookie_and_compare_digest(self):
        cookie = "yurlaps_token=" + self.token
        accepted = [
            f"/api/i18n?t={self.token}",
            "/api/i18n",
        ]
        header_sets = [
            {},
            {"X-YurLaps-Token": self.token},
            {"X-StintLab-Token": self.token},
            {"Authorization": "Bearer " + self.token},
            {"Cookie": cookie},
        ]
        self.assertEqual(self.request("GET", accepted[0]).status, 200)
        for headers in header_sets[1:]:
            with self.subTest(headers=headers):
                self.assertEqual(self.request("GET", "/api/i18n", headers=headers).status, 200)
        for path, headers in (
            ("/api/i18n", {}),
            ("/api/i18n?t=salah", {}),
            ("/api/i18n", {"X-YurLaps-Token": "salah"}),
            ("/api/i18n", {"Cookie": "yurlaps_token=salah"}),
            ("/api/i18n", {"Authorization": "Bearer salah"}),
        ):
            with self.subTest(path=path, headers=headers):
                self.assertEqual(self.request("GET", path, headers=headers).status, 401)
        with patch("app.webapp.secrets.compare_digest",
                   wraps=secrets.compare_digest) as compare:
            reply = self.request("GET", f"/api/i18n?t={self.token}")
            self.assertEqual(reply.status, 200)
            self.assertTrue(compare.called)
        with patch("app.webapp.secrets.compare_digest",
                   wraps=secrets.compare_digest) as compare:
            reply = self.request("POST", "/api/session", body={"token": self.token})
            self.assertEqual(reply.status, 200)
            self.assertTrue(compare.called)

    def test_horn_requires_token_before_serving_custom_audio(self):
        with patch("app.config.default_data_dir",
                   return_value=Path(self.tmp.name)):
            reply = self.request("GET", "/api/sound/horn")
            self.assertEqual(reply.status, 401)
            reply = self.request("GET", "/api/sound/horn",
                                 headers={"X-YurLaps-Token": self.token})
            self.assertEqual(reply.status, 404)
            reply = self.request("POST", "/api/sound/horn", body={})
            self.assertEqual(reply.status, 401)

    def test_no_token_config_disables_session_exchange_and_token_gate(self):
        self.cfg.access_token = ""
        try:
            self.assertEqual(self.request("GET", "/api/session").json(),
                             {"ok": True, "required": False})
            reply = self.request("POST", "/api/session", body={"token": "anything"})
            self.assertEqual(reply.status, 200)
            self.assertEqual(reply.json(), {"ok": True, "required": False})
            self.assertEqual(reply.header("Set-Cookie"), "")
            self.assertEqual(self.request("GET", "/api/i18n").status, 200)
        finally:
            self.cfg.access_token = self.token


class CloudHardeningTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.service = CloudService(Path(self.tmp.name), client_factory=FakeClient)
        self.addCleanup(self.service.stop)
        self.session = {
            "access_token": "access",
            "refresh_token": "refresh",
            "expires_at": time.time() + 3600,
        }

    def test_state_snapshot_is_a_copy(self):
        self.service.state = {"refresh_token": "r", "user_id": USER}
        snapshot = self.service._state_snapshot()
        snapshot["refresh_token"] = "changed"
        self.assertEqual(self.service.state["refresh_token"], "r")

    def test_invalid_refresh_keeps_a_newer_login(self):
        self.service.state = {
            "user_id": USER, "access_token": "old-access",
            "refresh_token": "old-refresh", "expires_at": 0,
        }
        service = self.service

        class RacingClient:
            def __init__(self, url, key, token):
                self.token = token

            def _request(self, path, method="GET", body=None):
                if path.startswith("/auth/v1/token"):
                    service.state.update(
                        access_token="new-access", refresh_token="new-refresh",
                        user_id=USER, expires_at=time.time() + 3600)
                    raise UploadError("invalid refresh token", 400)
                raise AssertionError(path)

        self.service.client_factory = RacingClient
        with self.assertRaises(UploadError) as caught:
            self.service._client()
        self.assertEqual(caught.exception.status, 401)
        self.assertEqual(self.service.state["refresh_token"], "new-refresh")
        self.assertEqual(self.service.state["access_token"], "new-access")

    def test_rotated_refresh_does_not_overwrite_a_newer_login(self):
        self.service.state = {
            "user_id": USER, "access_token": "old-access",
            "refresh_token": "old-refresh", "expires_at": 0,
        }
        service = self.service
        seen = []

        class RotatingClient:
            def __init__(self, url, key, token):
                seen.append(token)

            def _request(self, path, method="GET", body=None):
                if path.startswith("/auth/v1/token"):
                    service.state.update(
                        access_token="new-access", refresh_token="new-refresh",
                        user_id=USER, expires_at=time.time() + 3600)
                    return {
                        "access_token": "rotated-access",
                        "refresh_token": "rotated-refresh",
                        "expires_in": 3600, "user": {"id": USER},
                    }
                raise AssertionError(path)

        self.service.client_factory = RotatingClient
        self.service._client()
        self.assertEqual(seen, ["old-access", "new-access"])
        self.assertEqual(self.service.state["refresh_token"], "new-refresh")
        self.assertEqual(self.service.state["access_token"], "new-access")

    def test_callback_is_single_use_and_closes_cleanly(self):
        first_url = self.service.begin_login()
        first_server = self.service.login_server
        self.assertIsNotNone(first_server)
        first_query = urllib.parse.parse_qs(
            urllib.parse.urlsplit(first_url).query)
        self.assertIn("state", first_query)
        self.assertIn("callback", first_query)

        second_url = self.service.begin_login()
        self.assertIsNot(self.service.login_server, first_server)
        second_server = self.service.login_server
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(second_url).query)
        state = query["state"][0]
        callback = query["callback"][0]

        def send(origin, state_value):
            data = urllib.parse.urlencode(
                {"state": state_value, "session": json.dumps(self.session)}).encode()
            request = urllib.request.Request(
                callback, data=data,
                headers={"Origin": origin,
                         "Content-Type": "application/x-www-form-urlencoded"})
            return urllib.request.urlopen(request, timeout=5)

        with self.assertRaises(urllib.error.HTTPError) as stale:
            send(self.service.website, first_query["state"][0])
        self.assertEqual(stale.exception.code, 400)
        with send(self.service.website, state) as response:
            self.assertEqual(response.status, 200)
        self.assertIsNone(self.service.login_state)
        self.assertIs(self.service.login_server, second_server)
        self.assertEqual(self.service.credentials.load()["user_id"], USER)

        with self.assertRaises(urllib.error.HTTPError) as replay:
            send(self.service.website, state)
        self.assertEqual(replay.exception.code, 400)

        self.service._close_login_server(second_server)
        self.assertIsNone(self.service.login_server)
        with self.assertRaises(urllib.error.URLError):
            send(self.service.website, state)

    def test_scheduled_cleanup_closes_login_receiver(self):
        class FakeServer:
            def __init__(self):
                self.shutdown_called = False
                self.closed = False

            def shutdown(self):
                self.shutdown_called = True

            def server_close(self):
                self.closed = True

        fake = FakeServer()
        self.service.login_server = fake
        self.service._schedule_login_cleanup(fake, 0.02)
        deadline = time.time() + 2
        while self.service.login_server is not None and time.time() < deadline:
            time.sleep(0.01)
        self.assertIsNone(self.service.login_server)
        self.assertTrue(fake.shutdown_called)
        self.assertTrue(fake.closed)

    @unittest.skipIf(os.name == "nt", "guard only applies outside Windows")
    def test_dpapi_guard_rejects_non_windows(self):
        with self.assertRaises(OSError):
            cloud_credentials._dpapi(b"payload")


class FakeClient:
    def __init__(self, url, key, token):
        self.token = token

    def _request(self, path, method="GET", body=None):
        if path == "/auth/v1/user":
            return {"id": USER, "email": "test@example.test"}
        if "/club_members?" in path:
            return [{"club_id": CLUB, "role": "leader", "status": "active"}]
        if "/clubs?" in path:
            return [{"id": CLUB, "name": "A"}]
        if "/profiles?" in path:
            return []
        raise AssertionError(path)


if __name__ == "__main__":
    unittest.main()

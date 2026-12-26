"""Supabase account, club caches and persistent offline sync for the desktop app.

No network operation is called from the decoder or race timing path. Every
club/account has its own SQLite file. Only validated active leaders can sync.
"""
from __future__ import annotations

import html
import ipaddress
import json
import os
import secrets
import threading
import time
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import urllib.request
import urllib.error

from .club import ClubStore
from .cloud_credentials import CredentialStore
from .cloud_entities import sync_entities, conflicts, refresh_classes
from .cloud_events import sync_events
from .cloud_championships import sync_championships
from .member_sync import _read_all, refresh_members, refresh_visiting_drivers
from .race_upload import SupabaseRaceClient, UploadError, upload_pending, upload_pending_practice, upload_pending_deletions

DEFAULT_URL = "https://imlgplouxmffcqktoiyv.supabase.co"
# Publishable client key only; authorization is enforced by the user's JWT + RLS.
DEFAULT_KEY = "sb_publishable_ksvQvAW9WAVz_p7K1OJ2UQ_InKAMWto"
DEFAULT_WEBSITE = "https://www.yurlaps.com"


class CloudService:
    def __init__(self, data_dir, on_switch=None, can_refresh=None, client_factory=SupabaseRaceClient,
                 live_snapshot=None):
        self.root = Path(data_dir)
        self.credentials = CredentialStore(self.root / "cloud-session.json")
        self.state = self.credentials.load()
        self.url = os.environ.get("YURLAPS_SUPABASE_URL", DEFAULT_URL).rstrip("/")
        self.key = os.environ.get("YURLAPS_SUPABASE_KEY", DEFAULT_KEY)
        self.website = os.environ.get("YURLAPS_WEBSITE_URL", DEFAULT_WEBSITE).rstrip("/")
        if not self.website.startswith("https://"):
            raise ValueError("Website login harus HTTPS")
        # Never replay a persisted credential against a newly configured project.
        if self.state.get("project_url") != self.url:
            self.state = {}
        self.client_factory = client_factory
        self.live_snapshot = live_snapshot
        self.live_thread = None
        self.last_live_error = None
        self.on_switch = on_switch or (lambda path: None)
        self.can_refresh = can_refresh or (lambda path: True)
        self.operation = threading.RLock()
        self.state_lock = threading.RLock()
        self.wake = threading.Event()
        self.stopped = threading.Event()
        self.thread = None
        self.last_ok = None
        self.last_attempt = None
        self.connected = False
        self.last_error = None
        self.syncing = False
        self.login_server = None
        self.login_state = None
        self.login_deadline = 0
        self.login_lock = threading.Lock()

    def cache_path(self, user_id, club_id):
        return self.root / "clubs" / str(uuid.UUID(user_id)) / (str(uuid.UUID(club_id)) + ".sqlite3")

    def database_path(self):
        with self.state_lock:
            if self.state.get("user_id") and self.state.get("selected_club"):
                return self.cache_path(self.state["user_id"], self.state["selected_club"])
        return self.root / "yurlaps_club.sqlite3"

    def _save(self):
        self.credentials.save(self.state)

    def _state_snapshot(self):
        with self.state_lock:
            return dict(self.state)

    def _client(self):
        state = self._state_snapshot()
        refresh_token = state.get("refresh_token")
        access_token = state.get("access_token")
        user_id = state.get("user_id")
        expires_at = float(state.get("expires_at") or 0)
        if not refresh_token:
            raise UploadError("Login melalui website untuk mengaktifkan sinkronisasi", 401)
        if not access_token:
            raise UploadError("Sesi berakhir. Login lagi; data offline tetap tersimpan", 401)
        client = self.client_factory(self.url, self.key, access_token)
        if expires_at < time.time() + 90:
            try:
                session = client._request("/auth/v1/token?grant_type=refresh_token", "POST",
                                          {"refresh_token": refresh_token})
            except UploadError as exc:
                detail = str(exc).lower()
                invalid_session = exc.status in (400, 401, 403) and any(marker in detail for marker in (
                    "invalid refresh token", "invalid_refresh_token", "refresh token not found",
                    "refresh_token_not_found", "refresh token has been revoked"))
                if invalid_session:
                    with self.state_lock:
                        # Only clear the credential we actually tried. If a
                        # newer login replaced it meanwhile, leave it alone.
                        if (self.state.get("user_id") == user_id
                                and self.state.get("refresh_token") == refresh_token):
                            self.state.pop("access_token", None)
                            self.state.pop("refresh_token", None)
                            self._save()
                    raise UploadError("Sesi berakhir. Login lagi; data offline tetap tersimpan", 401) from exc
                # A transient HTTP 400/401 from a proxy or service must not
                # destroy the persisted session. Retry on the next sync tick.
                raise
            if not isinstance(session, dict) or session.get("user", {}).get("id") != user_id:
                raise UploadError("Akun sesi tidak cocok", 401)
            rotated_access = session.get("access_token")
            rotated_refresh = session.get("refresh_token")
            if not rotated_access or not rotated_refresh:
                raise UploadError("Respons penyegaran sesi tidak lengkap", 401)
            token_to_use = rotated_access
            with self.state_lock:
                if self.state.get("user_id") != user_id or not self.state.get("refresh_token"):
                    raise UploadError("Sesi berakhir. Login lagi; data offline tetap tersimpan", 401)
                if self.state.get("refresh_token") == refresh_token:
                    self.state.update(access_token=rotated_access, refresh_token=rotated_refresh,
                                      expires_at=time.time() + session.get("expires_in", 3600))
                    self._save()  # persist rotated refresh token before making any other request
                else:
                    token_to_use = self.state.get("access_token") or rotated_access
            client = self.client_factory(self.url, self.key, token_to_use)
        return client

    @staticmethod
    def leader_clubs(client, user_id):
        rows = _read_all(client, "club_members", {"select": "club_id,role,status", "user_id": "eq." + user_id,
                         "role": "eq.leader", "status": "eq.active", "order": "club_id.asc"})
        ids = [str(uuid.UUID(r["club_id"])) for r in rows if r.get("role") == "leader" and r.get("status") == "active"]
        clubs = []
        columns = "id,name,description,address,country_code,province,city,postal_code,role_permissions"
        for start in range(0, len(ids), 50):
            query = {"select": columns, "id": "in.(" + ",".join(ids[start:start+50]) + ")", "order": "id.asc"}
            try:
                clubs.extend(_read_all(client, "clubs", query))
            except UploadError as exc:
                # Older deployments do not have structured location columns yet.
                if exc.status != 400:
                    raise
                query["select"] = "id,name,description,address,role_permissions"
                clubs.extend(_read_all(client, "clubs", query))
        return [dict(c, role="leader") for c in clubs if c["id"] in ids]

    def accept_session(self, session):
        with self.operation:
            client = self.client_factory(self.url, self.key, session["access_token"])
            user = client._request("/auth/v1/user")
            uid = str(uuid.UUID(user["id"]))
            if user.get("is_anonymous"):
                raise ValueError("Gunakan akun website YurLaps")
            profile = {}
            try:
                profiles = client._request("/rest/v1/profiles?" + urllib.parse.urlencode(
                    {"select": "full_name,nickname,avatar_url", "id": "eq."+uid, "limit": 1}))
                profile = profiles[0] if isinstance(profiles, list) and profiles else {}
            except Exception:
                pass  # Account authentication is independent of profile availability.
            clubs = self.leader_clubs(client, uid)
            if not clubs:
                raise ValueError("Akun ini belum menjadi leader aktif pada club mana pun")
            with self.state_lock:
                previous = self.state.get("selected_club") if self.state.get("user_id") == uid else None
            selected = next((c for c in clubs if c["id"] == previous), clubs[0])
            path = self.cache_path(uid, selected["id"])
            fresh = not path.exists()
            store = ClubStore(path)
            try:
                if fresh:
                    with store._conn:
                        store._conn.execute("DELETE FROM track WHERE id='t-local'")
                store.set_club(club_id=selected["id"], name=selected["name"], role="leader",
                               country_code=selected.get("country_code") or "",
                               province=selected.get("province") or "",
                               city=selected.get("city") or "",
                               address=selected.get("address") or "",
                               postal_code=selected.get("postal_code") or "")
                if fresh:
                    self._migrate_unassigned_local_history(store, selected["id"])
            finally:
                store.close()
            self.on_switch(path)  # can reject if a race is still running/unsaved
            with self.state_lock:
                self.state = {"project_url": self.url, "user_id": uid, "email": user.get("email", ""),
                              "name": profile.get("full_name") or profile.get("nickname") or "",
                              "nickname": profile.get("nickname") or "", "avatar_url": profile.get("avatar_url") or "",
                              "access_token": session["access_token"], "refresh_token": session["refresh_token"],
                              "expires_at": float(session.get("expires_at") or time.time() + 300),
                              "selected_club": selected["id"], "clubs": clubs}
                self._save()
            self.last_error = None
            self.connected = False
            self.wake.set()

    def _migrate_unassigned_local_history(self, target: ClubStore, club_id: str) -> None:
        """Attach offline results made before login to the selected club.

        A logged-out computer cannot know the remote club UUID. Once the user
        explicitly signs in and selects a club, unassigned local history is
        copied into that club cache and enters the normal upload queue.
        """
        local_path = self.root / "yurlaps_club.sqlite3"
        if not local_path.exists() or local_path.resolve() == target.path.resolve():
            return
        local = ClubStore(local_path)
        try:
            for track in local.tracks():
                if not target.track(track["id"]):
                    target.save_track({"id": track["id"], "name": track["name"],
                                       "addr": track.get("addr"), "width_m": track.get("width_m"),
                                       "loop_width_m": track.get("loop_width_m"),
                                       "min_lap_ms": track.get("min_lap_ms"),
                                       "note": track.get("note"), "active": bool(track.get("active"))})
            for member in local.members():
                if member.get("source") in ("local", "local_guest") and not any(
                    existing["id"] == member["id"] for existing in target.members()
                ):
                    target.save_member(member, _source=member["source"])
            for row in local._conn.execute(
                "SELECT id FROM race WHERE club_id IS NULL OR club_id = '' OR club_id = 'club-local'"
            ).fetchall():
                race = local.race(row["id"])
                if race:
                    target.simpan_race(dict(race, club_id=club_id, sync="belum"))
            for session in local.practice_sessions(1000):
                if session.get("club_id") in (None, "", "club-local"):
                    target.simpan_practice(session, club_id=club_id)
            for row in local._conn.execute(
                "SELECT * FROM event_meet WHERE club_id IS NULL OR club_id='' OR club_id='club-local'"
            ).fetchall():
                event = json.loads(row["document_json"])
                event["club_id"] = club_id
                target._conn.execute(
                    "INSERT OR IGNORE INTO event_meet(id,club_id,document_json,updated_at) VALUES(?,?,?,?)",
                    (row["id"], club_id, json.dumps(event, ensure_ascii=False), row["updated_at"]))
            target._conn.commit()
        finally:
            local.close()

    def select_club(self, club_id):
        with self.operation:
            state = self._state_snapshot()
            club = next((c for c in state.get("clubs", []) if c["id"] == club_id), None)
            if not club:
                raise ValueError("Club tidak tersedia untuk akun ini")
            path = self.cache_path(state["user_id"], club_id)
            fresh = not path.exists()
            store = ClubStore(path)
            try:
                if fresh:
                    with store._conn:
                        store._conn.execute("DELETE FROM track WHERE id='t-local'")
                store.set_club(club_id=club_id, name=club["name"], role="leader",
                               country_code=club.get("country_code") or "",
                               province=club.get("province") or "",
                               city=club.get("city") or "",
                               address=club.get("address") or "",
                               postal_code=club.get("postal_code") or "")
            finally:
                store.close()
            self.on_switch(path)
            with self.state_lock:
                self.state["selected_club"] = club_id
                self._save()
            self.wake.set()

    def logout(self):
        with self.operation:
            with self.state_lock:
                old = dict(self.state)
            self.on_switch(self.root / "yurlaps_club.sqlite3")
            with self.state_lock:
                self.state = {}
                self._save()
            self.last_ok = self.last_error = None
            self.connected = False
        if old.get("access_token"):
            def revoke():
                try:
                    self.client_factory(self.url, self.key, old["access_token"])._request(
                        "/auth/v1/logout?scope=local", "POST")
                except UploadError:
                    pass
            threading.Thread(target=revoke, daemon=True).start()

    def status(self):
        with self.state_lock:
            state = {k: self.state.get(k) for k in ("user_id", "email", "name", "nickname", "avatar_url", "selected_club", "clubs")}
            state["login_required"] = bool(self.state.get("user_id") and not self.state.get("refresh_token"))
        # Expose durable queue counts so a connected operator can tell
        # whether the problem is authentication, transport, or pending data.
        state.update(pending_races=0, pending_practice=0, pending_tracks=0)
        try:
            if state.get("user_id") and state.get("selected_club"):
                from .club import ClubStore
                store = ClubStore(self.database_path())
                try:
                    summary = store.ringkasan()
                    state["pending_races"] = int(summary.get("belum_terkirim") or 0)
                    state["pending_tracks"] = int(summary.get("track_belum_sinkron") or 0)
                    state["pending_practice"] = len(store.practice_sessions(1000, pending_only=True))
                finally:
                    store.close()
        except Exception:
            # Status must remain available even while a cache is being migrated.
            pass
        state.update(syncing=self.syncing, last_ok=self.last_ok, last_attempt=self.last_attempt, error=self.last_error,
                     online=bool(self.connected and self.last_ok and time.time()-self.last_ok < 45),
                     website=self.website)
        return state  # tokens never leave the Python process

    def upload_event_flyer(self, event_id: str, blob: bytes, content_type: str) -> str:
        """Store one Event flyer in the public avatars bucket under this user."""
        with self.state_lock:
            uid = self.state.get("user_id")
            club_id = self.state.get("selected_club")
            refresh_token = self.state.get("refresh_token")
        if not uid or not club_id or not refresh_token:
            raise UploadError("Login melalui website untuk mengunggah flyer", 401)
        extension = {"image/jpeg": "jpg", "image/png": "png",
                     "image/webp": "webp"}.get(content_type, "jpg")
        uid = str(uuid.UUID(str(uid)))
        club_id = str(uuid.UUID(str(club_id)))
        safe_event = "".join(ch for ch in str(event_id)
                             if ch.isalnum() or ch in "-_")[:80] or "event"
        client = self._client()
        path = (f"{uid}/event-{club_id}-{safe_event}-"
                f"flyer-{int(time.time())}-{uuid.uuid4().hex[:6]}.{extension}")
        client.upload_bytes("avatars/" + path, blob, content_type)
        return client.public_storage_url("avatars/" + path)

    def upload_championship_flyer(self, championship_id: str, blob: bytes,
                                  content_type: str) -> str:
        """Store one Championship flyer in the public avatars bucket."""
        with self.state_lock:
            uid = self.state.get("user_id")
            club_id = self.state.get("selected_club")
            refresh_token = self.state.get("refresh_token")
        if not uid or not club_id or not refresh_token:
            raise UploadError("Login melalui website untuk mengunggah flyer", 401)
        extension = {"image/jpeg": "jpg", "image/png": "png",
                     "image/webp": "webp"}.get(content_type, "jpg")
        uid = str(uuid.UUID(str(uid)))
        club_id = str(uuid.UUID(str(club_id)))
        safe_id = "".join(ch for ch in str(championship_id)
                          if ch.isalnum() or ch in "-_")[:80] or "championship"
        client = self._client()
        path = (f"{uid}/championship-{club_id}-{safe_id}-"
                f"flyer-{int(time.time())}-{uuid.uuid4().hex[:6]}.{extension}")
        client.upload_bytes("avatars/" + path, blob, content_type)
        return client.public_storage_url("avatars/" + path)

    def sync_once(self):
        with self.operation:
            self.last_attempt = time.time()
            state = self._state_snapshot()
            if not state.get("refresh_token"):
                return
            user_id = state.get("user_id")
            selected_club = state.get("selected_club")
            self.syncing = True
            errors = []
            network_ok = False
            try:
                client = self._client()
                clubs = self.leader_clubs(client, user_id)
                # Authentication and club discovery succeeded even if an
                # optional history/metadata endpoint is unavailable.
                network_ok = True
                with self.state_lock:
                    if self.state.get("user_id") == user_id and self.state.get("refresh_token"):
                        self.state["clubs"] = clubs
                        self._save()
                        selected_club = self.state.get("selected_club")
                    else:
                        # Logout/login replaced the session while the network
                        # call was in flight; never resurrect stale clubs.
                        return
                if selected_club not in {c["id"] for c in clubs}:
                    errors.append("Akses leader club aktif dicabut. Data lokal disimpan; unggah dihentikan")
                for club in clubs:
                    path = self.cache_path(user_id, club["id"])
                    if not path.exists():
                        continue
                    store = ClubStore(path)
                    try:
                        # Upload independently: a metadata conflict never blocks race results.
                        for action in (lambda: upload_pending_deletions(store, club["id"], client),
                                       lambda: upload_pending(store, club["id"], user_id, client),
                                       lambda: upload_pending_practice(store, club["id"], user_id, client)):
                            try:
                                action()
                            except Exception as exc:
                                errors.append(str(exc))
                        try:
                            # Pull shared race history as well as pushing local
                            # results. This makes a second logged-in laptop
                            # converge on the same History list.
                            remote_rows = client.fetch_races(club["id"])
                            store.import_remote_races(remote_rows, club["id"])
                            store.remove_missing_remote_races({str(r.get("id")) for r in remote_rows if r.get("id")}, club["id"])
                        except Exception as exc:
                            errors.append(str(exc))
                        if self.can_refresh(path):
                            try:
                                refresh_members(store, club["id"], client)
                                refresh_visiting_drivers(store, club["id"], client)
                                sync_entities(store, club["id"], client)
                                store.set_club(name=club["name"], role="leader", synced_at=time.time(),
                                               country_code=club.get("country_code") or "",
                                               province=club.get("province") or "",
                                               city=club.get("city") or "",
                                               address=club.get("address") or "",
                                               postal_code=club.get("postal_code") or "")
                            except Exception as exc:
                                # Entity/member refresh must not hide successful
                                # race/practice uploads from the operator.
                                errors.append(str(exc))
                            try:
                                # Class authoring lives on the website. Pull it
                                # separately so a missing RPC never blocks track
                                # and member sync.
                                refresh_classes(store, club["id"], client)
                            except Exception as exc:
                                errors.append(str(exc))
                            try:
                                sync_events(store, club["id"], client)
                            except Exception as exc:
                                # Event sync is optional until the website
                                # migration is installed; never block races.
                                errors.append(str(exc))
                            try:
                                # Published Championship snapshots reference
                                # the remote Event ids synced just above.
                                sync_championships(store, club["id"], client)
                            except Exception as exc:
                                errors.append(str(exc))
                    except Exception as exc:
                        errors.append(str(exc))
                    finally:
                        store.close()
                self.last_error = "; ".join(errors) or None
                if network_ok:
                    self.last_ok = time.time()
                    self.connected = True
            except Exception as exc:
                self.last_error = str(exc)
                self.connected = False
            finally:
                self.syncing = False

    def start(self):
        if self.thread:
            return
        self.thread = threading.Thread(target=self._run, name="club-sync", daemon=True)
        self.thread.start()
        if self.live_snapshot is not None:
            self.live_thread = threading.Thread(target=self._run_live, name="club-live", daemon=True)
            self.live_thread.start()

    def _run_live(self):
        while not self.stopped.is_set():
            retry_seconds = 2
            try:
                live_state = self._state_snapshot()
                if live_state.get("refresh_token") and live_state.get("selected_club"):
                    with self.operation:
                        club_id = live_state.get("selected_club")
                        client = self._client()
                        mode, payload = self.live_snapshot()
                        receipt = client._request("/rest/v1/rpc/desktop_publish_club_live", "POST", {
                            "p_club_id": club_id, "p_mode": mode, "p_payload": payload})
                        if not isinstance(receipt, dict) or receipt.get("club_id") != club_id:
                            raise ValueError("Konfirmasi Live tidak valid")
                        self.last_live_error = None
            except Exception as exc:
                self.last_live_error = str(exc)
                retry_seconds = 15
            self.stopped.wait(retry_seconds)

    def _run(self):
        while not self.stopped.is_set():
            self.wake.clear()
            self.sync_once()
            # Practice checkpoints are uploaded promptly while online.
            self.wake.wait(10)

    def _close_login_server(self, server=None):
        with self.login_lock:
            current = self.login_server
            if server is not None and current is not server:
                return
            self.login_server = None
            self.login_state = None
        if current is None:
            return
        try:
            current.shutdown()
        except Exception:
            pass
        try:
            current.server_close()
        except Exception:
            pass

    def _schedule_login_cleanup(self, server, delay):
        def worker():
            self.stopped.wait(delay)
            self._close_login_server(server)
        threading.Thread(target=worker, name="login-cleanup", daemon=True).start()

    def stop(self):
        self.stopped.set()
        self.wake.set()
        self._close_login_server()

    def begin_login(self):
        """One-use, five-minute login receiver bound only to loopback.

        The website POSTs an independent desktop session, never a token in a
        URL. The receiver validates Origin + Host + cryptographic state.
        """
        self._close_login_server()
        self.stopped.clear()
        expected_state = secrets.token_urlsafe(32)
        deadline = time.time() + 300
        with self.login_lock:
            self.login_state = expected_state
            self.login_deadline = deadline
        service = self

        class Callback(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                code, message = 400, "Permintaan login tidak valid. Ulangi dari aplikasi YurLaps."
                consumed = False
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if not (0 < length < 65536) or self.path != "/callback":
                        raise ValueError(message)
                    host = self.headers.get("Host")
                    if host != f"127.0.0.1:{self.server.server_port}":
                        raise ValueError(message)
                    if not ipaddress.ip_address(self.client_address[0]).is_loopback:
                        raise ValueError(message)
                    origin = self.headers.get("Origin")
                    # Chromium taints Origin on an HTTPS -> loopback HTTP form POST.
                    # Allow that browser navigation only; state remains mandatory.
                    opaque_navigation = (origin == "null"
                        and self.headers.get("Sec-Fetch-Mode") == "navigate"
                        and self.headers.get("Sec-Fetch-Dest") == "document"
                        and self.headers.get("Content-Type", "").split(";")[0] == "application/x-www-form-urlencoded")
                    if origin != service.website and not opaque_navigation:
                        raise ValueError(message)
                    data = urllib.parse.parse_qs(self.rfile.read(length).decode("utf-8"))
                    supplied = data.get("state", [""])[0]
                    with service.operation:
                        with service.login_lock:
                            valid = (time.time() <= deadline
                                     and service.login_state == expected_state
                                     and secrets.compare_digest(supplied, expected_state))
                            if valid:
                                service.login_state = None
                        if not valid:
                            raise ValueError("Permintaan kedaluwarsa. Ulangi login dari aplikasi.")
                        session = json.loads(data.get("session", ["{}"])[0])
                        service.accept_session(session)
                        consumed = True
                    code, message = 200, "Login berhasil. Kembali ke aplikasi YurLaps; tab ini dapat ditutup."
                except Exception as exc:
                    with service.login_lock:
                        service.last_error = str(exc)
                    message = str(exc)
                body = ("<!doctype html><meta charset=utf-8><title>YurLaps</title>"
                        "<meta name=referrer content=no-referrer><h1>YurLaps</h1><p>" + html.escape(message) + "</p>").encode()
                try:
                    self.send_response(code)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                if consumed:
                    # The state is already one-use; keep the receiver alive for a
                    # short grace period so replay attempts get an HTTP error,
                    # then release the loopback socket.
                    service._schedule_login_cleanup(self.server, 5.0)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Callback)
        with self.login_lock:
            self.login_server = server
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self._schedule_login_cleanup(server, max(1.0, deadline - time.time()))
        callback = f"http://127.0.0.1:{server.server_port}/callback"
        return self.website + "/desktop-login?" + urllib.parse.urlencode({"callback": callback, "state": expected_state})

    def password_login(self, email: str, password: str) -> None:
        """Authenticate directly with Supabase Auth for the desktop modal.

        The password is used once and is never written to the credential store.
        Club membership/role checks remain in ``accept_session``.
        """
        email = str(email or "").strip()
        password = str(password or "")
        if not email or not password:
            raise ValueError("Email dan password wajib diisi")
        payload = json.dumps({"email": email, "password": password}).encode("utf-8")
        req = urllib.request.Request(self.url + "/auth/v1/token?grant_type=password",
                                     data=payload, method="POST",
                                     headers={"apikey": self.key,
                                              "Authorization": "Bearer " + self.key,
                                              "Content-Type": "application/json",
                                              "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                session = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                detail = json.loads(exc.read().decode("utf-8"))
                message = detail.get("msg") or detail.get("error_description") or detail.get("message")
            except Exception:
                message = None
            raise ValueError(message or "Login gagal") from exc
        except (OSError, ValueError) as exc:
            raise ValueError("Tidak dapat menghubungi server login") from exc
        if not session.get("access_token") or not session.get("refresh_token"):
            raise ValueError("Respons login tidak lengkap")
        self.accept_session(session)

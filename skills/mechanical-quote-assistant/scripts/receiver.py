"""Small, loopback-only WhatsApp webhook receiver.

The receiver persists each accepted inbound message before acknowledging the
webhook.  Delivery is deliberately delegated to ``auto_reply.process`` and is
never retried automatically.
"""
from __future__ import annotations

import argparse
from contextlib import closing
import hmac
import hashlib
import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _setting(config: dict[str, Any], *names: str) -> str:
    for name in names:
        value = os.environ.get(name) or config.get(name)
        if value:
            return str(value)
    return ""


def load_config(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8-sig") as handle:
        value = json.load(handle)
    if not isinstance(value, dict):
        raise ValueError("config must be a JSON object")
    return value


class Store:
    def __init__(self, state_dir: Path, identity: str) -> None:
        state_dir.mkdir(parents=True, exist_ok=True)
        self.path = state_dir / "receiver.sqlite3"
        self._lock = threading.Lock()
        with closing(self._connect()) as db:
            db.execute("CREATE TABLE IF NOT EXISTS binding (id INTEGER PRIMARY KEY, identity TEXT NOT NULL)")
            db.execute("INSERT OR IGNORE INTO binding VALUES(1,?)", (identity,))
            if db.execute("SELECT identity FROM binding WHERE id=1").fetchone()[0] != identity:
                raise ValueError("Choose a separate state directory for this account and mode.")
            db.execute("""CREATE TABLE IF NOT EXISTS messages (
                message_id TEXT PRIMARY KEY, payload TEXT NOT NULL,
                status TEXT NOT NULL, result TEXT, created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL)""")
            # A process that died after claiming work must not be silently sent
            # again after restart.
            db.execute("UPDATE messages SET status='abandoned', updated_at=? WHERE status='processing'", (_now(),))
            db.commit()

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10)
        db.execute("PRAGMA journal_mode=WAL")
        return db

    def put(self, message: dict[str, Any]) -> bool:
        message_id = str(message.get("id") or "")
        if not message_id:
            return False
        payload = json.dumps(message, ensure_ascii=False, separators=(",", ":"))
        with self._lock, closing(self._connect()) as db:
            cur = db.execute(
                "INSERT OR IGNORE INTO messages(message_id,payload,status,created_at,updated_at) VALUES(?,?,?, ?,?)",
                (message_id, payload, "queued", _now(), _now()),
            )
            db.commit()
            return cur.rowcount == 1

    def claim(self) -> tuple[int, str, dict[str, Any]] | None:
        with self._lock, closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT rowid,message_id,payload FROM messages WHERE status='queued' ORDER BY rowid LIMIT 1").fetchone()
            if not row:
                return None
            db.execute("UPDATE messages SET status='processing',updated_at=? WHERE rowid=?", (_now(), row[0]))
            db.commit()
        return row[0], row[1], json.loads(row[2])

    def finish(self, rowid: int, result: str, status: str = "done") -> None:
        with self._lock, closing(self._connect()) as db:
            db.execute("UPDATE messages SET status=?,result=?,updated_at=? WHERE rowid=?", (status, result[:200], _now(), rowid))
            db.commit()


def _message_allowed(message: dict[str, Any], config: dict[str, Any]) -> bool:
    if not message.get("id") or message.get("type") not in {"text", "image"}:
        return False
    if message.get("is_echo") is True or message.get("echo") is True or message.get("group_id"):
        return False
    sender = str(message.get("from") or "")
    if not sender or sender.endswith("@g.us") or str(message.get("chat_id") or "").endswith("@g.us"):
        return False
    own = {str(x) for x in config.get("self_numbers", [])} if isinstance(config.get("self_numbers"), list) else set()
    own.update(x for x in (_setting(config, "WHATSAPP_PHONE_NUMBER_ID", "phone_number_id"),) if x)
    return sender not in own


def _changes(payload: dict[str, Any]):
    for entry in payload.get("entry", []) if isinstance(payload.get("entry"), list) else []:
        for change in entry.get("changes", []) if isinstance(entry, dict) and isinstance(entry.get("changes"), list) else []:
            if isinstance(change, dict) and change.get("field", "messages") == "messages":
                value = change.get("value", {})
                if isinstance(value, dict):
                    yield value


class Receiver:
    def __init__(self, config_path: Path, state_dir: Path, live: bool = False) -> None:
        self.config_path = config_path
        self.config = load_config(config_path)
        self.phone = _setting(self.config, "WHATSAPP_PHONE_NUMBER_ID", "businessPhoneId")
        if not self.phone or not self.phone.isascii() or not self.phone.isdigit():
            raise ValueError("Set the WhatsApp phone number ID for this receiver.")
        if live and (self.config.get("automation") is not True or self.config.get("businessPhoneId") != self.phone
                     or not all(os.environ.get(k) for k in ("WHATSAPP_ACCESS_TOKEN", "WHATSAPP_PHONE_NUMBER_ID",
                                 "WHATSAPP_API_VERSION", "WHATSAPP_VERIFY_TOKEN", "META_APP_SECRET"))):
            raise ValueError("Live mode needs explicit account approval and configured environment.")
        self.state = Store(state_dir, f"{self.phone}:{'live' if live else 'preview'}")
        self.live = live
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.worker = threading.Thread(target=self._work, name="auto-reply", daemon=True)
        self.worker.start()

    def _work(self) -> None:
        while not self.stop.is_set():
            item = self.state.claim()
            if not item:
                self.wake.wait(0.5)
                self.wake.clear()
                continue
            rowid, _message_id, message = item
            try:
                from auto_reply import process
                result = process(message, self.config_path, self.state.path.parent, live=self.live)
                status = str(result or "manual")
            except Exception:
                # Do not expose private input or exception details and do not retry.
                status = "error"
            terminal = "unknown" if status in {"unknown", "send_unknown", "delivery_unknown"} else ("failed" if status == "error" else "done")
            self.state.finish(rowid, status, terminal)

    def accept(self, body: bytes, signature: str | None) -> tuple[int, str]:
        secret = _setting(self.config, "META_APP_SECRET", "app_secret")
        expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest() if secret else ""
        if not signature or not signature.isascii() or not expected or not hmac.compare_digest(signature, expected):
            return 403, "forbidden"
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return 400, "bad request"
        if not isinstance(payload, dict):
            return 400, "bad request"
        if payload.get("object") != "whatsapp_business_account":
            return 400, "bad request"
        values = list(_changes(payload))
        if any(not isinstance(v.get("metadata"), dict) or
               str(v["metadata"].get("phone_number_id", "")) != self.phone for v in values):
            return 403, "forbidden"
        added = 0
        for value in values:
            if isinstance(value.get("messages"), list):
                for message in value["messages"]:
                    if isinstance(message, dict) and _message_allowed(message, self.config) and self.state.put(message):
                        added += 1
        if added:
            self.wake.set()
        return 200, "ok"

    def close(self) -> None:
        self.stop.set()
        self.wake.set()
        self.worker.join(timeout=2)


class Handler(BaseHTTPRequestHandler):
    server: "WebhookServer"
    def log_message(self, *_args: Any) -> None:
        return

    def _send(self, code: int, body: str) -> None:
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        if urlparse(self.path).path != "/webhook":
            self._send(404, "not found")
            return
        query = parse_qs(urlparse(self.path).query)
        token = query.get("hub.verify_token", [""])[0]
        expected = _setting(self.server.receiver.config, "WHATSAPP_VERIFY_TOKEN", "verify_token")
        if (query.get("hub.mode") == ["subscribe"] and token and expected and
                hmac.compare_digest(token.encode(), expected.encode())):
            self._send(200, query.get("hub.challenge", [""])[0])
        else:
            self._send(403, "forbidden")

    def do_POST(self) -> None:
        if urlparse(self.path).path != "/webhook":
            self._send(404, "not found")
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 0 or length > 2_000_000:
                self._send(413, "payload too large")
                return
            body = self.rfile.read(length)
            code, text = self.server.receiver.accept(body, self.headers.get("X-Hub-Signature-256"))
            self._send(code, text)
        except (ValueError, OSError):
            self._send(400, "bad request")


class WebhookServer(ThreadingHTTPServer):
    def __init__(self, receiver: Receiver, port: int) -> None:
        self.receiver = receiver
        super().__init__(("127.0.0.1", port), Handler)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Loopback WhatsApp webhook receiver")
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args(argv)
    receiver = Receiver(args.config, args.state, args.live)
    server = WebhookServer(receiver, args.port)
    try:
        server.serve_forever()
    finally:
        server.server_close()
        receiver.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

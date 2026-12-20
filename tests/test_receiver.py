import hashlib
import hmac
import importlib.util
import json
import tempfile
import time
import sys
from http.client import HTTPConnection
from threading import Thread
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/mechanical-quote-assistant/scripts"))
SPEC = importlib.util.spec_from_file_location("receiver", ROOT / "skills/mechanical-quote-assistant/scripts/receiver.py")
receiver = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(receiver)


class ReceiverTests(unittest.TestCase):
    def setUp(self):
        environment = patch.dict("os.environ", {}, clear=True)
        environment.start()
        self.addCleanup(environment.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.config = self.root / "config.json"
        self.config.write_text(json.dumps({"WHATSAPP_VERIFY_TOKEN": "verify", "META_APP_SECRET": "secret", "WHATSAPP_PHONE_NUMBER_ID": "42"}), encoding="utf-8")
        self.r = receiver.Receiver(self.config, self.root / "state")

    def tearDown(self):
        self.r.close()
        self.tmp.cleanup()

    def sign(self, payload):
        body = json.dumps(payload, separators=(",", ":")).encode()
        sig = "sha256=" + hmac.new(b"secret", body, hashlib.sha256).hexdigest()
        return body, sig

    def payload(self, messages, phone="42"):
        return {"object": "whatsapp_business_account", "entry": [{"changes": [{"value": {"metadata": {"phone_number_id": phone}, "messages": messages}}]}]}

    def test_get_token_and_challenge(self):
        server = receiver.WebhookServer(self.r, 0)
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=3)) as http:
                http.request("GET", "/webhook?hub.mode=subscribe&hub.verify_token=verify&hub.challenge=hello")
                self.assertEqual(http.getresponse().read(), b"hello")
                http.request("GET", "/webhook?hub.mode=subscribe&hub.verify_token=wrong&hub.challenge=hello")
                self.assertEqual(http.getresponse().status, 403)
                body, sig = self.sign(self.payload([{"id":"inbox", "type":"text","from":"15550100001",
                    "timestamp":str(int(time.time())), "text":{"body":"Please find a replacement pump"}}]))
                shop = {"rules": [], "WHATSAPP_PHONE_NUMBER_ID":"42"}
                self.config.write_text(json.dumps(shop), encoding="utf-8")
                http.request("POST", "/webhook", body=body, headers={"X-Hub-Signature-256":sig})
                self.assertEqual(http.getresponse().status, 200)
                deadline = time.time() + 3
                while time.time() < deadline and not list(self.r.state.path.parent.glob("preview-*.json")):
                    time.sleep(.02)
                preview = next(self.r.state.path.parent.glob("preview-*.json"))
                self.assertEqual(json.loads(preview.read_text(encoding="utf-8"))["action"], "ask")
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=2)

    def test_same_state_cannot_change_mode_or_account(self):
        for binding in ("42:live", "43:preview"):
            with self.assertRaises(ValueError):
                receiver.Store(self.r.state.path.parent, binding)

    def test_no_message_without_its_own_phone_metadata(self):
        payload = self.payload([])
        payload["entry"][0]["changes"].append({"value":{"messages":[{"id":"x","type":"text","from":"1"}]}})
        self.assertEqual(self.r.accept(*self.sign(payload))[0], 403)

    def test_signature_and_phone_are_required(self):
        body, sig = self.sign(self.payload([]))
        self.assertEqual(self.r.accept(body, "bad")[0], 403)
        self.assertEqual(self.r.accept(body, sig)[0], 200)
        other, other_sig = self.sign(self.payload([], "99"))
        self.assertEqual(self.r.accept(other, other_sig)[0], 403)

    def test_filters_non_customer_messages(self):
        messages = [{"id": "status", "type": "status", "from": "1"}, {"id": "group", "type": "text", "from": "1@g.us"}, {"id": "echo", "type": "text", "from": "1", "is_echo": True}]
        body, sig = self.sign(self.payload(messages))
        self.assertEqual(self.r.accept(body, sig), (200, "ok"))
        with closing(receiver.sqlite3.connect(self.r.state.path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM messages").fetchone()[0], 0)

    def test_batch_is_split_and_duplicate_is_ignored(self):
        messages = [{"id": "a", "type": "text", "from": "1", "text": {"body": "hi"}}, {"id": "b", "type": "image", "from": "1", "image": {"id": "m"}}]
        body, sig = self.sign(self.payload(messages))
        self.assertEqual(self.r.accept(body, sig), (200, "ok"))
        self.assertEqual(self.r.accept(body, sig), (200, "ok"))
        with closing(receiver.sqlite3.connect(self.r.state.path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM messages").fetchone()[0], 2)

    def test_worker_calls_process_non_live(self):
        message = {"id": "c", "type": "text", "from": "1", "text": {"body": "hi"}}
        body, sig = self.sign(self.payload([message]))
        with patch.dict("sys.modules", {"auto_reply": type("M", (), {"process": staticmethod(lambda *a, **k: "ask")})()}):
            self.r.accept(body, sig)
            deadline = time.time() + 2
            while time.time() < deadline:
                with closing(receiver.sqlite3.connect(self.r.state.path)) as db:
                    row = db.execute("SELECT status,result FROM messages WHERE message_id='c'").fetchone()
                if row and row[0] == "done":
                    break
                time.sleep(.01)
            self.assertEqual(row, ("done", "ask"))


if __name__ == "__main__":
    unittest.main()

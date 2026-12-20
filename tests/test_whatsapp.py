import importlib.util
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import URLError


SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "mechanical-quote-assistant" / "scripts" / "whatsapp.py"
SPEC = importlib.util.spec_from_file_location("whatsapp_helper", SCRIPT)
whatsapp = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(whatsapp)


def webhook(message):
    return {"object": "whatsapp_business_account", "entry": [{"changes": [{"value": {"messages": [message]}}]}]}


class FakeResponse:
    def __init__(self, body):
        self.body = body

    def read(self, _limit=None):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class WhatsAppHelperTests(unittest.TestCase):
    def _staff_case(self, root, message_id="message-send", timestamp="1735689600"):
        webhook_file = root / f"{message_id}.json"
        webhook_file.write_text(json.dumps(webhook({
            "id": message_id, "from": "15551234567", "timestamp": timestamp, "type": "text",
            "text": {"body": "customer request"}
        })), encoding="utf-8")
        return whatsapp.ingest_verified_webhook(webhook_file, root / "cases", {"15551234567"})

    def test_text_case_routes_back_to_allowlisted_original_sender(self):
        case = whatsapp.parse_verified_webhook(webhook({
            "id": "message-text", "from": "15551234567", "timestamp": "1735689600", "type": "text",
            "text": {"body": "customer request"}
        }), {"15551234567"})
        self.assertEqual(case["content"]["kind"], "text")
        self.assertEqual(case["routing"]["reply_to"], "15551234567")
        self.assertTrue(case["routing"]["staff_allowlisted"])

    def test_image_case_keeps_media_id_and_caption(self):
        case = whatsapp.parse_verified_webhook(webhook({
            "id": "message-image", "from": "15551234567", "timestamp": "1735689600", "type": "image",
            "image": {"id": "media-test", "caption": "photo caption", "mime_type": "image/jpeg"}
        }), {"15551234567"})
        self.assertEqual(case["content"], {
            "kind": "image", "media_id": "media-test", "caption": "photo caption", "mime_type": "image/jpeg"
        })

    def test_duplicate_case_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            webhook_file = root / "verified.json"
            webhook_file.write_text(json.dumps(webhook({
                "id": "same-message", "from": "15551234567", "timestamp": "1735689600", "type": "text", "text": {"body": "x"}
            })), encoding="utf-8")
            whatsapp.ingest_verified_webhook(webhook_file, root / "cases", {"15551234567"})
            with self.assertRaisesRegex(whatsapp.WhatsAppSafetyError, "duplicate"):
                whatsapp.ingest_verified_webhook(webhook_file, root / "cases", {"15551234567"})

    def test_expired_window_cannot_send(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            text = root / "reviewed.txt"
            text.write_text("approved reply", encoding="utf-8")
            case_file = self._staff_case(root, timestamp="1735689600")
            preview = whatsapp.execute_send(case_file=case_file, text_file=text, receipt_dir=root / "receipts",
                                             version="v99.0", now=datetime(2025, 1, 1, tzinfo=timezone.utc))
            confirm = preview["preview"]
            with self.assertRaisesRegex(whatsapp.WhatsAppSafetyError, "24-hour window"):
                whatsapp.execute_send(case_file=case_file, text_file=text, receipt_dir=root / "receipts",
                                      version="v99.0", send=True,
                                      confirm_recipient_sha256="x", confirm_summary="x",
                                      env={"WHATSAPP_ACCESS_TOKEN": "test", "WHATSAPP_PHONE_NUMBER_ID": "123"},
                                      now=datetime(2025, 1, 3, tzinfo=timezone.utc))

    def test_unknown_send_is_recorded_and_not_retried_implicitly(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            text = root / "reviewed.txt"
            text.write_text("approved reply", encoding="utf-8")
            case_file = self._staff_case(root, timestamp="1893456000")
            preview = whatsapp.execute_send(case_file=case_file, text_file=text, receipt_dir=root / "receipts",
                                             version="v99.0", now=datetime(2030, 1, 1, tzinfo=timezone.utc))
            confirm = preview["preview"]

            def offline(*_args, **_kwargs):
                raise URLError("offline")

            arguments = dict(case_file=case_file, text_file=text, receipt_dir=root / "receipts", version="v99.0", send=True,
                             confirm_recipient_sha256=confirm["recipient_sha256"],
                             confirm_summary=confirm["confirmation_summary"],
                             env={"WHATSAPP_ACCESS_TOKEN": "test", "WHATSAPP_PHONE_NUMBER_ID": "123"}, opener=offline,
                             now=datetime(2030, 1, 1, tzinfo=timezone.utc))
            with self.assertRaises(whatsapp.DeliveryUnknown):
                whatsapp.execute_send(**arguments)
            ledger = json.loads((root / "receipts" / "send-ledger.json").read_text(encoding="utf-8"))
            self.assertEqual(next(iter(ledger["records"].values()))["status"], "unknown")
            with self.assertRaisesRegex(whatsapp.WhatsAppSafetyError, "previous delivery outcome is unknown"):
                whatsapp.execute_send(**arguments)

    def test_successful_send_is_deduplicated(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            text = root / "reviewed.txt"
            text.write_text("approved reply", encoding="utf-8")
            case_file = self._staff_case(root, timestamp="1893456000")
            preview = whatsapp.execute_send(case_file=case_file, text_file=text, receipt_dir=root / "receipts",
                                             version="v99.0", now=datetime(2030, 1, 1, tzinfo=timezone.utc))["preview"]

            def sent(*_args, **_kwargs):
                return FakeResponse(b'{"messages":[{"id":"outbound-test"}]}')

            arguments = dict(case_file=case_file, text_file=text, receipt_dir=root / "receipts", version="v99.0", send=True,
                             confirm_recipient_sha256=preview["recipient_sha256"],
                             confirm_summary=preview["confirmation_summary"],
                             env={"WHATSAPP_ACCESS_TOKEN": "test", "WHATSAPP_PHONE_NUMBER_ID": "123"}, opener=sent,
                             now=datetime(2030, 1, 1, tzinfo=timezone.utc))
            self.assertEqual(whatsapp.execute_send(**arguments)["receipt"]["status"], "sent")
            with self.assertRaisesRegex(whatsapp.WhatsAppSafetyError, "already sent"):
                whatsapp.execute_send(**arguments)


if __name__ == "__main__":
    unittest.main()

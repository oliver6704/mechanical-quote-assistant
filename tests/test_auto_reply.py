"""End-to-end policy tests with local files and simulated providers."""
import hashlib
import json
import os
import sys
import tempfile
import time
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

SKILL = Path(__file__).resolve().parents[1] / "skills/mechanical-quote-assistant"
sys.path.insert(0, str(SKILL / "scripts"))
import auto_reply as bot


class DirectReply(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.config = self.root / "shop.json"
        self.shop = json.loads((SKILL / "examples/shop.json").read_text(encoding="utf-8"))
        self.shop.update(automation=True, businessPhoneId="123456", catalog=str(SKILL / "examples/catalog.json"))
        self.rule = self.shop["rules"][1]
        for rule in self.shop["rules"]:
            rule.update(approved=True, equivalenceVerified=True)
            rule["case"]["offer"]["validUntil"] = date.today().isoformat()
        self.event = {"id": "unit-A", "type": "text", "from": "15550100001",
                      "timestamp": str(int(time.time())), "text": {"body": "替代 Example Legacy OLD-20"}}
        self.start(patch.dict(os.environ, WHATSAPP_API_VERSION="v99.0", WHATSAPP_PHONE_NUMBER_ID="123456",
                              WHATSAPP_ACCESS_TOKEN="not-a-credential"))
        self.send = self.start(patch.object(bot.wa, "_send_message", return_value={"messages": [{"id": "ok"}]}))
        self.upload = self.start(patch.object(bot.wa, "_upload_media", return_value="upload-1"))
        self.media = self.start(patch.object(bot.wa, "download_case_image", return_value=self.root / "in.png"))
        self.ai = self.start(patch("identify.extract", return_value={"intent": "replace", "brand": "Example Legacy",
                                                                     "model": "OLD-20", "kind": "pump", "clear": True}))

    def start(self, mock):
        self.addCleanup(mock.stop)
        return mock.start()

    def run_one(self, live=True):
        self.config.write_text(json.dumps(self.shop), encoding="utf-8")
        return bot.process(self.event, self.config, self.root, live=live)

    def with_card(self):
        self.shop["artworkVersion"] = "spring"
        data = b"\x89PNG\r\n\x1a\nFAKE-TEST-CONTENT"
        (self.root / "product.png").write_bytes(data)
        self.rule.update(image="product.png", artworkVersion="spring", sha256=hashlib.sha256(data).hexdigest(),
                         imageFor={"brand": "Example Works", "model": "FP-20A"})

    def photo(self):
        self.shop.update(useAI=True, allowAIIdentity=True)
        self.event.update(type="image", image={"id": "1234", "caption": "Any replacement?"})

    def test_simulated_photo_to_approved_cross_brand_card(self):
        self.with_card()
        self.photo()
        self.assertEqual(self.run_one(), "accepted_quote")
        self.assertEqual(self.send.call_args.args[3], self.event["from"])
        self.assertIn("FP-20A", self.send.call_args.args[4])
        self.assertIn("MYR 352.40", self.send.call_args.args[4])
        self.assertEqual(self.send.call_args.args[5], "upload-1")
        self.assertEqual(self.run_one(), "manual")
        self.send.assert_called_once()

    def test_live_disabled_and_preview_never_touch_provider(self):
        self.photo()
        self.shop["automation"] = False
        self.assertEqual(self.run_one(), "disabled")
        self.assertEqual(self.run_one(live=False), "preview")
        for fn in (self.ai, self.send, self.upload, self.media):
            fn.assert_not_called()

    def test_default_ai_needs_customer_confirmation(self):
        self.photo()
        self.shop["allowAIIdentity"] = False
        self.assertEqual(self.run_one(), "accepted_ask")
        self.assertIn("OLD-20", self.send.call_args.args[4])
        self.assertNotIn("MYR", self.send.call_args.args[4])

    def test_other_account_is_blocked(self):
        self.shop["businessPhoneId"] = "000999"
        self.assertEqual(self.run_one(), "disabled")
        self.send.assert_not_called()

    def test_exact_quote_and_no_redirection(self):
        self.event["text"]["body"] = "quote Example Works FP-20A"
        self.assertEqual(self.run_one(), "accepted_quote")
        self.assertNotIn("Suggested replacement", self.send.call_args.args[4])
        self.assertNotIn("替代款", self.send.call_args.args[4])
        self.ai.assert_not_called()

    def test_wrong_card_and_expired_price(self):
        self.with_card()
        self.rule["sha256"] = "changed"
        self.assertEqual(self.run_one(), "accepted_handoff")
        self.upload.assert_not_called()
        self.assertNotIn("MYR", self.send.call_args.args[4])
        self.event["from"] = "15550100002"
        self.with_card()
        self.rule["case"]["offer"]["validUntil"] = "2000-01-01"
        self.assertEqual(self.run_one(), "accepted_handoff")
        self.assertNotIn("MYR", self.send.call_args.args[4])

    def test_retired_card_blocked_even_if_model_and_digest_match(self):
        self.with_card()
        self.shop["artworkVersion"] = "summer"
        self.assertEqual(self.run_one(), "accepted_handoff")
        self.upload.assert_not_called()

    def test_expired_event_unknown_result_and_human_pause(self):
        self.event.update(timestamp=str(int(time.time()) - 86401))
        self.assertEqual(self.run_one(), "manual")
        self.event.update(timestamp=str(int(time.time())))
        self.send.return_value = {}
        self.assertEqual(self.run_one(), "unknown")
        self.assertEqual(self.run_one(), "manual")
        self.send.assert_called_once()

    def test_opt_out_and_nonbusiness(self):
        self.event["text"]["body"] = "Good afternoon"
        self.assertEqual(self.run_one(), "ignored")
        self.event["text"]["body"] = "unsubscribe"
        self.assertEqual(self.run_one(), "stopped")
        self.event["text"]["body"] = "quote Example Works FP-20A"
        self.assertEqual(self.run_one(), "manual")
        self.send.assert_not_called()

    def test_unknown_mapping_never_makes_up_offer(self):
        self.rule["equivalenceVerified"] = False
        self.assertEqual(self.run_one(), "accepted_handoff")
        self.assertNotIn("MYR", self.send.call_args.args[4])
        self.assertEqual(self.run_one(), "manual")

    def test_earlier_bad_match_cannot_approve_different_kind(self):
        self.photo()
        self.ai.return_value["kind"] = "motor"
        self.assertEqual(self.run_one(), "accepted_handoff")
        self.assertNotIn("MYR", self.send.call_args.args[4])

import base64
import json
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "skills" / "mechanical-quote-assistant"
sys.path.insert(0, str(SKILL / "scripts"))
from identify import extract


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def read(self):
        return json.dumps(self.payload).encode("utf-8")


class FakeOpener:
    def __init__(self, payload):
        self.payload = payload
        self.request = None

    def open(self, request, timeout):
        self.request = request
        return FakeResponse(self.payload)


def response_for(value):
    return {"output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(value)}]}]}


class IdentifyTests(unittest.TestCase):
    ENV = {"OPENAI_API_KEY": "test-key", "OPENAI_MODEL": "test-model"}

    def test_quote_requires_single_clear_identity_and_sends_safe_request(self):
        opener = FakeOpener(response_for({"intent": "quote", "brand": "Example Works", "model": "FP-20A", "clear": True, "kind": "pump"}))
        result = extract("Please quote one Example Works FP-20A.", env=self.ENV, opener=opener)
        self.assertEqual(result, {"intent": "quote", "brand": "Example Works", "model": "FP-20A", "clear": True, "kind": "pump"})
        sent = json.loads(opener.request.data)
        self.assertFalse(sent["store"])
        self.assertEqual(sent["model"], "test-model")
        self.assertEqual(sent["text"]["format"]["type"], "json_schema")
        self.assertTrue(sent["text"]["format"]["strict"])
        self.assertNotIn("test-key", opener.request.data.decode())

    def test_extra_voltage_constraint_is_not_clear(self):
        opener = FakeOpener(response_for({"intent": "quote", "brand": "Example Works", "model": "FP-20A", "clear": True, "kind": "pump"}))
        result = extract("Quote Example Works FP-20A, 230 V only.", env=self.ENV, opener=opener)
        self.assertFalse(result["clear"])

    def test_missing_credentials_routes_to_human_without_network(self):
        result = extract("Need a replacement pump", env={})
        self.assertEqual(result, {"intent": "human", "brand": "", "model": "", "clear": False, "kind": "unknown"})

    def test_invalid_or_oversized_image_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / "plate.jpg"
            image.write_bytes(b"not-a-jpeg")
            self.assertEqual(extract("Quote this", image, env=self.ENV)["intent"], "human")
            image.write_bytes(b"\xff\xd8\xff" + b"x" * (5 * 1024 * 1024))
            self.assertEqual(extract("Quote this", image, env=self.ENV)["intent"], "human")

    def test_image_is_embedded_as_local_data_uri(self):
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / "plate.png"
            image.write_bytes(b"\x89PNG\r\n\x1a\n" + b"pixels")
            opener = FakeOpener(response_for({"intent": "unclear", "brand": "Example Works", "model": "FP-20A", "clear": False, "kind": "pump"}))
            result = extract("", image, env=self.ENV, opener=opener)
            self.assertEqual(result["intent"], "unclear")
            self.assertFalse(result["clear"])
            sent = json.loads(opener.request.data)
            image_item = sent["input"][0]["content"][1]
            self.assertTrue(image_item["image_url"].startswith("data:image/png;base64,"))
            self.assertEqual(base64.b64decode(image_item["image_url"].split(",", 1)[1])[:8], b"\x89PNG\r\n\x1a\n")

    def test_default_transport_has_no_redirect_handler(self):
        # The production opener is intentionally private; this checks the
        # redirect policy without making a network request.
        from identify import _NoRedirect
        self.assertIsNone(_NoRedirect().redirect_request(None, None, 302, "", {}, "https://evil.example/"))


if __name__ == "__main__":
    unittest.main()

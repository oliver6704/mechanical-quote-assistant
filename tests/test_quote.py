"""Offline behavioral tests. No accounts, customer data or vendor APIs."""
import csv
import json
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from datetime import date
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "skills/mechanical-quote-assistant"
sys.path.insert(0, str(SKILL / "scripts"))
from quote import find, load_rows, quote


class Quotes(unittest.TestCase):
    def setUp(self):
        self.rows = load_rows(SKILL / "examples/catalog.json")
        self.case = json.loads((SKILL / "examples/replacement.json").read_text(encoding="utf-8"))
        self.offer = self.case["offer"]
        self.offer["validUntil"] = date.today().isoformat()
        self.req = self.case["requirements"]

    def test_forwardable_price_and_private_evidence_are_separate(self):
        self.rows[0].update(note="private row", costPrice=9916, price=9917, minPrice=9918, stock=17)
        out = quote(self.rows, self.case)
        self.assertEqual(out["status"], "draft")
        self.assertIn("MYR 704.80", out["reply"])
        self.assertIn("40 L/min @ 26 m", out["reply"])
        self.assertNotIn("MYR", json.dumps(out["artwork"]))
        for s in ("private row", "9916", "9917", "9918", "stock", "FP-20B"):
            self.assertNotIn(s, json.dumps(out))

    def test_maxima_are_not_a_duty_point(self):
        out = quote(self.rows[2:], self.case)
        self.assertEqual(out["status"], "review")
        self.assertIn("duty", out["candidates"][0]["verify"])
        self.assertNotIn("MYR", out["reply"])

    def test_missing_duty_and_missing_photos(self):
        del self.req["duty"]
        out = quote(self.rows, self.case)
        self.assertEqual(out["missing"], ["duty"])
        self.assertIn("工作點", out["reply"])
        self.assertNotIn("MYR", out["reply"])
        self.assertEqual(quote(self.rows, {"mode": "replacement"})["status"], "identify")

    def test_even_one_hard_conflict_blocks_approval(self):
        for field in ["voltage", "phase", "frequency", "medium", "connection", "mounting", "port"]:
            with self.subTest(field=field):
                r = dict(self.rows[0], **{field: "incompatible"})
                out = quote([r], self.case)
                self.assertEqual(out["status"], "no_match")
                self.assertNotIn("artwork", out)

    def test_no_unapproved_price_or_fit(self):
        for attr, bad in [("unitPrice", "-1"), ("unitPrice", "0"), ("unitPrice", "9.001"),
                          ("currency", ""), ("validUntil", "2000-01-01"), ("quantity", 1.5),
                          ("specsVerified", "yes"), ("fitVerified", False), ("model", "FP-20B")]:
            with self.subTest(attr=attr):
                case = deepcopy(self.case)
                case["offer"][attr] = bad
                with self.assertRaises(ValueError):
                    quote(self.rows, case)

    def test_exact_variants_and_collision(self):
        query = {"mode": "exact", "model": "FP- 20a", "brand": "EXAMPLE WORKS"}
        self.assertEqual(quote(self.rows, query)["matches"], 1)
        self.assertEqual(quote(self.rows, dict(query, model="FP-20"))["matches"], 0)
        self.assertEqual(quote(self.rows, dict(query, model="FP20A"))["matches"], 0)
        twice = self.rows + [self.rows[0]]
        self.assertEqual(quote(twice, dict(query, offer=self.offer))["status"], "ambiguous")
        self.assertEqual(quote(twice, self.case)["status"], "review")

    def test_legacy_table_and_bad_identity(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "legacy.csv"
            path.write_text("brand,model,voltage,note,price\nExample,Price (RM),,,\nExample,X1,3 Phase,private,400\n",
                            encoding="utf-8-sig")
            rows = load_rows(path)
            self.assertEqual(len(rows), 1)
            result = find(rows, ["brand=example"])
            self.assertEqual(result["leads"][0]["phase"], "3 Phase")
            self.assertNotIn("voltage", result["leads"][0])
            self.assertEqual(quote(rows, self.case)["status"], "map_catalog")
            with self.assertRaises(ValueError):
                find(rows, ["costPrice=400"])

    def test_exact_approved_offer_and_no_internal_fallback(self):
        case = {"mode": "exact", "model": "FP-20A"}
        self.rows[0].update(price=670, costPrice=330, note="private", warranty="unverified")
        self.assertNotIn("reply", quote(self.rows, case))
        self.offer.pop("warranty")
        self.rows[0]["power"] = "10 W\ninternal note"
        out = quote(self.rows, dict(case, offer=self.offer))
        self.assertIn("需確認", out["reply"])
        self.assertNotIn("internal", out["reply"])
        self.assertNotIn("unverified", out["reply"])

    def test_motor_requires_shaft_and_frame(self):
        req = {"kind": "motor", "voltage": "400 V", "phase": "3", "frequency": "50 Hz",
               "mounting": "B3", "power": "1.1 kW", "speed": "1450 rpm", "frame": "90S",
               "shaft": "24 x 50 mm", "dutyClass": "S1"}
        row = dict(req, brand=self.offer["brand"], model=self.offer["model"])
        self.case["requirements"] = req
        self.assertEqual(quote([row], self.case)["status"], "draft")
        del row["shaft"]
        self.assertEqual(quote([row], self.case)["status"], "review")
        req["unreviewedRequirement"] = "special"
        with self.assertRaises(ValueError):
            quote([row], self.case)

    def test_export_is_new_file_and_contains_only_reply(self):
        with tempfile.TemporaryDirectory() as d:
            reply = Path(d) / "reply.txt"
            cmd = [sys.executable, "-B", str(SKILL / "scripts/quote.py"), "--catalog",
                   str(SKILL / "examples/catalog.json"), "--case", str(SKILL / "examples/incomplete.json"),
                   "--text-out", str(reply)]
            out = subprocess.run(cmd, check=True, capture_output=True)
            self.assertEqual(json.loads(out.stdout)["reply"], reply.read_text(encoding="utf-8").strip())
            self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)

    def test_only_three_candidates_and_no_assumed_choice(self):
        self.case.pop("offer")
        many = [dict(self.rows[0], model=f"Q-{num}") for num in range(7)]
        out = quote(many, self.case)
        self.assertEqual(len(out["candidates"]), 3)
        self.assertEqual(out["status"], "shortlist")
        self.assertNotIn("MYR", out["reply"])


if __name__ == "__main__":
    unittest.main()

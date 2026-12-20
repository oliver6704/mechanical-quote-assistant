"""Local catalogue lookup and conservative quote drafts. Python 3.10+, no network."""
import argparse
import csv
import json
import re
import sys
import unicodedata
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LABELS = {
    "power": ("Power", "功率"), "voltage": ("Voltage", "電壓"),
    "phase": ("Phase", "相數"), "frequency": ("Frequency", "頻率"),
    "flowRate": ("Flow", "流量"), "head": ("Head", "揚程"),
    "port": ("Inlet / outlet", "進出口"), "connection": ("Connection", "接頭"),
    "speed": ("Speed", "轉速"), "frame": ("Frame", "機座"), "shaft": ("Shaft", "軸徑及軸長"),
    "mounting": ("Mounting", "安裝尺寸"), "dutyClass": ("Duty class", "工作制"),
    "pumpType": ("Pump type", "泵型"), "medium": ("Liquid", "液體"),
    "duty": ("Flow and head at the same operating point", "同一工作點的流量和揚程"),
}
COMMON = ("voltage", "phase", "frequency", "mounting")
PROFILES = {
    "pump": COMMON + ("pumpType", "medium", "port", "connection", "duty"),
    "motor": COMMON + ("power", "speed", "frame", "shaft", "dutyClass"),
}
UNSET = {"", "-", "?", "unknown", "null", "none", "n/a", "tbc", "需確認", "待確認", "不明"}
PRIVATE = re.compile(r"cost|margin|discount|wholesale|tradeprice|(?:unit\s*)?price|"
                     r"成本|底價|利潤|折扣|進價|售價|供應商|報價|https?://|[$€£¥]|"
                     r"\b(?:RM|MYR|USD|EUR|CNY|SGD)\s*\d", re.I)


def clean(value):
    if type(value) not in (str, int, float):
        return ""
    t = str(value).strip()
    if (t.casefold() in UNSET or len(t) > 120 or PRIVATE.search(t)
            or any(unicodedata.category(c).startswith("C") or c in "\u2028\u2029" for c in t)):
        return ""
    return t


def norm(value):
    return " ".join(clean(value).casefold().split())


def key(value):
    # Preserve decimal points, slashes, dashes and suffixes. Never fuzzy-join variants.
    return norm(value).replace(" ", "")


def identity(record):
    return key(record.get("brand")), key(record.get("model"))


def load_rows(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as f:
        if Path(path).suffix.lower() == ".csv":
            reader = csv.DictReader(f)
            if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
                raise ValueError("Missing or duplicate CSV headers")
            rows = list(reader)
        else:
            rows = json.load(f)
    if not isinstance(rows, list) or any(not isinstance(r, dict) or None in r for r in rows):
        raise ValueError("Expected a list of products or a CSV with named columns")
    usable = [r for r in rows if all(identity(r))]
    if not usable:
        raise ValueError("No products with a readable brand and model")
    if len(usable) != len(rows):
        print(f"Review source: skipped {len(rows) - len(usable)} invalid identities.", file=sys.stderr)
    return usable


def point(pair):
    if (isinstance(pair, list) and len(pair) == 2 and
            all(type(v) in (float, int) and 0 < v < float("inf") for v in pair)):
        return tuple(pair)
    return None


def has_point(row, target):
    pts = row.get("dutyPoints", [])
    if isinstance(pts, str):
        try:
            pts = json.loads(pts)
        except ValueError:
            return False
    return isinstance(pts, list) and any(point(p) == target for p in pts)


def facts(row):
    keys = ("brand", "model", "kind", *LABELS)
    public = {k: clean(row.get(k)) for k in keys if k != "duty" and clean(row.get(k))}
    voltage = public.get("voltage", "")
    if re.fullmatch(r"[13]\s*(?:ph|phase|相)", voltage, re.I):
        public.pop("voltage")
        public.setdefault("phase", voltage)
    return public


def find(rows, filters):
    """Explicit inventory filters for legacy tables. Results are leads, never approvals."""
    allowed = {"brand", "category", "kind", "model", *LABELS} - {"duty"}
    checks = {}
    for item in filters:
        name, sep, value = item.partition("=")
        if not sep or name not in allowed or not key(value) or name in checks:
            raise ValueError("Use distinct field=value filters for known product fields")
        checks[name] = key(value)
    matches = [r for r in rows if all(key(r.get(k)) == v for k, v in checks.items())]
    return {"status": "inventory_search", "matches": len(matches),
            "leads": [facts(r) for r in matches[:12]]}


def lookup(rows, model, brand=""):
    if not key(model) or (brand and not key(brand)):
        raise ValueError("Supply a readable model and brand")
    return [r for r in rows if key(r["model"]) == key(model)
            and (not brand or key(r["brand"]) == key(brand))]


def ask(missing):
    if not missing:
        return ("We’ll check the available options and get back to you.\n"
                "我們會核對可供應的選項後再回覆您。")
    en, zh = zip(*(LABELS[k] for k in missing[:3]))
    return ("Could you confirm " + ", ".join(en) + " or share a clear photo showing these details?\n"
            + "請協助確認" + "、".join(zh) + "，或補拍能看清這些資料的照片，謝謝。")


def screen(rows, req):
    kind = norm(req.get("kind"))
    if kind not in PROFILES:
        return {"status": "identify", "candidates": [],
                "reply": "Please share a clear nameplate photo, a full view and the application.\n"
                         "麻煩補拍清楚的銘牌及整機照片，並告訴我這台設備用在哪裡。"}
    fields = PROFILES[kind]
    if kind == "pump":
        fields += tuple(k for k in ("power", "speed") if k in req)
    unknown = set(req) - {"kind", *fields}
    if unknown:
        raise ValueError("Unrecognised requirement. Review extra constraints manually before quoting.")
    target = point(req.get("duty"))
    missing = [k for k in fields if not (target if k == "duty" else norm(req.get(k)))]
    counts = Counter(identity(row) for row in rows)
    found, conflicts = [], Counter()
    unmapped = sum(not norm(row.get("kind")) for row in rows)
    for raw in rows:
        row = facts(raw)
        if norm(row.get("kind")) != kind:
            continue
        different, unverified = [], []
        for k in fields:
            if k in missing:
                continue
            if k == "duty":
                if not has_point(raw, target):
                    unverified.append(k)
            elif not norm(row.get(k)):
                unverified.append(k)
            elif norm(row[k]) != norm(req[k]):
                different.append(k)
        if different:
            conflicts.update(different)
            continue
        if counts[identity(row)] != 1:
            unverified.append("ambiguousModel")
        found.append({"product": row, "verify": unverified})
    found.sort(key=lambda x: (len(x["verify"]), identity(x["product"])))
    status = ("need_details" if missing else "map_catalog" if not found and unmapped else "no_match" if not found else
              "review" if found[0]["verify"] else "shortlist")
    return {"status": status, "missing": missing, "unmapped": unmapped, "conflicts": dict(conflicts),
            "candidates": found[:3], "reply": ask(missing)}


def verify_offer(offer, row, replacement):
    if identity(offer) != identity(row) or not all(identity(offer)):
        raise ValueError("Offer must identify the same brand and model")
    if offer.get("specsVerified") is not True or (replacement and offer.get("fitVerified") is not True):
        raise ValueError("Verify source specifications and replacement fit before drafting")
    if not re.fullmatch(r"[A-Z]{3}|RM", str(offer.get("currency", ""))):
        raise ValueError("Supply a confirmed currency")
    if date.fromisoformat(str(offer.get("validUntil", ""))) < date.today():
        raise ValueError("Price approval expired")
    amount = str(offer.get("unitPrice", ""))
    qty = offer.get("quantity", 1)
    if not re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,2})?", amount) or Decimal(amount) <= 0:
        raise ValueError("Supply a positive customer unit price with at most two decimals")
    if type(qty) is not int or not 1 <= qty <= 999999:
        raise ValueError("Quantity must be a positive integer up to 999999")
    return Decimal(amount), qty


def quote(rows, case):
    if not isinstance(case, dict) or case.get("mode") not in ("exact", "replacement"):
        raise ValueError("Select exact or replacement mode")
    replacement = case["mode"] == "replacement"
    if set(case) - ({"mode", "requirements", "offer"} if replacement else {"mode", "brand", "model", "offer"}):
        raise ValueError("Unexpected case fields. Do not ignore unreviewed constraints.")
    offer = case.get("offer")
    if offer is not None and not isinstance(offer, dict):
        raise ValueError("Offer must be an object")
    if replacement:
        req = case.get("requirements", {})
        if not isinstance(req, dict):
            raise ValueError("Requirements must be an object")
        result = screen(rows, req)
        if result["status"] != "shortlist" or not offer:
            return result
        approved = [c["product"] for c in result["candidates"]
                    if not c["verify"] and identity(c["product"]) == identity(offer)]
        if len(approved) != 1:
            raise ValueError("Select one fully screened, unambiguous candidate")
        row = approved[0]
    else:
        matches = lookup(rows, case.get("model"), case.get("brand", ""))
        result = {"status": "no_match" if not matches else "ambiguous" if len(matches) > 1 else "review",
                  "matches": len(matches), "candidates": [{"product": facts(r)} for r in matches[:3]]}
        if len(matches) != 1 or not offer:
            return result
        row = facts(matches[0])
    amount, qty = verify_offer(offer, row, replacement)
    cur = offer["currency"]
    specs = {k: row[k] for k in LABELS if k in row}
    if not specs:
        raise ValueError("No verified customer specifications available")
    lines = [f'{row["brand"]} {row["model"]}']
    if replacement:
        lines.append("Proposed replacement / 建議替代款")
    lines.extend(f"{LABELS[k][0]} / {LABELS[k][1]}: {v}" for k, v in specs.items())
    if replacement and norm(row["kind"]) == "pump":
        flow, head = point(req["duty"])
        lines.append(f"Duty point / 工作點: {flow} L/min @ {head} m")
    lines.append(f"Unit price / 單價: {cur} {amount:,.2f}")
    if qty > 1:
        lines.append(f"Quantity / 數量: {qty}\nSubtotal / 小計: {cur} {amount * qty:,.2f}")
    warranty = clean(offer.get("warranty")) or "To be confirmed / 需確認"
    lines.append("Warranty / 保固: " + warranty)
    if replacement:
        lines.append("Please confirm the site connections before ordering.\n下單前請再次核對現場接管或安裝條件。")
    result.update(status="draft", reply="\n".join(lines),
                  artwork={"brand": row["brand"], "model": row["model"], "kind": row.get("kind"), "specs": specs})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--case", type=Path)
    choice.add_argument("--model")
    choice.add_argument("--find", nargs="+", metavar="FIELD=VALUE")
    choice.add_argument("--demo", action="store_true")
    parser.add_argument("--brand")
    parser.add_argument("--text-out", type=Path, help="Create a new private customer draft file")
    args = parser.parse_args()
    if args.brand is not None and args.model is None:
        parser.error("--brand goes with --model")
    if args.demo:
        if args.catalog or args.text_out:
            parser.error("Demo is isolated. It cannot export a draft or use a live catalog.")
        args.catalog = ROOT / "examples/catalog.json"
        args.case = ROOT / "examples/replacement.json"
    if not args.catalog:
        parser.error("Supply --catalog")
    try:
        if args.find:
            if args.text_out:
                raise ValueError("Inventory search cannot export a reply")
            print(json.dumps(find(load_rows(args.catalog), args.find), ensure_ascii=False, indent=2))
            return
        case = (json.loads(args.case.read_text(encoding="utf-8-sig")) if args.case else
                {"mode": "exact", "model": args.model, "brand": args.brand or ""})
        if args.demo:
            case["offer"]["validUntil"] = date.today().isoformat()
        result = quote(load_rows(args.catalog), case)
        if args.demo:
            result["reply"] = "DEMO ONLY / 虛構示例\n" + result["reply"]
        if args.text_out:
            if not result.get("reply"):
                raise ValueError("No customer reply available. Resolve model and source first.")
            with args.text_out.open("x", encoding="utf-8") as f:
                f.write(result["reply"] + "\n")
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, OSError, csv.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()

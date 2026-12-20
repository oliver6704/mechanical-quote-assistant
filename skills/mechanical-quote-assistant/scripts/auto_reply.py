"""One verified inbound message -> a policy decision -> optional Cloud API reply."""
import hashlib
import json
import os
import re
import sqlite3
import tempfile
import time
from pathlib import Path

import quote
import whatsapp as wa

ASK = ("Could you send a clear nameplate photo, a full view and the application? "
       "If possible, include the brand and complete model.\n"
       "麻煩補拍清楚的銘牌和整機，告訴我們用途。有品牌及完整型號也請一併提供。")
CHECK = ("We’ll check the model and installation details before recommending a unit.\n"
         "我們會先核對型號和安裝條件，再為您推薦合適的機型。")
HUMAN = ("A staff member will take over this enquiry.\n這筆詢問將由店員接手。")
STOP = re.compile(r"stop|unsubscribe|不要再傳|停止傳送|取消訂閱|不要联系|不要聯絡", re.I)
HUMAN_WORDS = re.compile(r"人工|真人|店員|店员|\b(?:agent|human|staff)\b", re.I)


def local_intent(text, rules):
    """Match complete, bounded requests only. Free text goes to opt-in extraction or review."""
    text = " ".join(text.strip(" ?？!！。.").casefold().split())
    matches = []
    for rule in rules:
        brand, model = quote.norm(rule["brand"]), quote.norm(rule["model"])
        if not brand or not model:
            continue
        item = f"{brand} {model}"
        forms = {"quote": (item, f"price {item}", f"{item} price", f"quote {item}",
                           f"{item} 多少錢", f"{item} 多少钱", f"報價 {item}", f"报价 {item}"),
                 "replace": (f"replace {item}", f"replacement for {item}", f"{item} replacement",
                             f"替代 {item}", f"{item} 有替代嗎", f"{item} 有替代吗")}
        if text in forms.get(rule["intent"], ()):
            matches.append({k: rule[k] for k in ("brand", "model", "intent")})
    if len(matches) == 1:
        return dict(matches[0], clear=True)
    if re.search(r"報價|报价|替代|水泵|馬達|马达|\b(?:pump|motor|quote|replacement)\b", text):
        return {"intent": "unclear", "clear": False}
    return {"intent": "other", "clear": False}


def decide(observation, shop, root):
    intent = observation["intent"]
    if intent == "other":
        return "ignore", "", None
    if intent == "human":
        return "handoff", HUMAN, None
    known = next((r for r in shop["rules"] if r.get("approved") is True
                  and quote.identity(r) == quote.identity(observation)), None)
    if intent == "unclear" and known and all(quote.identity(known)):
        label = quote.clean(known["brand"]) + " " + quote.clean(known["model"])
        return "ask", (f"Please confirm the nameplate. Reply “quote {label}” for the same model "
                       f"or “replace {label}” for an alternative.\n"
                       f"請核對銘牌，詢問同款請回覆「報價 {label}」，找替代款請回覆「替代 {label}」。"), None
    if intent not in ("quote", "replace") or observation.get("clear") is not True:
        return "ask", ASK, None
    wanted = quote.identity(observation)
    applicable = [r for r in shop["rules"] if r["intent"] == intent and quote.identity(r) == wanted]
    if not all(wanted) or len(applicable) != 1 or applicable[0].get("approved") is not True:
        return "handoff", CHECK, None
    rule = applicable[0]
    case = rule["case"]
    if intent == "quote" and (case.get("mode") != "exact" or quote.identity(case) != wanted):
        return "handoff", CHECK, None
    if intent == "replace" and (case.get("mode") != "replacement" or
                               rule.get("equivalenceVerified") is not True):
        return "handoff", CHECK, None
    try:
        rows = quote.load_rows(root / shop["catalog"])
        draft = quote.quote(rows, case)
        if draft["status"] != "draft":
            return "handoff", CHECK, None
        if draft["artwork"].get("kind") and observation.get("kind") in ("pump", "motor"):
            if draft["artwork"]["kind"] != observation["kind"]:
                return "handoff", CHECK, None
        if case["offer"].get("quantity", 1) != 1:
            return "handoff", CHECK, None
        image = None
        if rule.get("image"):
            if not shop.get("artworkVersion") or shop["artworkVersion"] != rule.get("artworkVersion"):
                return "handoff", CHECK, None
            image = wa._media_details(root / rule["image"])
            data, mime, checksum = image
            if (checksum != rule.get("sha256") or len(data) > 5_000_000 or
                    not data.startswith({"image/jpeg": b"\xff\xd8\xff", "image/png": b"\x89PNG\r\n\x1a\n"}[mime])
                    or quote.identity(rule.get("imageFor", {})) != quote.identity(case["offer"])):
                return "handoff", CHECK, None
        elif rule.get("allowTextOnly") is not True:
            return "handoff", CHECK, None
        reply = draft["reply"]
        if len(reply) > (1024 if image else 4096):
            return "handoff", CHECK, None
        return "quote", reply, image
    except (ValueError, KeyError, OSError, TypeError):
        return "handoff", CHECK, None


def observe(message, shop, live):
    kind = message["type"]
    text = (message[kind].get("caption") if kind == "image" else message[kind].get("body")) or ""
    if STOP.search(text):
        return {"intent": "stop"}
    if HUMAN_WORDS.search(text):
        return {"intent": "human"}
    plain = local_intent(text, shop["rules"]) if kind == "text" else {"intent": "unclear"}
    if plain.get("clear") or not live or shop.get("useAI") is not True:
        return plain
    from identify import extract
    if kind == "text":
        result = extract(text)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Only verified events from the receiver reach this function.
            payload = {"entry": [{"changes": [{"value": {"messages": [message]}}]}]}
            path = root / "in.json"
            path.write_text(json.dumps(wa.parse_verified_webhook(payload)), encoding="utf-8")
            image = wa.download_case_image(path, root, os.environ["WHATSAPP_API_VERSION"],
                                           os.environ["WHATSAPP_ACCESS_TOKEN"])
            result = extract(text, image)
    if result.get("clear") is True and shop.get("allowAIIdentity") is not True:
        return dict(result, intent="unclear", clear=False)
    return result


def process(message, config_path: Path, state_dir: Path, *, live: bool) -> str:
    """Called serially by receiver.py after signature checks and durable deduplication."""
    shop = json.loads(config_path.read_text(encoding="utf-8-sig"))
    now = int(time.time())
    if message.get("type") not in ("text", "image") or not 0 <= now - int(message["timestamp"]) < 86400:
        return "manual"
    if live and (shop.get("automation") is not True or not shop.get("businessPhoneId")
                 or shop["businessPhoneId"] != os.environ.get("WHATSAPP_PHONE_NUMBER_ID")):
        return "disabled"
    sender = wa._normalise_recipient(message["from"])
    peer = hashlib.sha256(sender.encode()).hexdigest()
    state_dir.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(state_dir / ("live-chats.db" if live else "test-chats.db"))
    try:
        db.execute("CREATE TABLE IF NOT EXISTS chats (peer TEXT PRIMARY KEY, action TEXT, ts INTEGER)")
        previous = db.execute("SELECT action,ts FROM chats WHERE peer=?", (peer,)).fetchone()
        if previous and (previous[0] == "stop" or
                         (previous[0] in ("handoff", "pending") and now - previous[1] < 86400)):
            return "manual"
        observation = observe(message, shop, live)
        if observation["intent"] == "stop":
            action, text, image = "stop", "", None
        else:
            action, text, image = decide(observation, shop, config_path.parent)
        if action == "ignore":
            return "ignored"
        if previous and previous[0] == "ask" and action == "ask" and now - previous[1] < 86400:
            action, text = "handoff", CHECK
        if previous and action == previous[0] == "quote" and now - previous[1] < 30:
            return "manual"
        def remember(value):
            db.execute("INSERT OR REPLACE INTO chats VALUES(?,?,?)", (peer, value, now))
            db.commit()
        if not live or action == "stop":
            remember(action)
            if not live:
                event = hashlib.sha256(message["id"].encode()).hexdigest()
                preview = {"action": action, "reply": text, "image_sha256": image[2] if image else None}
                with (state_dir / f"preview-{event}.json").open("x", encoding="utf-8") as f:
                    json.dump(preview, f, ensure_ascii=False)
            return "preview" if not live else "stopped"
        version, token = os.environ["WHATSAPP_API_VERSION"], os.environ["WHATSAPP_ACCESS_TOKEN"]
        phone = shop["businessPhoneId"]
        if not re.fullmatch("[0-9]+", phone) or not token:
            return "disabled"
        opener = wa._NO_REDIRECT_OPENER.open
        remember("pending")
        media_id = None
        if image:
            data, mime, _ = image
            name = "product.png" if mime == "image/png" else "product.jpg"
            media_id = wa._upload_media(version, phone, token, name, mime, data, opener)
        if int(time.time()) - int(message["timestamp"]) >= 86400:
            return "manual"
        response = wa._send_message(version, phone, token, sender, text, media_id, opener)
        if not response.get("messages", [{}])[0].get("id"):
            return "unknown"
        remember(action)
        return "accepted_" + action
    finally:
        db.close()

#!/usr/bin/env python3
"""Offline-first helper for one already-verified WhatsApp Cloud API webhook.

This program is intentionally not a webhook server.  A trusted receiver must
validate the Meta signature before it stores a webhook JSON file for this tool.
The program never prints a phone number, webhook text, caption, or access token.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import mimetypes
import os
import re
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen


GRAPH_HOST = "graph.facebook.com"
MEDIA_HOST = "lookaside.fbsbx.com"
MAX_MEDIA_BYTES = 25 * 1024 * 1024
PHONE_RE = re.compile(r"^\+?[1-9]\d{7,14}$")
VERSION_RE = re.compile(r"^v\d+\.\d+$")
CASE_ID_RE = re.compile(r"^[a-f0-9]{20}$")


class WhatsAppSafetyError(ValueError):
    """Raised before an operation that would be unsafe or ambiguous."""


class DeliveryUnknown(RuntimeError):
    """The request may have reached Meta, so an automatic retry is unsafe."""


class _NoRedirect(HTTPRedirectHandler):
    """Do not forward an Authorization header to a redirect destination."""

    def redirect_request(self, request, fp, code, msg, headers, newurl):  # type: ignore[override]
        return None


_NO_REDIRECT_OPENER = build_opener(_NoRedirect())


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_time(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise WhatsAppSafetyError("timestamp must be ISO-8601") from error
    if parsed.tzinfo is None:
        raise WhatsAppSafetyError("timestamp must include a timezone")
    return parsed.astimezone(timezone.utc)


def _webhook_received_at(value: Any) -> str:
    try:
        timestamp = int(str(value))
        received = datetime.fromtimestamp(timestamp, timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError) as error:
        raise WhatsAppSafetyError("webhook timestamp is required and must be Unix seconds") from error
    return received.isoformat()


def _sha256(value: bytes | str) -> str:
    if isinstance(value, str):
        value = value.encode("utf-8")
    return hashlib.sha256(value).hexdigest()


def _safe_json_load(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise WhatsAppSafetyError("could not read JSON input") from error


def _write_json_new(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        raise WhatsAppSafetyError("duplicate message: a case file already exists")
    temporary = path.with_suffix(path.suffix + ".tmp")
    try:
        temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temporary.replace(path)
    finally:
        if temporary.exists():
            temporary.unlink()


def _replace_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
        temporary = Path(handle.name)
    temporary.replace(path)


def _single_message(payload: Mapping[str, Any]) -> Mapping[str, Any]:
    messages: list[Mapping[str, Any]] = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            messages.extend(message for message in change.get("value", {}).get("messages", []) if isinstance(message, dict))
    if len(messages) != 1:
        raise WhatsAppSafetyError("expected exactly one message in the verified webhook file")
    return messages[0]


def _normalise_recipient(value: str) -> str:
    if not PHONE_RE.fullmatch(value):
        raise WhatsAppSafetyError("recipient must be a complete E.164-style number")
    return value.lstrip("+")


def load_staff_allowlist(file_path: Path | None = None, environment: Mapping[str, str] | None = None) -> set[str]:
    """Load staff WhatsApp IDs from a local newline file or one environment variable."""
    environment = os.environ if environment is None else environment
    entries: list[str] = []
    if file_path is not None:
        try:
            entries.extend(file_path.read_text(encoding="utf-8").splitlines())
        except OSError as error:
            raise WhatsAppSafetyError("could not read staff allowlist file") from error
    entries.extend(str(environment.get("WHATSAPP_STAFF_ALLOWLIST") or "").split(","))
    allowed: set[str] = set()
    for entry in entries:
        entry = entry.strip()
        if entry:
            allowed.add(_normalise_recipient(entry))
    return allowed


def parse_verified_webhook(payload: Mapping[str, Any], staff_allowlist: set[str] | None = None) -> dict[str, Any]:
    """Convert one verified text or image message to a private case payload."""
    if payload.get("object") not in (None, "whatsapp_business_account"):
        raise WhatsAppSafetyError("unexpected webhook object")
    message = _single_message(payload)
    message_id = str(message.get("id") or "")
    sender = str(message.get("from") or "")
    kind = str(message.get("type") or "")
    if not message_id or not sender:
        raise WhatsAppSafetyError("message id and sender are required")
    sender_normalised = _normalise_recipient(sender)
    if staff_allowlist is not None and sender_normalised not in staff_allowlist:
        raise WhatsAppSafetyError("sender is not permitted by the staff allowlist")
    if kind == "text":
        text = str(message.get("text", {}).get("body") or "")
        if not text.strip():
            raise WhatsAppSafetyError("text message has no body")
        content: dict[str, Any] = {"kind": "text", "customer_text": text}
    elif kind == "image":
        image = message.get("image") or {}
        media_id = str(image.get("id") or "")
        if not media_id:
            raise WhatsAppSafetyError("image message has no media id")
        content = {
            "kind": "image",
            "media_id": media_id,
            "caption": str(image.get("caption") or ""),
            "mime_type": str(image.get("mime_type") or "")
        }
    else:
        raise WhatsAppSafetyError("only text and image messages are supported")
    return {
        "schema": "mechanical-quote-assistant.whatsapp-case/v1",
        "case_id": _sha256(message_id)[:20],
        "received_at": _webhook_received_at(message.get("timestamp")),
        "message_id_sha256": _sha256(message_id),
        "sender_sha256": _sha256(sender),
        "content": content,
        "private": True,
        "routing": {
            "mode": "staff_forward" if staff_allowlist is not None else "manual",
            "staff_allowlisted": staff_allowlist is not None,
            "reply_to": sender_normalised if staff_allowlist is not None else ""
        },
        "signature_note": "Signature verification was performed by the trusted receiver before this file was supplied."
    }


def ingest_verified_webhook(webhook_file: Path, cases_dir: Path, staff_allowlist: set[str] | None = None) -> Path:
    case = parse_verified_webhook(_safe_json_load(webhook_file), staff_allowlist)
    output = cases_dir / f"case-{case['case_id']}.json"
    _write_json_new(output, case)
    return output


def _graph_url(version: str, path: str) -> str:
    if not VERSION_RE.fullmatch(version):
        raise WhatsAppSafetyError("API version must look like vNN.N")
    clean_path = path.strip("/")
    if not clean_path or "//" in clean_path:
        raise WhatsAppSafetyError("invalid Graph API path")
    return f"https://{GRAPH_HOST}/{version}/{clean_path}"


def _meta_media_url(value: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme != "https" or parsed.hostname != MEDIA_HOST:
        raise WhatsAppSafetyError("Meta returned an untrusted media download URL")
    return value


def _http_json(request: Request, opener: Callable[..., Any] = _NO_REDIRECT_OPENER.open) -> Mapping[str, Any]:
    try:
        with opener(request, timeout=30) as response:
            raw = response.read(MAX_MEDIA_BYTES + 1)
    except HTTPError as error:
        raise WhatsAppSafetyError("Meta rejected the request") from error
    except (URLError, TimeoutError, OSError) as error:
        raise DeliveryUnknown("network or HTTP result is unknown") from error
    if len(raw) > MAX_MEDIA_BYTES:
        raise WhatsAppSafetyError("response exceeds safety limit")
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise WhatsAppSafetyError("Meta response was not JSON") from error
    if not isinstance(parsed, dict):
        raise WhatsAppSafetyError("Meta response JSON must be an object")
    return parsed


def download_case_image(case_file: Path, media_dir: Path, version: str, token: str,
                        opener: Callable[..., Any] = _NO_REDIRECT_OPENER.open,
                        require_staff_case: bool = False) -> Path:
    case = _safe_json_load(case_file)
    routing = case.get("routing", {})
    if routing.get("mode") == "staff_forward" and routing.get("staff_allowlisted") is not True:
        raise WhatsAppSafetyError("a non-allowlisted staff case cannot download media")
    if require_staff_case and (routing.get("mode") != "staff_forward" or routing.get("staff_allowlisted") is not True):
        raise WhatsAppSafetyError("only an allowlisted staff-forward case may download media")
    content = case.get("content", {})
    if content.get("kind") != "image" or not content.get("media_id"):
        raise WhatsAppSafetyError("case does not contain an image media id")
    headers = {"Authorization": f"Bearer {token}"}
    metadata = _http_json(Request(_graph_url(version, str(content["media_id"])), headers=headers), opener)
    download_url = _meta_media_url(str(metadata.get("url") or ""))
    mime_type = str(metadata.get("mime_type") or content.get("mime_type") or "")
    extension = {"image/jpeg": ".jpg", "image/png": ".png"}.get(mime_type)
    if extension is None:
        raise WhatsAppSafetyError("only JPEG and PNG inbound images may be downloaded")
    try:
        with opener(Request(download_url, headers=headers), timeout=30) as response:
            data = response.read(MAX_MEDIA_BYTES + 1)
    except HTTPError as error:
        raise WhatsAppSafetyError("Meta rejected the image download") from error
    except (URLError, TimeoutError, OSError) as error:
        raise DeliveryUnknown("image download result is unknown") from error
    if len(data) > MAX_MEDIA_BYTES:
        raise WhatsAppSafetyError("image exceeds safety limit")
    media_dir.mkdir(parents=True, exist_ok=True)
    filename = f"case-{case.get('case_id', 'image')}{extension}"
    destination = media_dir / filename
    if destination.exists():
        raise WhatsAppSafetyError("refusing to overwrite an existing private image")
    with tempfile.NamedTemporaryFile("wb", dir=media_dir, delete=False) as handle:
        handle.write(data)
        temporary = Path(handle.name)
    temporary.replace(destination)
    content["downloaded_image"] = {"filename": filename, "mime_type": mime_type, "sha256": _sha256(data)}
    case["content"] = content
    _replace_json(case_file, case)
    return destination


def _read_reviewed_text(path: Path) -> tuple[str, str]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise WhatsAppSafetyError("could not read reviewed customer text file") from error
    if not text.strip():
        raise WhatsAppSafetyError("reviewed customer text file is empty")
    return text, _sha256(text)


def _media_details(media_file: Path | None) -> tuple[bytes | None, str | None, str | None]:
    if media_file is None:
        return None, None, None
    if media_file.suffix.lower() not in (".jpg", ".jpeg", ".png"):
        raise WhatsAppSafetyError("only JPEG and PNG outbound files are accepted")
    try:
        data = media_file.read_bytes()
    except OSError as error:
        raise WhatsAppSafetyError("could not read outbound image") from error
    if not data or len(data) > MAX_MEDIA_BYTES:
        raise WhatsAppSafetyError("outbound image is empty or exceeds safety limit")
    return data, mimetypes.types_map.get(media_file.suffix.lower(), "image/jpeg"), _sha256(data)


def build_send_preview(recipient: str, text: str, text_sha256: str, media_file: Path | None,
                       media_sha256: str | None, window_ends_at: str | None) -> dict[str, Any]:
    normalised = _normalise_recipient(recipient)
    summary_source = "|".join((normalised, text_sha256, media_sha256 or "", window_ends_at or ""))
    return {
        "recipient_sha256": _sha256(normalised),
        "text_characters": len(text),
        "text_sha256": text_sha256,
        "image_filename": media_file.name if media_file else None,
        "image_sha256": media_sha256,
        "window_ends_at": window_ends_at,
        "confirmation_summary": _sha256(summary_source)[:24]
    }


def _staff_case_route(case_file: Path) -> tuple[str, datetime, str]:
    case = _safe_json_load(case_file)
    routing = case.get("routing", {})
    if routing.get("mode") != "staff_forward" or routing.get("staff_allowlisted") is not True:
        raise WhatsAppSafetyError("sending from a case requires an allowlisted staff-forward case")
    message_id_sha256 = str(case.get("message_id_sha256") or "")
    case_id = str(case.get("case_id") or "")
    if not re.fullmatch(r"[a-f0-9]{64}", message_id_sha256) or not CASE_ID_RE.fullmatch(case_id):
        raise WhatsAppSafetyError("case has an invalid message identity")
    if case_id != message_id_sha256[:20]:
        raise WhatsAppSafetyError("case identity does not match its message hash")
    recipient = _normalise_recipient(str(routing.get("reply_to") or ""))
    if _sha256(recipient) != str(case.get("sender_sha256") or ""):
        raise WhatsAppSafetyError("case reply recipient does not match the original sender")
    received_at = _parse_time(str(case.get("received_at") or ""))
    return recipient, received_at + timedelta(hours=24), case_id


def _acquire_ledger_lock(receipt_dir: Path) -> Path:
    receipt_dir.mkdir(parents=True, exist_ok=True)
    lock_path = receipt_dir / ".send-ledger.lock"
    try:
        with lock_path.open("x", encoding="utf-8") as handle:
            handle.write("locked\n")
    except FileExistsError as error:
        raise WhatsAppSafetyError("another send operation is in progress") from error
    return lock_path


def _load_ledger(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"schema": "mechanical-quote-assistant.whatsapp-send-ledger/v1", "records": {}}
    payload = _safe_json_load(path)
    if not isinstance(payload, dict) or not isinstance(payload.get("records"), dict):
        raise WhatsAppSafetyError("send ledger is invalid")
    return payload


def _multipart_image(filename: str, mime_type: str, content: bytes) -> tuple[bytes, str]:
    boundary = "----mechanical-quote-assistant-media"
    head = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"messaging_product\"\r\n\r\nwhatsapp\r\n"
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\n"
            f"Content-Type: {mime_type}\r\n\r\n").encode("utf-8")
    return head + content + f"\r\n--{boundary}--\r\n".encode("ascii"), boundary


def _upload_media(version: str, phone_number_id: str, token: str, filename: str, mime_type: str,
                  content: bytes, opener: Callable[..., Any]) -> str:
    body, boundary = _multipart_image(filename, mime_type, content)
    request = Request(_graph_url(version, f"{phone_number_id}/media"), data=body, method="POST", headers={
        "Authorization": f"Bearer {token}", "Content-Type": f"multipart/form-data; boundary={boundary}"
    })
    response = _http_json(request, opener)
    media_id = str(response.get("id") or "")
    if not media_id:
        raise WhatsAppSafetyError("Meta upload response did not include a media id")
    return media_id


def _send_message(version: str, phone_number_id: str, token: str, recipient: str, text: str,
                  media_id: str | None, opener: Callable[..., Any]) -> Mapping[str, Any]:
    payload: dict[str, Any] = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": recipient}
    if media_id:
        payload.update({"type": "image", "image": {"id": media_id, "caption": text}})
    else:
        payload.update({"type": "text", "text": {"preview_url": False, "body": text}})
    request = Request(_graph_url(version, f"{phone_number_id}/messages"), data=json.dumps(payload).encode("utf-8"),
                      method="POST", headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    return _http_json(request, opener)


def execute_send(*, case_file: Path, text_file: Path, receipt_dir: Path, version: str,
                 media_file: Path | None = None, send: bool = False,
                 confirm_recipient_sha256: str | None = None, confirm_summary: str | None = None,
                 retry_unknown: bool = False, env: Mapping[str, str] | None = None,
                 opener: Callable[..., Any] = _NO_REDIRECT_OPENER.open,
                 now: datetime | None = None) -> dict[str, Any]:
    """Preview or send only a reviewed reply back to the allowlisted staff sender."""
    current = now or _utc_now()
    recipient, window_ends_at, case_id = _staff_case_route(case_file)
    text, text_sha256 = _read_reviewed_text(text_file)
    media, mime_type, media_sha256 = _media_details(media_file)
    window_value = window_ends_at.isoformat()
    preview = build_send_preview(recipient, text, text_sha256, media_file, media_sha256, window_value)
    preview["case_id"] = case_id
    preview["within_24h_window"] = current < window_ends_at
    if not send:
        return {"mode": "dry-run", "preview": preview}
    if current >= window_ends_at:
        raise WhatsAppSafetyError("the 24-hour window derived from the webhook timestamp has expired")
    if confirm_recipient_sha256 != preview["recipient_sha256"] or confirm_summary != preview["confirmation_summary"]:
        raise WhatsAppSafetyError("explicit recipient and preview-summary confirmation are required")
    environment = os.environ if env is None else env
    token = str(environment.get("WHATSAPP_ACCESS_TOKEN") or "")
    phone_number_id = str(environment.get("WHATSAPP_PHONE_NUMBER_ID") or "")
    if not token or not phone_number_id:
        raise WhatsAppSafetyError("WHATSAPP_ACCESS_TOKEN and WHATSAPP_PHONE_NUMBER_ID must be environment variables")
    if not re.fullmatch(r"\d+", phone_number_id):
        raise WhatsAppSafetyError("WHATSAPP_PHONE_NUMBER_ID has an unexpected format")
    key = _sha256("|".join((case_id, recipient, text_sha256, media_sha256 or "", window_value)))
    lock_path = _acquire_ledger_lock(receipt_dir)
    try:
        ledger_path = receipt_dir / "send-ledger.json"
        ledger = _load_ledger(ledger_path)
        record = ledger["records"].get(key)
        if record and record.get("status") == "sent":
            raise WhatsAppSafetyError("identical approved file was already sent")
        if record and record.get("status") in {"uploading_media", "sending"} and not retry_unknown:
            raise WhatsAppSafetyError("a previous send may still be in progress; inspect before --retry-unknown")
        if record and record.get("status") == "unknown" and not retry_unknown:
            raise WhatsAppSafetyError("previous delivery outcome is unknown; inspect Meta status, then use --retry-unknown")
        record = dict(record or {"created_at": _utc_now().isoformat(), "preview": preview, "status": "prepared"})
        ledger["records"][key] = record
        _replace_json(ledger_path, ledger)
        try:
            if media and not record.get("media_id"):
                record["status"] = "uploading_media"
                _replace_json(ledger_path, ledger)
                record["media_id"] = _upload_media(version, phone_number_id, token, media_file.name, mime_type or "image/jpeg", media, opener)
                record["status"] = "media_uploaded"
                _replace_json(ledger_path, ledger)
            record["status"] = "sending"
            _replace_json(ledger_path, ledger)
            response = _send_message(version, phone_number_id, token, recipient, text, record.get("media_id"), opener)
            message_id = str((response.get("messages") or [{}])[0].get("id") or "")
            if not message_id:
                raise DeliveryUnknown("Meta send response did not include a message id")
            record.update({"status": "sent", "sent_at": _utc_now().isoformat(), "outbound_message_id": message_id})
            _replace_json(ledger_path, ledger)
            return {"mode": "sent", "preview": preview, "receipt": {"status": "sent", "message_id": message_id}}
        except DeliveryUnknown:
            record["status"] = "unknown"
            record["updated_at"] = _utc_now().isoformat()
            _replace_json(ledger_path, ledger)
            raise
        except Exception:
            record["status"] = "failed_before_confirmed_send"
            record["updated_at"] = _utc_now().isoformat()
            _replace_json(ledger_path, ledger)
            raise
    finally:
        lock_path.unlink(missing_ok=True)


def _print_json(value: Mapping[str, Any]) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline-first WhatsApp Cloud API helper; no webhook server.")
    commands = parser.add_subparsers(dest="command", required=True)
    ingest = commands.add_parser("ingest", help="create one private case from a signature-verified webhook file")
    ingest.add_argument("--trusted-webhook", action="store_true", help="acknowledge prior signature verification")
    ingest.add_argument("--webhook", type=Path, required=True)
    ingest.add_argument("--cases-dir", type=Path, required=True)
    ingest.add_argument("--staff-forward", action="store_true", help="only accept an original sender in the staff allowlist")
    ingest.add_argument("--staff-allowlist-file", type=Path)
    download = commands.add_parser("download-image", help="download one private JPEG/PNG for an image case")
    download.add_argument("--case", dest="case_file", type=Path, required=True)
    download.add_argument("--media-dir", type=Path, required=True)
    download.add_argument("--api-version", required=True)
    send = commands.add_parser("send", help="preview a reviewed local text file; --send is required to transmit")
    send.add_argument("--case-file", type=Path, required=True, help="allowlisted staff-forward case")
    send.add_argument("--text-file", type=Path, required=True)
    send.add_argument("--media-file", type=Path)
    send.add_argument("--receipt-dir", type=Path, required=True)
    send.add_argument("--api-version", required=True)
    send.add_argument("--send", action="store_true")
    send.add_argument("--confirm-recipient-sha256")
    send.add_argument("--confirm-summary")
    send.add_argument("--retry-unknown", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "ingest":
            if not args.trusted_webhook:
                raise WhatsAppSafetyError("--trusted-webhook is required; this tool does not verify signatures")
            staff_allowlist = None
            if args.staff_forward:
                staff_allowlist = load_staff_allowlist(args.staff_allowlist_file)
                if not staff_allowlist:
                    raise WhatsAppSafetyError("staff-forward mode requires a non-empty local or environment allowlist")
            case = ingest_verified_webhook(args.webhook, args.cases_dir, staff_allowlist)
            _print_json({"status": "case-created", "case_file": case.name})
        elif args.command == "download-image":
            token = os.environ.get("WHATSAPP_ACCESS_TOKEN", "")
            if not token:
                raise WhatsAppSafetyError("WHATSAPP_ACCESS_TOKEN must be set in the environment")
            image = download_case_image(args.case_file, args.media_dir, args.api_version, token, require_staff_case=True)
            _print_json({"status": "image-downloaded", "filename": image.name})
        else:
            result = execute_send(case_file=args.case_file, text_file=args.text_file, receipt_dir=args.receipt_dir,
                                  version=args.api_version,
                                  media_file=args.media_file, send=args.send, confirm_recipient_sha256=args.confirm_recipient_sha256,
                                  confirm_summary=args.confirm_summary, retry_unknown=args.retry_unknown)
            _print_json(result)
    except (WhatsAppSafetyError, DeliveryUnknown) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

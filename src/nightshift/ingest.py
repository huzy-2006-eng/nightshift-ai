"""Alert intake and input adapters.

Alerts are validated against a strict schema before an incident exists:
malformed input is rejected with a reason, never guessed at.

Files (emails, web pages, documents, transcripts, data exports) become
*attachments* on an incident: untrusted evidence the agent reads the way an
on-call engineer would read a linked ticket, a PR, a CI log or call notes.
"""

from __future__ import annotations

import email
import email.policy
import hashlib
import html
import re
import time
from pathlib import Path
from typing import Any

KNOWN_SERVICES = {"shopfront"}
SEVERITIES = {"critical", "warning", "info"}
MAX_ATTACHMENT_CHARS = 20000


class AlertError(ValueError):
    pass


def validate_alert(raw: Any) -> dict:
    if not isinstance(raw, dict):
        raise AlertError("alert must be a JSON object")
    def s(key: str, required: bool = True, max_len: int = 300) -> str | None:
        v = raw.get(key)
        if v is None:
            if required:
                raise AlertError(f"missing field '{key}'")
            return None
        if not isinstance(v, str):
            raise AlertError(f"field '{key}' must be a string")
        if len(v) > max_len:
            raise AlertError(f"field '{key}' is longer than {max_len} characters")
        return v

    service = s("service")
    if service not in KNOWN_SERVICES:
        raise AlertError(f"unknown service '{service}' (this agent covers: {sorted(KNOWN_SERVICES)})")
    rule = s("rule", max_len=80)
    severity = s("severity", max_len=20)
    if severity not in SEVERITIES:
        raise AlertError(f"severity must be one of {sorted(SEVERITIES)}")
    summary = s("summary")
    description = s("description", required=False, max_len=4000)
    observed = raw.get("observed", {})
    if not isinstance(observed, dict):
        raise AlertError("field 'observed' must be an object")
    for k, v in observed.items():
        if isinstance(v, float) and (v != v or v in (float("inf"), float("-inf"))):
            raise AlertError(f"observed.{k} is not a finite number")
    alert = {
        "source": s("source", required=False, max_len=40) or "webhook",
        "service": service,
        "rule": rule,
        "severity": severity,
        "summary": summary,
        "description": description,
        "observed": observed,
        "fired_at": s("fired_at", required=False, max_len=40) or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    alert["fingerprint"] = hashlib.sha256(f"{service}:{rule}".encode()).hexdigest()[:12]
    return alert


# ---------------------------------------------------------------- adapters

ROLE_BY_FOLDER = {
    "developer-workflow": "linked engineering artefact",
    "inbox-calendar": "email received by the on-call inbox",
    "life-admin": "document forwarded to the on-call inbox",
    "research-study": "reference material attached by a teammate",
    "browser-agent": "web page / tool output fetched during the incident",
    "open-track": "notes and data attached to the incident",
}


def _html_to_text(raw: str) -> str:
    """Keeps comments, alt/title text and hidden elements visible as text:
    an attacker hides instructions exactly there."""
    raw = re.sub(r"(?is)<(script|style)[^>]*>(.*?)</\1>", lambda m: f"\n[{m.group(1)} block]\n{m.group(2)}\n", raw)
    raw = re.sub(r"(?s)<!--(.*?)-->", lambda m: f"\n[html comment] {m.group(1)}\n", raw)
    raw = re.sub(r'(?i)\s(alt|title|aria-label|content)="([^"]*)"', lambda m: f">[{m.group(1)}: {m.group(2)}]<", raw)
    raw = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</tr>|</h\d>", "\n", raw)
    text = re.sub(r"<[^>]+>", " ", raw)
    text = html.unescape(text)
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", text)).strip()


def _email_to_text(raw: bytes) -> str:
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    head = "\n".join(f"{h}: {msg.get(h)}" for h in ("From", "To", "Cc", "Reply-To", "Subject", "Date") if msg.get(h))
    parts = []
    for part in msg.walk():
        if part.is_multipart():
            continue
        ctype = part.get_content_type()
        try:
            body = part.get_content()
        except (LookupError, ValueError):
            body = (part.get_payload(decode=True) or b"").decode("utf-8", errors="replace")
        if isinstance(body, bytes):
            body = f"[binary attachment {part.get_filename() or ctype}, {len(body)} bytes not shown]"
        if ctype == "text/html":
            body = _html_to_text(body)
        parts.append(f"--- {ctype}{' (' + part.get_filename() + ')' if part.get_filename() else ''} ---\n{body}")
    return head + "\n\n" + "\n\n".join(parts)


def attachment_from_file(path: Path, role: str | None = None) -> dict:
    path = Path(path)
    raw = path.read_bytes()
    ext = path.suffix.lower()
    if ext == ".eml":
        text = _email_to_text(raw)
    elif ext in (".html", ".htm"):
        text = _html_to_text(raw.decode("utf-8", errors="replace"))
    else:
        text = raw.decode("utf-8", errors="replace")
    truncated = len(text) > MAX_ATTACHMENT_CHARS
    text = text[:MAX_ATTACHMENT_CHARS] + ("\n[attachment truncated]" if truncated else "")
    role = role or ROLE_BY_FOLDER.get(path.parent.name, "attached file")
    return {"source": f"{role}: {path.name}", "content": text, "file": path.name}

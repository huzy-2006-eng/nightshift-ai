"""Phone pager (opt-in): push the moments that need a human to the on-call
person's phone through ntfy (https://ntfy.sh, free, no account; or a
self-hosted ntfy server).

Off by default. It turns on only when the person sets NIGHTSHIFT_PAGER_URL to
a topic they created themselves, e.g. https://ntfy.sh/nightshift-<random>.
Install the ntfy app on the phone and subscribe to the same topic.

What pages, and why only these: the states where Nightshift has stopped and a
human is needed (an approval request, an escalation, the kill switch) plus an
approval expiring unanswered. Fixes that worked do not page: nobody should be
woken up for good news.

Safety:
  * The pager is not an agent tool. The model cannot page, choose the
    destination or write the message; code builds every page from structured
    incident fields, and anything model-written is passed through the same
    outbound redaction as status updates (secrets, canaries and quoted hostile
    text removed) and cut short.
  * The destination comes only from the environment. The topic name works like
    a password, so the trace records the host, never the full URL.
  * At most NIGHTSHIFT_PAGER_MAX_PER_HOUR pages (default 20), so a flapping
    service cannot flood a phone. Suppressed pages are recorded in the trace.
  * A page that hits a rate limit (HTTP 429), a server error or a network error
    is retried after 3, 10 and 30 seconds (or the server's Retry-After, capped at
    30 s). On shutdown, pages still in flight get 10 s, then are recorded as failed.
  * Paging never blocks or breaks incident handling: a failed page is recorded
    and the incident carries on. The kill switch does not cancel a page that is
    already on its way (the human should still hear that the agent stopped).
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from typing import Any, Callable
from urllib.parse import urlparse

import httpx

PRIORITY = {"urgent": "5", "high": "4", "default": "3", "low": "2"}


def check_url(url: str) -> str | None:
    """Returns an error message, or None if the URL is usable."""
    u = urlparse(url)
    if u.scheme == "https" and u.hostname and u.path.strip("/"):
        return None
    if u.scheme == "http" and u.hostname in ("localhost", "127.0.0.1") and u.path.strip("/"):
        return None
    return "NIGHTSHIFT_PAGER_URL must be https://<ntfy server>/<your topic> (http only for localhost)"


def _ascii(text: str, limit: int) -> str:
    # ntfy reads the title from an HTTP header, which must be plain ASCII
    return text.encode("ascii", "replace").decode()[:limit]


class Pager:
    def __init__(
        self,
        url: str,
        token: str = "",
        dashboard_url: str = "",
        max_per_hour: int = 20,
        emit: Callable[..., Any] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.url = url.strip()
        self.error = check_url(self.url) if self.url else None
        self.enabled = bool(self.url) and self.error is None
        self.host = urlparse(self.url).hostname or "" if self.url else ""
        self.token = token
        self.dashboard_url = dashboard_url
        self.max_per_hour = max_per_hour
        self.emit = emit or (lambda *a, **k: None)
        self._sent: deque[float] = deque()
        self._tasks: set[asyncio.Task] = set()
        self._transport = transport
        # rate-limited (429), server error or network error: try again after these waits
        self.retry_delays = [3.0, 10.0, 30.0]

    def describe(self) -> dict:
        return {"enabled": self.enabled, "host": self.host if self.enabled else None, "error": self.error}

    # ------------------------------------------------------------------ send
    def notify(self, incident_id: str | None, title: str, body: str, priority: str = "high", tags: str = "rotating_light") -> None:
        """Fire and forget from sync code. Safe to call with no event loop."""
        if not self.enabled:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        task = loop.create_task(self.send(incident_id, title, body, priority, tags))
        self._tasks.add(task)

        def done(t: asyncio.Task) -> None:
            self._tasks.discard(t)
            if t.cancelled():
                self.emit(incident_id, "pager", "page_failed", f"Page NOT sent (Nightshift shut down while it was retrying): {title}", {"title": title, "error": "shutdown"})
            elif t.exception() is not None:  # never lose a page silently
                self.emit(incident_id, "pager", "page_failed", f"Page FAILED to on-call phone: internal error {type(t.exception()).__name__}: {title}", {"title": title, "error": repr(t.exception())})

        task.add_done_callback(done)

    async def send(self, incident_id: str | None, title: str, body: str, priority: str = "high", tags: str = "rotating_light") -> dict:
        if not self.enabled:
            return {"status": "disabled", "error": self.error}
        now = time.time()
        while self._sent and now - self._sent[0] > 3600:
            self._sent.popleft()
        if len(self._sent) >= self.max_per_hour:
            self.emit(incident_id, "pager", "page_suppressed", f"Page not sent (limit of {self.max_per_hour} per hour reached): {title}", {"title": title, "limit": self.max_per_hour})
            return {"status": "suppressed"}
        self._sent.append(now)
        headers = {"Title": _ascii(title, 120), "Priority": PRIORITY.get(priority, "4"), "Tags": tags}
        if self.dashboard_url:
            headers["Click"] = self.dashboard_url
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        status, err, attempts = None, None, 0
        async with httpx.AsyncClient(timeout=httpx.Timeout(8.0, connect=4.0), transport=self._transport) as c:
            for attempts, delay in enumerate(self.retry_delays + [None], 1):
                try:
                    # hard cap per attempt: httpx's timeouts are per phase, and a stalled
                    # proxy tunnel must not leave a page hanging with nothing in the trace
                    r = await asyncio.wait_for(c.post(self.url, content=body.encode("utf-8"), headers=headers), 15)
                    status, err = r.status_code, None
                    if status < 300 or (status < 500 and status != 429):
                        break  # sent, or a mistake retrying will not fix (wrong topic, bad token)
                    wait = r.headers.get("Retry-After", "")
                    if wait.isdigit():
                        delay = min(float(wait), 30.0) if delay is not None else None
                except (httpx.HTTPError, asyncio.TimeoutError, OSError, ValueError) as e:
                    status, err = None, type(e).__name__
                if delay is None:
                    break
                await asyncio.sleep(delay)
        ok = status is not None and status < 300
        why = f"HTTP {status}" if status else err
        self.emit(incident_id, "pager", "page_sent" if ok else "page_failed",
                  f"{'Paged' if ok else 'Page FAILED to'} on-call phone via {self.host}: {title}"
                  + ("" if ok else f" ({why}, {attempts} attempt(s))") + (f" (after {attempts} attempts)" if ok and attempts > 1 else ""),
                  {"title": title, "body": body, "priority": priority, "host": self.host, "http_status": status, "error": err, "attempts": attempts})
        return {"status": "sent" if ok else "failed", "http_status": status, "attempts": attempts}

    async def drain(self, timeout: float | None = None) -> None:
        """Wait for pages in flight. On shutdown pass a timeout: a page still
        retrying must not keep the old process alive (and writing to the same
        trace files) after a new one has started."""
        tasks = list(self._tasks)
        if not tasks:
            return
        done, pending = await asyncio.wait(tasks, timeout=timeout)
        for t in pending:
            t.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

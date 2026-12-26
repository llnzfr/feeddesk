"""HTTP fetching with conditional requests and feed autodiscovery."""

from __future__ import annotations

import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urljoin

from . import __version__

USER_AGENT = f"feeddesk/{__version__} (local feed reader; +https://github.com/llnzfr/feeddesk)"
MAX_BYTES = 5 * 1024 * 1024


@dataclass
class FetchResult:
    status: int
    body: bytes = b""
    etag: str = ""
    last_modified: str = ""
    error: str = ""


class _LinkFinder(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[tuple[str, str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "link":
            return
        attr = {k.lower(): (v or "") for k, v in attrs}
        rel = attr.get("rel", "").lower().split()
        if "alternate" in rel and attr.get("href"):
            self.links.append((attr.get("title", ""), attr.get("type", ""), attr["href"]))


def discover_feeds(html_text: str, base_url: str = "") -> list[str]:
    """Return feed URLs advertised in an HTML page with <link rel="alternate">."""
    finder = _LinkFinder()
    try:
        finder.feed(html_text)
    except Exception:
        pass
    found: list[str] = []
    for _title, kind, href in finder.links:
        if kind and not any(
            k in kind.lower()
            for k in ("rss", "atom", "json", "xml", "feed")
        ):
            continue
        url = urljoin(base_url, href) if base_url else href
        if url not in found:
            found.append(url)
    return found


def fetch(
    url: str,
    *,
    etag: str = "",
    last_modified: str = "",
    timeout: float = 20.0,
    max_bytes: int = MAX_BYTES,
) -> FetchResult:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/rss+xml, application/atom+xml, application/feed+json, application/json, application/xml, text/xml, text/html;q=0.8, */*;q=0.5",
    }
    if etag:
        headers["If-None-Match"] = etag
    if last_modified:
        headers["If-Modified-Since"] = last_modified
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read(max_bytes + 1)
            if len(body) > max_bytes:
                return FetchResult(status=0, error=f"document larger than {max_bytes} bytes")
            return FetchResult(
                status=getattr(response, "status", 200),
                body=body,
                etag=response.headers.get("ETag", ""),
                last_modified=response.headers.get("Last-Modified", ""),
            )
    except urllib.error.HTTPError as exc:
        if exc.code == 304:
            return FetchResult(
                status=304,
                etag=etag,
                last_modified=last_modified,
            )
        return FetchResult(status=exc.code, error=f"HTTP {exc.code}: {exc.reason}")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        return FetchResult(status=0, error=f"network error: {reason}")


def looks_like_html(body: bytes) -> bool:
    head = body[:512].lstrip().lower()
    return head.startswith(b"<!doctype html") or b"<html" in head


_ANY_URL = re.compile(r"https?://[^\s<>\"']+")

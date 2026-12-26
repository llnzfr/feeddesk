"""OPML import and export."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape


def export_opml(feeds, title: str = "feeddesk subscriptions") -> str:
    """Build an OPML 2.0 document for an iterable of feed rows."""
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<opml version="2.0">',
        "  <head>",
        f"    <title>{escape(title)}</title>",
        f'    <dateCreated>{escape(__import__("datetime").datetime.now(__import__("datetime").timezone.utc).strftime("%a, %d %b %Y %H:%M:%S %z"))}</dateCreated>',
        "  </head>",
        "  <body>",
    ]
    for feed in feeds:
        text = escape(str(feed["title"] or feed["url"]))
        xml_url = escape(str(feed["url"]), {'"': "&quot;"})
        html_url = escape(str(feed["site_url"] or ""), {'"': "&quot;"})
        lines.append(
            f'    <outline text="{escape(text, {chr(34): "&quot;"})}" title="{escape(text, {chr(34): "&quot;"})}" '
            f'type="rss" xmlUrl="{xml_url}" htmlUrl="{html_url}"/>'
        )
    lines += ["  </body>", "</opml>", ""]
    return "\n".join(lines)


def parse_opml(text: str) -> list[tuple[str, str]]:
    """Return (title, xml_url) pairs from an OPML document."""
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ValueError(f"not valid OPML: {exc}") from exc
    found: list[tuple[str, str]] = []
    seen: set[str] = set()
    for outline in root.iter():
        if outline.tag.lower() != "outline":
            continue
        url = (outline.get("xmlUrl") or outline.get("xmlurl") or "").strip()
        if not url or url in seen:
            continue
        seen.add(url)
        title = (outline.get("title") or outline.get("text") or "").strip()
        found.append((title, url))
    return found

"""Parsers for RSS 2.0, Atom 1.0 and JSON Feed 1.1. Standard library only."""

from __future__ import annotations

import email.utils
import html
import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone

_NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "content": "http://purl.org/rss/1.0/modules/content/",
    "dc": "http://purl.org/dc/elements/1.1/",
    "media": "http://search.yahoo.com/mrss/",
}

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


class FeedError(ValueError):
    """Raised when a document is not a feed feeddesk can parse."""


@dataclass
class ParsedEntry:
    guid: str
    url: str = ""
    title: str = ""
    author: str = ""
    summary: str = ""
    content: str = ""
    published: str = ""


@dataclass
class ParsedFeed:
    title: str = ""
    site_url: str = ""
    kind: str = ""
    entries: list[ParsedEntry] = field(default_factory=list)


def strip_html(text: str) -> str:
    text = _TAG_RE.sub(" ", text or "")
    text = html.unescape(text)
    return _WS_RE.sub(" ", text).strip()


def normalize_date(value: str) -> str:
    """Return an ISO-8601 UTC timestamp, or the original text if unknown."""
    value = (value or "").strip()
    if not value:
        return ""
    try:
        parsed = email.utils.parsedate_to_datetime(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError, IndexError):
        pass
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return value


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _find_text(elem: ET.Element, *names: str) -> str:
    wanted = set(names)
    for child in elem:
        if _local(child.tag) in wanted:
            if child.text:
                return child.text.strip()
    return ""


def _load_xml(text: str) -> ET.Element:
    try:
        return ET.fromstring(text)
    except ET.ParseError as exc:
        raise FeedError(f"not valid XML: {exc}") from exc


def parse_rss(root: ET.Element) -> ParsedFeed:
    channel = root.find("channel")
    if channel is None:
        raise FeedError("RSS document has no <channel>")
    feed = ParsedFeed(kind="rss", title=_find_text(channel, "title"))
    feed.site_url = _find_text(channel, "link")
    for item in channel.findall("item"):
        title = _find_text(item, "title")
        link = _find_text(item, "link")
        guid = _find_text(item, "guid") or link or title
        body = _find_text(item, "encoded") or _find_text(item, "description")
        summary = _find_text(item, "description") or strip_html(body)
        author = _find_text(item, "creator") or _find_text(item, "author")
        published = normalize_date(
            _find_text(item, "pubDate") or _find_text(item, "date")
        )
        feed.entries.append(
            ParsedEntry(
                guid=guid,
                url=link,
                title=strip_html(title),
                author=strip_html(author),
                summary=strip_html(summary)[:2000],
                content=body,
                published=published,
            )
        )
    return feed


def parse_atom(root: ET.Element) -> ParsedFeed:
    feed = ParsedFeed(kind="atom")
    feed.title = _find_text(root, "title")
    for link in root.findall("atom:link", _NS):
        if link.get("rel", "alternate") == "alternate":
            feed.site_url = link.get("href", "")
            break
    for entry in root.findall("atom:entry", _NS):
        link = ""
        for candidate in entry.findall("atom:link", _NS):
            if candidate.get("rel", "alternate") == "alternate":
                link = candidate.get("href", "")
                break
        title = _find_text(entry, "title")
        guid = _find_text(entry, "id") or link or title
        author = ""
        author_elem = entry.find("atom:author", _NS)
        if author_elem is not None:
            author = _find_text(author_elem, "name")
        content = _find_text(entry, "content")
        summary = _find_text(entry, "summary")
        published = normalize_date(
            _find_text(entry, "published") or _find_text(entry, "updated")
        )
        feed.entries.append(
            ParsedEntry(
                guid=guid,
                url=link,
                title=strip_html(title),
                author=strip_html(author),
                summary=strip_html(summary or content)[:2000],
                content=content,
                published=published,
            )
        )
    return feed


def parse_json_feed(text: str) -> ParsedFeed:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise FeedError(f"not valid JSON: {exc}") from exc
    if not isinstance(data, dict) or "items" not in data:
        raise FeedError("JSON document is not a JSON Feed")
    feed = ParsedFeed(kind="json", title=str(data.get("title") or ""))
    feed.site_url = str(data.get("home_page_url") or "")
    for item in data.get("items") or []:
        if not isinstance(item, dict):
            continue
        authors = item.get("authors") or []
        author = ""
        if authors and isinstance(authors[0], dict):
            author = str(authors[0].get("name") or "")
        content = str(item.get("content_html") or item.get("content_text") or "")
        summary = str(item.get("summary") or strip_html(content))
        published = normalize_date(
            str(item.get("date_published") or item.get("date_modified") or "")
        )
        feed.entries.append(
            ParsedEntry(
                guid=str(item.get("id") or item.get("url") or item.get("title") or ""),
                url=str(item.get("url") or ""),
                title=strip_html(str(item.get("title") or "")),
                author=strip_html(author),
                summary=strip_html(summary)[:2000],
                content=content,
                published=published,
            )
        )
    return feed


def parse_feed(data: bytes | str, url: str = "") -> ParsedFeed:
    """Parse RSS, Atom or JSON Feed bytes into a ParsedFeed."""
    if isinstance(data, bytes):
        text = data.decode("utf-8", errors="replace")
    else:
        text = data
    text = text.lstrip("\ufeff \t\r\n")
    if not text:
        raise FeedError("empty document")
    if text[0] in "{[":
        feed = parse_json_feed(text)
    else:
        root = _load_xml(text)
        name = _local(root.tag).lower()
        if name == "rss" or root.find("channel") is not None:
            feed = parse_rss(root)
        elif name == "feed":
            feed = parse_atom(root)
        elif name == "rdf":
            feed = parse_rss_rdf(root)
        else:
            raise FeedError(f"unknown feed format <{name}>")
    if not feed.entries and not feed.title:
        raise FeedError("feed has no title and no entries")
    return feed


def parse_rss_rdf(root: ET.Element) -> ParsedFeed:
    """RSS 1.0 (RDF) is close enough to RSS 2.0 for our purposes."""
    feed = ParsedFeed(kind="rss", title=_find_text(root, "title"))
    channel = root.find("channel")
    if channel is not None:
        feed.title = feed.title or _find_text(channel, "title")
        feed.site_url = _find_text(channel, "link")
    for item in root:
        if _local(item.tag) != "item":
            continue
        title = _find_text(item, "title")
        link = _find_text(item, "link")
        body = _find_text(item, "description")
        feed.entries.append(
            ParsedEntry(
                guid=_find_text(item, "guid") or link or title,
                url=link,
                title=strip_html(title),
                author=strip_html(_find_text(item, "creator")),
                summary=strip_html(body)[:2000],
                content=body,
                published=normalize_date(_find_text(item, "date")),
            )
        )
    return feed

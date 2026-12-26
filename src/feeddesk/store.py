"""High-level operations: feeds, entries, search, digest, refresh."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

from . import fetch as net
from .db import ReaderDB
from .feeds import FeedError, ParsedFeed, parse_feed

DEFAULT_LIMIT = 20


def utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def add_feed(db: ReaderDB, url: str, title: str = "") -> tuple[int, bool]:
    """Register a feed URL. Returns (feed_id, created)."""
    row = db.conn.execute("SELECT id FROM feeds WHERE url = ?", (url,)).fetchone()
    if row is not None:
        if title:
            db.conn.execute("UPDATE feeds SET title = ? WHERE id = ?", (title, row["id"]))
            db.conn.commit()
        return int(row["id"]), False
    cur = db.conn.execute(
        "INSERT INTO feeds(url, title, created_at) VALUES (?, ?, ?)",
        (url, title or url, utcnow()),
    )
    db.conn.commit()
    return int(cur.lastrowid), True


def get_feed(db: ReaderDB, feed_id: int):
    return db.conn.execute("SELECT * FROM feeds WHERE id = ?", (feed_id,)).fetchone()


def list_feeds(db: ReaderDB):
    return db.conn.execute(
        "SELECT f.*, (SELECT COUNT(*) FROM entries e WHERE e.feed_id = f.id) AS entry_count,"
        " (SELECT COUNT(*) FROM entries e WHERE e.feed_id = f.id AND e.read = 0) AS unread_count"
        " FROM feeds f ORDER BY f.title COLLATE NOCASE, f.id"
    ).fetchall()


def store_entries(db: ReaderDB, feed_id: int, parsed: ParsedFeed) -> int:
    """Insert entries that are new for this feed. Returns the count of new entries."""
    now = utcnow()
    new = 0
    for entry in parsed.entries:
        guid = (entry.guid or entry.url or entry.title or "").strip() or "untitled"
        cur = db.conn.execute(
            "INSERT OR IGNORE INTO entries"
            "(feed_id, guid, url, title, author, summary, content, published, fetched_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                feed_id,
                guid,
                entry.url,
                entry.title,
                entry.author,
                entry.summary,
                entry.content,
                entry.published,
                now,
            ),
        )
        new += cur.rowcount
    feed = get_feed(db, feed_id)
    title = parsed.title or feed["title"]
    if feed["title"] in ("", feed["url"]) and parsed.title:
        title = parsed.title
    db.conn.execute(
        "UPDATE feeds SET title = ?, site_url = CASE WHEN ? != '' THEN ? ELSE site_url END,"
        " kind = CASE WHEN ? != '' THEN ? ELSE kind END WHERE id = ?",
        (title, parsed.site_url, parsed.site_url, parsed.kind, parsed.kind, feed_id),
    )
    db.conn.commit()
    return new


def refresh_feed(db: ReaderDB, feed, fetcher=net.fetch) -> dict:
    """Fetch one feed and store new entries. Never raises on network errors."""
    result = fetcher(
        feed["url"],
        etag=feed["etag"],
        last_modified=feed["last_modified"],
    )
    report = {
        "feed_id": int(feed["id"]),
        "url": feed["url"],
        "title": feed["title"],
        "status": "",
        "new_entries": 0,
        "error": "",
    }
    now = utcnow()
    if result.status == 304:
        db.conn.execute(
            "UPDATE feeds SET last_fetched = ?, last_status = 'not-modified', last_error = '' WHERE id = ?",
            (now, feed["id"]),
        )
        db.conn.commit()
        report["status"] = "not-modified"
        return report
    if result.error or result.status == 0:
        message = result.error or f"HTTP {result.status}"
        db.conn.execute(
            "UPDATE feeds SET last_fetched = ?, last_status = 'error', last_error = ? WHERE id = ?",
            (now, message, feed["id"]),
        )
        db.conn.commit()
        report["status"] = "error"
        report["error"] = message
        return report
    try:
        parsed = parse_feed(result.body, feed["url"])
    except FeedError as exc:
        message = str(exc)
        db.conn.execute(
            "UPDATE feeds SET last_fetched = ?, last_status = 'error', last_error = ? WHERE id = ?",
            (now, message, feed["id"]),
        )
        db.conn.commit()
        report["status"] = "error"
        report["error"] = message
        return report
    report["new_entries"] = store_entries(db, feed["id"], parsed)
    db.conn.execute(
        "UPDATE feeds SET etag = ?, last_modified = ?, last_fetched = ?,"
        " last_status = 'ok', last_error = ? WHERE id = ?",
        (result.etag or feed["etag"], result.last_modified or feed["last_modified"], now, "", feed["id"]),
    )
    db.conn.commit()
    report["status"] = "ok"
    report["title"] = get_feed(db, feed["id"])["title"]
    return report


def refresh_all(db: ReaderDB, feed_id: int | None = None, fetcher=net.fetch) -> list[dict]:
    if feed_id is not None:
        feed = get_feed(db, feed_id)
        if feed is None:
            raise LookupError(f"no feed with id {feed_id}")
        feeds = [feed]
    else:
        feeds = db.conn.execute("SELECT * FROM feeds ORDER BY id").fetchall()
    return [refresh_feed(db, feed, fetcher=fetcher) for feed in feeds]


_ENTRY_COLUMNS = (
    "SELECT e.id, e.feed_id, e.guid, e.url, e.title, e.author, e.summary,"
    " e.content, e.published, e.fetched_at, e.read, e.starred,"
    " COALESCE(f.title, '') AS feed_title, COALESCE(f.site_url, '') AS feed_site"
    " FROM entries e LEFT JOIN feeds f ON f.id = e.feed_id"
)


def list_entries(
    db: ReaderDB,
    *,
    unread: bool = False,
    starred: bool = False,
    feed_id: int | None = None,
    limit: int = DEFAULT_LIMIT,
):
    sql = _ENTRY_COLUMNS + " WHERE 1=1"
    params: list = []
    if unread:
        sql += " AND e.read = 0"
    if starred:
        sql += " AND e.starred = 1"
    if feed_id is not None:
        sql += " AND e.feed_id = ?"
        params.append(feed_id)
    sql += " ORDER BY COALESCE(NULLIF(e.published, ''), '0000') DESC, e.id DESC LIMIT ?"
    params.append(max(1, int(limit)))
    return db.conn.execute(sql, params).fetchall()


def _like_search(db: ReaderDB, query: str, limit: int):
    terms = [t for t in query.split() if t]
    if not terms:
        return []
    sql = _ENTRY_COLUMNS + " WHERE 1=1"
    params: list = []
    for term in terms:
        esc = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        sql += " AND (e.title LIKE ? ESCAPE '\\' OR e.summary LIKE ? ESCAPE '\\' OR e.content LIKE ? ESCAPE '\\')"
        params += [f"%{esc}%"] * 3
    sql += " ORDER BY COALESCE(NULLIF(e.published, ''), '0000') DESC, e.id DESC LIMIT ?"
    params.append(max(1, int(limit)))
    return db.conn.execute(sql, params).fetchall()


def search_entries(db: ReaderDB, query: str, limit: int = DEFAULT_LIMIT):
    """Full-text search when FTS5 is available, word match with LIKE otherwise."""
    query = (query or "").strip()
    if not query:
        return []
    if db.fts:
        terms = [t.replace('"', " ").strip() for t in query.split()]
        match = " ".join(f'"{t}"' for t in terms if t)
        if match:
            try:
                return db.conn.execute(
                    _ENTRY_COLUMNS.replace("FROM entries e", "FROM entries_fts JOIN entries e ON e.id = entries_fts.rowid")
                    + " WHERE entries_fts MATCH ? ORDER BY bm25(entries_fts), e.id DESC LIMIT ?",
                    (match, max(1, int(limit))),
                ).fetchall()
            except sqlite3.OperationalError:
                pass
    return _like_search(db, query, limit)


def get_entry(db: ReaderDB, entry_id: int):
    return db.conn.execute(_ENTRY_COLUMNS + " WHERE e.id = ?", (entry_id,)).fetchone()


def set_read(db: ReaderDB, entry_id: int, read: bool = True) -> bool:
    cur = db.conn.execute(
        "UPDATE entries SET read = ? WHERE id = ?", (1 if read else 0, entry_id)
    )
    db.conn.commit()
    return cur.rowcount > 0


def set_star(db: ReaderDB, entry_id: int, starred: bool = True) -> bool:
    cur = db.conn.execute(
        "UPDATE entries SET starred = ? WHERE id = ?", (1 if starred else 0, entry_id)
    )
    db.conn.commit()
    return cur.rowcount > 0


def digest(db: ReaderDB, hours: int = 24, limit: int = 50, now: datetime | None = None):
    """Unread entries fetched in the last `hours` hours."""
    now = now or datetime.now(timezone.utc)
    cutoff = (now - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return db.conn.execute(
        _ENTRY_COLUMNS + " WHERE e.read = 0 AND e.fetched_at >= ?"
        " ORDER BY COALESCE(NULLIF(e.published, ''), '0000') DESC, e.id DESC LIMIT ?",
        (cutoff, max(1, int(limit))),
    ).fetchall()


def stats(db: ReaderDB) -> dict:
    def one(sql: str, *params) -> int:
        return int(db.conn.execute(sql, params).fetchone()[0])

    return {
        "feeds": one("SELECT COUNT(*) FROM feeds"),
        "entries": one("SELECT COUNT(*) FROM entries"),
        "unread": one("SELECT COUNT(*) FROM entries WHERE read = 0"),
        "starred": one("SELECT COUNT(*) FROM entries WHERE starred = 1"),
        "fts": bool(db.fts),
    }

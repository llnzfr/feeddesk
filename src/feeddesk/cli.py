"""Command line interface for feeddesk."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import WATERMARK, __version__
from . import fetch as net
from . import opml as opml_mod
from . import store
from .db import ReaderDB
from .feeds import strip_html


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="feeddesk",
        description="Local-first RSS, Atom and JSON Feed reader with SQLite full-text search.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"feeddesk {__version__} ({WATERMARK})",
    )
    parser.add_argument(
        "--db", default="feeddesk.db", help="SQLite database file (default: feeddesk.db)"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="create the database")

    add = sub.add_parser("add", help="add a feed URL")
    add.add_argument("url")
    add.add_argument("--title", default="")
    add.add_argument(
        "--discover",
        action="store_true",
        help="treat URL as an HTML page and add the feeds it advertises",
    )

    imp = sub.add_parser("import", help="import subscriptions from an OPML file")
    imp.add_argument("file")

    ref = sub.add_parser("refresh", help="fetch feeds and store new entries")
    ref.add_argument("--feed", type=int, default=None)
    ref.add_argument("--format", choices=["text", "json"], default="text")

    ls = sub.add_parser("list", help="list entries")
    ls.add_argument("--unread", action="store_true")
    ls.add_argument("--starred", action="store_true")
    ls.add_argument("--feed", type=int, default=None)
    ls.add_argument("--limit", type=int, default=store.DEFAULT_LIMIT)
    ls.add_argument("--format", choices=["text", "json"], default="text")

    se = sub.add_parser("search", help="full-text search entries")
    se.add_argument("query", nargs="+")
    se.add_argument("--limit", type=int, default=store.DEFAULT_LIMIT)
    se.add_argument("--format", choices=["text", "json"], default="text")

    rd = sub.add_parser("read", help="print one entry and mark it read")
    rd.add_argument("id", type=int)
    rd.add_argument("--no-mark", action="store_true")
    rd.add_argument("--format", choices=["text", "json"], default="text")

    st = sub.add_parser("star", help="star or unstar an entry")
    st.add_argument("id", type=int)
    st.add_argument("--off", action="store_true")

    dg = sub.add_parser("digest", help="unread entries fetched in the last hours")
    dg.add_argument("--hours", type=int, default=24)
    dg.add_argument("--limit", type=int, default=50)
    dg.add_argument("--format", choices=["text", "json"], default="text")

    ex = sub.add_parser("export", help="export subscriptions as OPML")
    ex.add_argument("file")

    sv = sub.add_parser("serve", help="serve a small local web view")
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=8765)

    s = sub.add_parser("stats", help="show database statistics")
    s.add_argument("--format", choices=["text", "json"], default="text")
    return parser


def _brief(row) -> dict:
    return {
        "id": int(row["id"]),
        "feed_id": int(row["feed_id"]),
        "feed": row["feed_title"],
        "title": row["title"],
        "url": row["url"],
        "author": row["author"],
        "published": row["published"],
        "read": bool(row["read"]),
        "starred": bool(row["starred"]),
        "summary": row["summary"],
    }


def _full(row) -> dict:
    data = _brief(row)
    data["content"] = row["content"]
    data["guid"] = row["guid"]
    data["fetched_at"] = row["fetched_at"]
    return data


def _print_entries(rows, command: str, fmt: str) -> None:
    if fmt == "json":
        print(json.dumps({"ok": True, "command": command, "count": len(rows), "entries": [_brief(r) for r in rows]}, ensure_ascii=False, indent=2))
        return
    if not rows:
        print("no entries")
        print(f"— {WATERMARK}")
        return
    for row in rows:
        mark = "*" if row["starred"] else (" " if row["read"] else "+")
        date = (row["published"] or row["fetched_at"])[:10]
        feed = (row["feed_title"] or "")[:18]
        title = (row["title"] or "(untitled)").replace("\n", " ")
        print(f"{mark} {int(row['id']):>4}  {date:10}  {feed:18}  {title}")
    print("  (+ unread, * starred)")
    print(f"— {WATERMARK}")


def _init_db(args) -> ReaderDB:
    return ReaderDB(args.db)


def cmd_add(args) -> int:
    with _init_db(args) as db:
        urls: list[tuple[str, str]] = []
        if args.discover:
            result = net.fetch(args.url)
            if result.error:
                print(f"error: {result.error}", file=sys.stderr)
                return 1
            found = net.discover_feeds(result.body.decode("utf-8", errors="replace"), args.url)
            if not found:
                print("error: no feeds advertised in that page", file=sys.stderr)
                return 1
            urls = [("", url) for url in found]
        else:
            urls = [(args.title, args.url)]
        for title, url in urls:
            feed_id, created = store.add_feed(db, url, title)
            state = "added" if created else "already present"
            print(f"feed #{feed_id} {state}: {url}")
        print(f"— {WATERMARK}")
    return 0


def cmd_import(args) -> int:
    path = Path(args.file)
    if not path.is_file():
        print(f"error: no such file: {path}", file=sys.stderr)
        return 1
    try:
        entries = opml_mod.parse_opml(path.read_text(encoding="utf-8", errors="replace"))
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    added = 0
    with _init_db(args) as db:
        for title, url in entries:
            _feed_id, created = store.add_feed(db, url, title)
            added += 1 if created else 0
    print(f"imported {len(entries)} feeds from {path} ({added} new)")
    print(f"— {WATERMARK}")
    return 0


def cmd_refresh(args) -> int:
    with _init_db(args) as db:
        try:
            reports = store.refresh_all(db, feed_id=args.feed, fetcher=net.fetch)
        except LookupError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
    if args.format == "json":
        print(json.dumps({"ok": True, "command": "refresh", "feeds": reports}, ensure_ascii=False, indent=2))
        return 0
    if not reports:
        print("no feeds yet")
        print(f"— {WATERMARK}")
        return 0
    for rep in reports:
        if rep["status"] == "ok":
            print(f"[ok] {rep['title']}: {rep['new_entries']} new")
        elif rep["status"] == "not-modified":
            print(f"[not-modified] {rep['title']}")
        else:
            print(f"[error] {rep['url']}: {rep['error']}")
    total = sum(rep["new_entries"] for rep in reports)
    print(f"refreshed {len(reports)} feeds, {total} new entries")
    print(f"— {WATERMARK}")
    return 0


def cmd_list(args) -> int:
    with _init_db(args) as db:
        rows = store.list_entries(
            db,
            unread=args.unread,
            starred=args.starred,
            feed_id=args.feed,
            limit=args.limit,
        )
    _print_entries(rows, "list", args.format)
    return 0


def cmd_search(args) -> int:
    query = " ".join(args.query)
    with _init_db(args) as db:
        rows = store.search_entries(db, query, limit=args.limit)
    _print_entries(rows, "search", args.format)
    return 0


def cmd_read(args) -> int:
    with _init_db(args) as db:
        row = store.get_entry(db, args.id)
        if row is None:
            message = f"no entry with id {args.id}"
            if args.format == "json":
                print(json.dumps({"ok": False, "command": "read", "error": message}, ensure_ascii=False))
            else:
                print(f"error: {message}", file=sys.stderr)
            return 1
        if not args.no_mark:
            store.set_read(db, args.id, True)
        data = _full(row)
    if args.format == "json":
        print(json.dumps({"ok": True, "command": "read", "entry": data}, ensure_ascii=False, indent=2))
        return 0
    print(data["title"] or "(untitled)")
    meta = [part for part in (data["feed"], data["published"], data["author"]) if part]
    if meta:
        print(" · ".join(meta))
    if data["url"]:
        print(data["url"])
    print()
    body = strip_html(data["content"] or data["summary"])
    print(body if body else "(no content)")
    print(f"— {WATERMARK}")
    return 0


def cmd_star(args) -> int:
    with _init_db(args) as db:
        ok = store.set_star(db, args.id, not args.off)
    if not ok:
        print(f"error: no entry with id {args.id}", file=sys.stderr)
        return 1
    print(f"entry #{args.id} {'unstarred' if args.off else 'starred'}")
    print(f"— {WATERMARK}")
    return 0


def cmd_digest(args) -> int:
    with _init_db(args) as db:
        rows = store.digest(db, hours=args.hours, limit=args.limit)
    _print_entries(rows, "digest", args.format)
    return 0


def cmd_export(args) -> int:
    with _init_db(args) as db:
        feeds = store.list_feeds(db)
        text = opml_mod.export_opml(feeds)
    Path(args.file).write_text(text, encoding="utf-8")
    print(f"exported {len(feeds)} feeds to {args.file}")
    print(f"— {WATERMARK}")
    return 0


def cmd_stats(args) -> int:
    with _init_db(args) as db:
        data = store.stats(db)
        data["database"] = str(db.path)
    if args.format == "json":
        print(json.dumps({"ok": True, "command": "stats", "stats": data}, ensure_ascii=False, indent=2))
        return 0
    print(f"database : {data['database']}")
    print(f"feeds    : {data['feeds']}")
    print(f"entries  : {data['entries']} ({data['unread']} unread, {data['starred']} starred)")
    print(f"fts5     : {'yes' if data['fts'] else 'no (LIKE fallback)'}")
    print(f"— {WATERMARK}")
    return 0


def cmd_init(args) -> int:
    with _init_db(args) as db:
        data = store.stats(db)
        path = db.path
    print(f"initialised {path} ({data['feeds']} feeds, {data['entries']} entries)")
    print(f"— {WATERMARK}")
    return 0


def cmd_serve(args) -> int:
    from .web import serve

    with _init_db(args):
        pass
    serve(args.db, host=args.host, port=args.port)
    return 0


COMMANDS = {
    "init": cmd_init,
    "add": cmd_add,
    "import": cmd_import,
    "refresh": cmd_refresh,
    "list": cmd_list,
    "search": cmd_search,
    "read": cmd_read,
    "star": cmd_star,
    "digest": cmd_digest,
    "export": cmd_export,
    "serve": cmd_serve,
    "stats": cmd_stats,
}


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    handler = COMMANDS[args.command]
    try:
        return int(handler(args) or 0)
    except BrokenPipeError:
        return 0
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())

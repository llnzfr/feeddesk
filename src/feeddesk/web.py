"""Small read-only local web view for feeddesk (standard library only)."""

from __future__ import annotations

from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import __version__
from .db import ReaderDB
from .store import get_entry, list_entries, search_entries, set_read, stats

_CSS = """
:root { color-scheme: dark; }
* { box-sizing: border-box; }
body { margin: 0; font: 16px/1.55 system-ui, -apple-system, "Segoe UI", sans-serif;
       background: #0b1220; color: #e6ecff; }
header { padding: 18px 22px; border-bottom: 1px solid #22304f; display: flex;
         gap: 16px; align-items: center; flex-wrap: wrap; background: #101a30; }
header a { color: #e6ecff; text-decoration: none; font-weight: 700; letter-spacing: .3px; }
header form { display: flex; gap: 8px; flex: 1; min-width: 220px; }
input[type=search] { flex: 1; padding: 8px 10px; border-radius: 8px; border: 1px solid #2c3e63;
                     background: #0b1220; color: #e6ecff; }
button { padding: 8px 14px; border-radius: 8px; border: 0; background: #f5b942;
         color: #1a1405; font-weight: 700; cursor: pointer; }
main { max-width: 820px; margin: 0 auto; padding: 22px; }
.meta { color: #8fa6cf; font-size: 13px; }
article.item { padding: 16px 0; border-bottom: 1px solid #1d2b47; }
article.item h2 { margin: 0 0 4px; font-size: 20px; }
article.item h2 a { color: #ffffff; text-decoration: none; }
article.item h2 a:hover { color: #f5b942; }
article.item p { margin: 6px 0 0; color: #c7d6f5; }
.unread h2 a::before { content: "● "; color: #ff6f91; }
footer { max-width: 820px; margin: 0 auto; padding: 22px; color: #8fa6cf; font-size: 13px; }
.content { white-space: pre-wrap; }
"""


def _page(title: str, body: str) -> str:
    return (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<title>{escape(title)}</title><style>{_CSS}</style></head><body>"
        "<header><a href='/'>feeddesk</a>"
        "<form method='get' action='/'><input type='search' name='q' placeholder='Search entries' "
        "aria-label='Search entries'><button type='submit'>Search</button></form></header>"
        f"<main>{body}</main>"
        f"<footer>— llnzfr · feeddesk {__version__} · local only</footer></body></html>"
    )


def render_index(db: ReaderDB, query: str = "") -> str:
    if query:
        entries = search_entries(db, query, limit=50)
        heading = f"Search: {escape(query)}"
    else:
        entries = list_entries(db, limit=50)
        heading = "Latest entries"
    info = stats(db)
    body = [f"<h1>{heading}</h1>"]
    body.append(
        f"<p class='meta'>{info['entries']} entries · {info['unread']} unread · {info['feeds']} feeds</p>"
    )
    if not entries:
        body.append("<p class='meta'>Nothing here yet. Run <code>feeddesk refresh</code> or add a feed.</p>")
    for row in entries:
        css = "item" if row["read"] else "item unread"
        mind = f" · {escape(row['feed_title'])}" if row["feed_title"] else ""
        when = f" · {escape(row['published'])}" if row["published"] else ""
        body.append(
            f"<article class='{css}'><h2><a href='/entry/{row['id']}'>{escape(row['title'] or '(untitled)')}</a></h2>"
            f"<div class='meta'>{mind}{when}</div>"
            f"<p>{escape(row['summary'])}</p></article>"
        )
    return _page("feeddesk", "\n".join(body))


def render_entry(db: ReaderDB, entry_id: int) -> str | None:
    row = get_entry(db, entry_id)
    if row is None:
        return None
    set_read(db, entry_id, True)
    link = (
        f"<p><a href='{escape(row['url'])}' target='_blank' rel='noopener noreferrer'>Open original</a></p>"
        if row["url"]
        else ""
    )
    body = (
        f"<h1>{escape(row['title'] or '(untitled)')}</h1>"
        f"<p class='meta'>{escape(row['feed_title'])} · {escape(row['published'])}"
        f"{' · ' + escape(row['author']) if row['author'] else ''}</p>"
        f"{link}<div class='content'>{escape(row['content'] or row['summary'])}</div>"
        "<p><a href='/'>← Back</a></p>"
    )
    return _page(row["title"] or "entry", body)


def make_server(db_path: str, host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        server_version = f"feeddesk/{__version__}"

        def log_message(self, fmt: str, *args) -> None:  # keep the terminal quiet
            return

        def _send(self, status: int, html_text: str) -> None:
            payload = html_text.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self) -> None:  # noqa: N802 (http.server API)
            parsed = urlparse(self.path)
            path = parsed.path
            with ReaderDB(db_path) as db:
                if path == "/":
                    query = (parse_qs(parsed.query).get("q") or [""])[0]
                    self._send(200, render_index(db, query))
                elif path == "/health":
                    self._send(200, "ok")
                elif path.startswith("/entry/"):
                    tail = path[len("/entry/") :]
                    if not tail.isdigit():
                        self._send(404, _page("not found", "<h1>Not found</h1>"))
                        return
                    html_text = render_entry(db, int(tail))
                    if html_text is None:
                        self._send(404, _page("not found", "<h1>Entry not found</h1>"))
                    else:
                        self._send(200, html_text)
                else:
                    self._send(404, _page("not found", "<h1>Not found</h1><p><a href='/'>Home</a></p>"))

    return ThreadingHTTPServer((host, port), Handler)


def serve(db_path: str, host: str = "127.0.0.1", port: int = 8765) -> None:
    httpd = make_server(db_path, host, port)
    print(f"feeddesk web view: http://{host}:{port}  (Ctrl+C to stop)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()

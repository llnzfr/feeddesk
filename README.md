<p align="center">
  <img src="assets/banner.svg" alt="feeddesk banner" width="100%">
</p>

<h1 align="center">feeddesk</h1>

<p align="center">
  <a href="https://github.com/llnzfr/feeddesk/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/llnzfr/feeddesk/actions/workflows/ci.yml/badge.svg"></a>
  <img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-3776ab?logo=python&logoColor=white">
  <img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-green">
  <img alt="Dependencies: none" src="https://img.shields.io/badge/dependencies-none-brightgreen">
  <a href="https://github.com/llnzfr/feeddesk/stargazers"><img alt="GitHub stars" src="https://img.shields.io/github/stars/llnzfr/feeddesk?style=flat&logo=github"></a>
  <a href="https://7owy.fun"><img alt="Support on 7owy.fun" src="https://img.shields.io/badge/%E2%98%95_support-7owy.fun-ff6f91"></a>
</p>

**A local-first feed reader in one SQLite file.** Subscribe to RSS, Atom and JSON feeds.
Fetch them with conditional requests, search them with SQLite full-text search, read them in
the terminal or in a small local web view. No account, no cloud, no dependencies.

`feeddesk` does not run a server on the internet and does not send your reading
history anywhere. It keeps one database file and talks only to the feeds you add.

```console
$ feeddesk --db desk.db add https://example.org/feed.xml --title "Example feed"
feed #1 added: https://example.org/feed.xml
$ feeddesk --db desk.db refresh
[ok] Example feed: 2 new
refreshed 1 feeds, 2 new entries
$ feeddesk --db desk.db list
+    2  2026-12-26  Example feed        Search is local
+    1  2026-12-25  Example feed        Welcome to feeddesk
  (+ unread, * starred)
— llnzfr · feeddesk 1.0.0
```

## Why

Feed readers usually want an account, a sync service or a browser tab that forgets what you
read. `feeddesk` is for people who want their subscriptions in a file they can copy, back up
and grep. It also speaks the three feed formats that cover almost every blog and newsletter:
RSS 2.0, Atom 1.0 and JSON Feed 1.1.

## Install

Python 3.11 or newer. Standard library only.

```console
$ pip install git+https://github.com/llnzfr/feeddesk
$ feeddesk --version
feeddesk 1.0.0 (llnzfr · feeddesk 1.0.0)
```

Or run it from a checkout: `pip install -e .`, then `feeddesk --help`.

## Quick start

```console
$ feeddesk --db desk.db init
$ feeddesk --db desk.db add https://example.org/feed.xml
$ feeddesk --db desk.db add https://example.org/blog/ --discover
$ feeddesk --db desk.db refresh
$ feeddesk --db desk.db list --unread
$ feeddesk --db desk.db read 2
$ feeddesk --db desk.db search sqlite
$ feeddesk --db desk.db serve
```

`add URL --discover` reads the HTML page, finds `<link rel="alternate">` entries that point
to RSS, Atom or JSON feeds, and adds every feed it finds.

## Commands

| Command | What it does |
| --- | --- |
| `init` | Create the database (every command creates it if missing). |
| `add URL [--title T] [--discover]` | Add one feed, or every feed advertised in an HTML page. |
| `import FILE` · `export FILE` | Import and export subscriptions as OPML 2.0. |
| `refresh [--feed ID] [--format text\|json]` | Fetch feeds, store new entries. Conditional GETs: a `304` stores nothing. |
| `list [--unread] [--starred] [--feed ID] [--limit N] [--format text\|json]` | Newest entries first. |
| `search QUERY... [--limit N] [--format text\|json]` | Full-text search (FTS5), with a LIKE fallback when FTS5 is missing. |
| `read ID [--no-mark] [--format text\|json]` | Print one entry and mark it read. |
| `star ID [--off]` | Star or unstar an entry. |
| `digest [--hours 24] [--limit N] [--format text\|json]` | Unread entries fetched in the last N hours. |
| `serve [--host 127.0.0.1] [--port 8765]` | Small read-only web view of the same database. |
| `stats [--format text\|json]` | Feeds, entries, unread, starred, FTS5 availability. |

`--db PATH` is global and defaults to `feeddesk.db`. Every command keeps the `llnzfr`
watermark in its text output.

## How it stores things

SQLite, three tables and one FTS5 index:

- `feeds`: URL, title, site URL, ETag, Last-Modified, last status and last error.
- `entries`: one row per `(feed_id, guid)`. Upserts use `INSERT OR IGNORE`, so refreshing
  twice never duplicates an entry. `read` and `starred` are never overwritten by a refresh.
- `entries_fts`: an FTS5 external-content index kept in sync by triggers. If your SQLite
  build lacks FTS5, `feeddesk` says so in `stats` and searches with `LIKE` instead.

Back up the database by copying the file.

## Design rules and limits

- Feed parsing uses `xml.etree.ElementTree` only. HTML in titles and summaries is stripped
  with a small tag regex; the web view always escapes everything it prints.
- HTTP uses `urllib` with a 5 MiB response cap, a 20 s timeout, a `feeddesk` User-Agent and
  `If-None-Match` / `If-Modified-Since` conditional requests.
- A feed error is recorded on the feed (`last_status = error`, `last_error = message`) and
  never stops a refresh of the other feeds.
- The web view is read-only and binds to `127.0.0.1` by default. Opening an entry marks it
  read, like `read` does.
- Out of scope for 1.0: browser sync, podcasts, image proxy, multi-user access.

## Development

```console
$ python -m unittest discover -s tests -v
```

21 unit tests cover the three parsers, date normalisation, feed discovery, the store,
refresh (ok / not-modified / error / invalid feed), filters, FTS search, OPML round trips,
the digest and the CLI (exit codes, JSON envelopes, watermark). CI runs them on Python 3.11
to 3.14.

## License

MIT © 2026 llnzfr. See [LICENSE](LICENSE).

## Support this project

If this tool saves you time, you can support its development with crypto:

| Coin | Address |
| --- | --- |
| Bitcoin (BTC) | `bc1qnj5js9852vjmumhcdaha4mnhc7xts35s72cgwj` |
| Ethereum (ETH and EVM chains) | `0x4d294f2d6Aa0561c57BaBF7Bb232F51cC478Ccbe` |
| Solana (SOL) | `2td52UovFixDkG745QpEkVZaACpBnH1EdDWKej9oihLy` |

More about me at [7owy.fun](https://7owy.fun) · GitHub [@llnzfr](https://github.com/llnzfr).

# docs-to-rag

[![tests](https://github.com/librevlad/docs-to-rag/actions/workflows/tests.yml/badge.svg)](https://github.com/librevlad/docs-to-rag/actions/workflows/tests.yml)

Turn a documentation site into RAG-ready Markdown chunks with three small Python scripts:

```
crawl.py          docs site    -> pages.jsonl    one clean Markdown document per page
chunk.py          pages.jsonl  -> chunks.jsonl   split at headings, never inside code blocks
index_chroma.py   chunks.jsonl -> Chroma         local vector store, plus a query command
```

Most RAG tutorials start with "load your documents". In practice the documents are a docs site: hundreds of HTML pages with menus, cookie banners, footers and the same page reachable under three URLs. Embed that as is and you pay for noise and get worse retrieval. What you want is one clean Markdown document per page, with headings, lists, tables and code blocks kept and everything else gone. Split it by headings and keep the URL with every chunk for citations.

## Quick start

```bash
git clone https://github.com/librevlad/docs-to-rag && cd docs-to-rag
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt

python crawl.py https://docs.python.org/3/tutorial/ --max-pages 50
python chunk.py pages.jsonl
python index_chroma.py chunks.jsonl --query "how do I create a virtual environment?"
```

```
$ python crawl.py https://docs.python.org/3/tutorial/ --max-pages 50
[1/50] https://docs.python.org/3/tutorial/
[2/50] https://docs.python.org/3/tutorial/appetite.html
...
[17/50] https://docs.python.org/3/tutorial/appendix.html
17 pages -> pages.jsonl
$ python chunk.py pages.jsonl
17 pages -> 163 chunks -> chunks.jsonl
$ python index_chroma.py chunks.jsonl --query "how do I create a virtual environment?"
163 chunks indexed, 163 in 'docs'
0.994  12. Virtual Environments and Packages > 12.2. Creating Virtual Environments
       https://docs.python.org/3/tutorial/venv.html
       '## 12.2. Creating Virtual Environments\n\nThe module used to create and manage virtual environments is called\n`venv`. ...'

1.303  12. Virtual Environments and Packages
       https://docs.python.org/3/tutorial/venv.html
       '# 12. Virtual Environments and Packages\n\n## 12.1. Introduction\n\nPython applications will often use packages ...'
```

The whole tutorial is 17 pages and takes about 10 seconds to crawl. The first `index_chroma.py` run also downloads Chroma's embedding model, about 80 MB.

## What the crawler does

- **Stays in scope.** Start at `https://docs.example.com/guide/` and it stays under `/guide/` on that host, with or without `www.`. If the start URL redirects, the scope moves with it. Pass several start URLs to crawl several sections.
- **Skips duplicates.** `/guide/` and `/guide/index.html`, `http` and `https`, `www` and no `www` count as one page. Pages with identical text are written once.
- **Reads sitemaps** with `--sitemap`: the `Sitemap:` lines of robots.txt or `/sitemap.xml`, including sitemap indexes and `.xml.gz`, filtered to the scope. Many docs sites link only part of their pages from the navigation.
- **Is polite.** It follows robots.txt and its `Crawl-delay` and identifies itself as `docs-to-rag` with a link to this repo. It fetches one page at a time with a pause between requests.
- **Extracts the main content** with [trafilatura](https://github.com/adbar/trafilatura). Menus, footers, cookie banners and comments are dropped. Headings, lists, tables and code blocks are kept.

| Option | Default | |
|---|---|---|
| `--max-pages` | 100 | stop after this many pages written |
| `--max-depth` | 3 | clicks away from the start URL (0 = only the start pages) |
| `--sitemap` | off | also take in-scope pages from the sitemap |
| `--delay` | 0.5 | seconds between requests (robots.txt may ask for more) |
| `--out` | `pages.jsonl` | output file |

Each line of `pages.jsonl`:

```json
{"url": "https://docs.python.org/3/tutorial/venv.html", "title": "12. Virtual Environments and Packages", "markdown": "# 12. Virtual Environments and Packages\n\n## 12.1. Introduction\n\nPython applications will often use packages ...", "wordCount": 1034, "depth": 1}
```

It reads the HTML the server sends, so pages that render their text with JavaScript come out empty. It skips PDFs and never logs in.

## Chunking

`chunk.py` cuts the Markdown before every `#`, `##` and `###` heading, except inside fenced code blocks. A `# comment` line in a Python example is not a heading, but a plain regex split treats it as one and cuts the code in half. Small sections are merged up to `--max-chars` (default 2000, roughly 500 tokens). Longer sections are split at paragraph breaks.

```json
{"id": "19547341e0073a0f-1", "url": "https://docs.python.org/3/tutorial/venv.html", "title": "12. Virtual Environments and Packages", "heading": "12.2. Creating Virtual Environments", "text": "## 12.2. Creating Virtual Environments\n\nThe module used to create and manage virtual environments is called\n`venv`. ..."}
```

Ids are stable: the same page and position give the same id, so you can re-chunk and re-index without duplicates.

## Index and query

`index_chroma.py` keeps a local [Chroma](https://www.trychroma.com/) database in `./chroma`. Chroma's default embedding model (all-MiniLM-L6-v2) runs locally and is downloaded on first use. When you re-index after a new crawl, all chunks of every re-crawled page are replaced, so a page that got shorter leaves no stale chunks behind.

Any other vector store works the same way: `chunks.jsonl` is plain JSON lines.

## Keep it fresh

Docs change. Re-run the three commands on a schedule, for example in a weekly cron job or CI run. Pages that did not change get the same chunks and ids.

## Hosted alternative: Apify actor

If you would rather not run and maintain a crawler, or need PDFs and faster parallel fetching, the same pipeline works with the hosted [Website Crawler to Markdown](https://apify.com/librevlad/website-crawler-markdown) actor on Apify. I am the author of that actor. `crawl_apify.py` writes the same `pages.jsonl`, so `chunk.py` and `index_chroma.py` work unchanged:

```bash
export APIFY_TOKEN=...      # Apify Console > Settings > API & Integrations
python crawl_apify.py https://docs.python.org/3/tutorial/ --max-pages 200 --sitemap --max-charge-usd 0.50
```

It costs $1 per 1,000 pages returned. Failed pages, robots.txt skips and duplicates are free, and `--max-charge-usd` stops the run at a spending limit. Apify's free plan includes $5 a month to spend in Apify Store, enough for about 5,000 pages.

The same crawler is also available as a plain HTTP API on RapidAPI, up to 20 pages per call with a free tier: [Website Crawler to Markdown](https://rapidapi.com/librevlad/api/website-crawler-to-markdown). I am the author of that API too.

## Be a good citizen

Crawl only sites whose content you have the right to use, respect robots.txt and keep the delay. The site's terms still apply to the text you store.

## Tests

```bash
pip install pytest && pytest -q
```

The tests need no network.

## License

MIT

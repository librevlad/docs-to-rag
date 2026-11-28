"""Crawl a documentation section into one clean Markdown document per page.

    python crawl.py https://docs.python.org/3/tutorial/ --max-pages 200 --out pages.jsonl

Polite by default: it follows robots.txt (including Crawl-delay), sends an honest
User-Agent, fetches one page at a time with a pause between requests, and stays
inside the start URL's section of the site. Each line of the output is a JSON
object with url, title, markdown, wordCount and depth.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import re
import sys
import time
import warnings
import xml.etree.ElementTree as ET
from collections import deque
from urllib import robotparser
from urllib.parse import urldefrag, urljoin, urlsplit, urlunsplit

import httpx
import lxml.html
from lxml import etree

# trafilatura imports urllib3's optional SOCKS proxy support, which warns when PySocks is missing
warnings.filterwarnings("ignore", message=".*SOCKS support in urllib3.*")
import trafilatura  # noqa: E402

USER_AGENT = "docs-to-rag/0.1 (+https://github.com/librevlad/docs-to-rag)"
SKIP_EXTENSIONS = (
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico", ".css", ".js", ".json", ".xml",
    ".txt", ".zip", ".gz", ".tar", ".tgz", ".pdf", ".mp3", ".mp4", ".webm", ".woff", ".woff2",
)
MAX_SITEMAP_BYTES = 50_000_000
# trafilatura turns an inline <code> that contains a line break into a code fence in the middle
# of a sentence: "you can run ```\npython\n-m pip install\n```\n to upgrade". Every fence after it
# then opens where it should close, which breaks chunking at headings.
BROKEN_INLINE_CODE = re.compile(r"(?m)^(?![ \t]*(?:```|~~~))([^\n]*\S)[ \t]*```\n((?:[^\n]*\n){1,10}?)```(?:\n|\Z)")


def clean(url: str) -> str | None:
    """The URL without its #fragment, or None if it is not an http(s) address."""
    url, _ = urldefrag(url.strip())
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    return urlunsplit((parts.scheme, parts.netloc.lower(), parts.path or "/", parts.query, ""))


def bare_host(netloc: str) -> str:
    """Host without 'www.': example.com and www.example.com are the same site."""
    host = netloc.lower()
    return host[4:] if host.startswith("www.") else host


def key(url: str) -> str:
    """What two addresses of the same page have in common: /guide/ and /guide/index.html,
    http and https, www and no www."""
    parts = urlsplit(url)
    path = parts.path or "/"
    for index in ("index.html", "index.htm"):
        if path.endswith("/" + index):
            path = path[: -len(index)]
    return f"{bare_host(parts.netloc)}{path}?{parts.query}"


def scope_of(start_url: str) -> tuple[str, str]:
    """(host, path prefix) the crawl stays in: https://site.com/docs/intro -> ('site.com', '/docs/')."""
    parts = urlsplit(start_url)
    path = parts.path or "/"
    return bare_host(parts.netloc), path if path.endswith("/") else path.rsplit("/", 1)[0] + "/"


def in_scope(url: str, scopes: list[tuple[str, str]]) -> bool:
    parts = urlsplit(url)
    path = parts.path or "/"
    if path.lower().endswith(SKIP_EXTENSIONS):
        return False
    return any(bare_host(parts.netloc) == host and path.startswith(prefix) for host, prefix in scopes)


def page_links(html: str, base_url: str) -> list[str]:
    """Absolute targets of the page's <a href> links, honouring <base href>."""
    try:
        try:
            doc = lxml.html.fromstring(html)
        except ValueError:  # str with an XML encoding declaration
            doc = lxml.html.fromstring(html.encode("utf-8"))
    except etree.ParserError:  # empty document
        return []
    base = doc.xpath("string(//base/@href)").strip()
    base = urljoin(base_url, base) if base else base_url
    links = []
    for href in doc.xpath("//a/@href"):
        href = href.strip()
        if href and not href.startswith(("mailto:", "tel:", "javascript:", "data:")):
            url = clean(urljoin(base, href))
            if url:
                links.append(url)
    return links


def parse_sitemap(data: bytes) -> tuple[bool, list[str]]:
    """(is a sitemap index, <loc> addresses) of a sitemap.xml, plain or gzipped."""
    if data[:2] == b"\x1f\x8b":
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as packed:
            data = packed.read(MAX_SITEMAP_BYTES + 1)
    if len(data) > MAX_SITEMAP_BYTES:
        raise ValueError("sitemap larger than 50 MB")
    root = ET.fromstring(data)
    locs = [el.text.strip() for el in root.iter() if el.tag.endswith("loc") and el.text]
    return root.tag.endswith("sitemapindex"), locs


def fix_inline_code(markdown: str) -> str:
    """Turn a code fence that trafilatura put in the middle of a sentence back into inline code."""
    def inline(match: re.Match) -> str:
        code = " ".join(line.strip() for line in match.group(2).splitlines() if line.strip())
        return f"{match.group(1)} `{code}`"
    return BROKEN_INLINE_CODE.sub(inline, markdown)


def to_markdown(html: str | bytes, url: str) -> tuple[str, str]:
    """(title, Markdown of the main content). Menus, footers and cookie banners are dropped;
    headings, lists, tables and code blocks are kept."""
    markdown = trafilatura.extract(
        html, url=url, output_format="markdown", include_formatting=True, include_tables=True,
        include_links=False, include_images=False, include_comments=False, favor_recall=True,
    ) or ""
    meta = trafilatura.extract_metadata(html, default_url=url)
    return (meta.title or "").strip() if meta else "", fix_inline_code(markdown).strip()


class Robots:
    """robots.txt of one site. A missing file allows everything; 401 or 403 forbids everything."""

    def __init__(self, client: httpx.Client, origin: str):
        self.rules = robotparser.RobotFileParser()
        try:
            response = client.get(origin + "/robots.txt")
            status, text = response.status_code, response.text
        except httpx.HTTPError:
            status, text = 0, ""
        if status in (401, 403):
            self.rules.disallow_all = True
        self.rules.parse(text.splitlines() if status == 200 else [])

    def allowed(self, url: str) -> bool:
        return self.rules.can_fetch(USER_AGENT, url)

    def delay(self) -> float:
        return float(self.rules.crawl_delay(USER_AGENT) or 0)

    def sitemaps(self) -> list[str]:
        return self.rules.site_maps() or []


class Crawler:
    def __init__(self, start_urls: list[str], max_pages: int = 100, max_depth: int = 3,
                 use_sitemap: bool = False, delay: float = 0.5):
        self.start_urls = [u for u in map(clean, start_urls) if u]
        if not self.start_urls:
            raise ValueError("no valid http(s) start URL")
        self.max_pages, self.max_depth = max_pages, max_depth
        self.use_sitemap, self.min_delay = use_sitemap, delay
        self.scopes = [scope_of(u) for u in self.start_urls]
        self.client = httpx.Client(headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=20.0)
        self.robots: dict[str, Robots] = {}
        self.queue: deque[tuple[str, int]] = deque()
        self.seen: set[str] = set()
        self.texts: set[str] = set()
        self.last_fetch = 0.0

    def robots_for(self, url: str) -> Robots:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self.robots:
            self.robots[origin] = Robots(self.client, origin)
        return self.robots[origin]

    def enqueue(self, url: str, depth: int) -> None:
        if url and key(url) not in self.seen and in_scope(url, self.scopes):
            self.seen.add(key(url))
            self.queue.append((url, depth))

    def get(self, url: str) -> httpx.Response:
        """GET with the pause the site asks for (and at least --delay) since the previous request."""
        pause = max(self.min_delay, self.robots_for(url).delay()) - (time.monotonic() - self.last_fetch)
        if pause > 0:
            time.sleep(pause)
        try:
            return self.client.get(url)
        finally:
            self.last_fetch = time.monotonic()

    def sitemap_pages(self, limit: int = 50_000) -> list[str]:
        todo = []
        for start in self.start_urls:
            parts = urlsplit(start)
            todo += self.robots_for(start).sitemaps() or [f"{parts.scheme}://{parts.netloc}/sitemap.xml"]
        pages, done = [], set()
        while todo and len(pages) < limit and len(done) < 50:
            sitemap = todo.pop(0)
            if sitemap in done:
                continue
            done.add(sitemap)
            try:
                response = self.get(sitemap)
                if response.status_code != 200 or len(response.content) > MAX_SITEMAP_BYTES:
                    continue
                is_index, locs = parse_sitemap(response.content)
            except (httpx.HTTPError, ET.ParseError, OSError, EOFError, ValueError):
                continue
            if is_index:
                todo += locs
            else:
                pages += [u for u in map(clean, locs) if u and in_scope(u, self.scopes)]
        return pages[:limit]

    def pages(self):
        """Yield one dict per page that was read successfully, until max_pages."""
        for url in self.start_urls:
            self.enqueue(url, 0)
        if self.use_sitemap:
            for url in self.sitemap_pages():
                self.enqueue(url, 1)
        found = 0
        while self.queue and found < self.max_pages:
            url, depth = self.queue.popleft()
            if not self.robots_for(url).allowed(url):
                log(f"skip (robots.txt) {url}")
                continue
            try:
                response = self.get(url)
            except httpx.HTTPError as error:
                log(f"error {url}: {error!r}")
                continue
            if response.status_code != 200 or "html" not in response.headers.get("content-type", ""):
                log(f"skip ({response.status_code} {response.headers.get('content-type', '')}) {url}")
                continue
            final = clean(str(response.url)) or url
            if key(final) != key(url):  # redirected
                if depth == 0:
                    self.scopes.append(scope_of(final))
                elif key(final) in self.seen or not in_scope(final, self.scopes):
                    continue
                self.seen.add(key(final))
            # bytes: trafilatura finds the page's real encoding even when the server does not send it
            title, markdown = to_markdown(response.content, final)
            digest = hashlib.sha1(markdown.encode("utf-8")).hexdigest()
            if markdown and digest not in self.texts:
                self.texts.add(digest)
                found += 1
                log(f"[{found}/{self.max_pages}] {final}")
                yield {"url": final, "title": title, "markdown": markdown,
                       "wordCount": len(markdown.split()), "depth": depth}
            if depth < self.max_depth:
                for link in page_links(response.text, final):
                    self.enqueue(link, depth + 1)


def log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("start_urls", nargs="+", help="where to start, e.g. https://docs.python.org/3/tutorial/")
    parser.add_argument("--max-pages", type=int, default=100)
    parser.add_argument("--max-depth", type=int, default=3, help="clicks away from the start URL")
    parser.add_argument("--sitemap", action="store_true", help="also take in-scope pages from sitemap.xml")
    parser.add_argument("--delay", type=float, default=0.5, help="seconds between requests (robots.txt may ask for more)")
    parser.add_argument("--out", default="pages.jsonl")
    args = parser.parse_args()

    crawler = Crawler(args.start_urls, args.max_pages, args.max_depth, args.sitemap, args.delay)
    count = 0
    with open(args.out, "w", encoding="utf-8") as out:
        for page in crawler.pages():
            out.write(json.dumps(page, ensure_ascii=False) + "\n")
            count += 1
    log(f"{count} pages -> {args.out}")


if __name__ == "__main__":
    main()

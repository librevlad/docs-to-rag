"""Split pages into retrieval chunks at Markdown headings, never inside code blocks.

    python chunk.py pages.jsonl --max-chars 2000 --out chunks.jsonl

Small sections are merged up to --max-chars; longer ones are split at paragraph
breaks. Every chunk keeps the page url and title (for citations) and the heading
it starts under.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re

HEADING = re.compile(r"^#{1,3} ")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


def _lines(markdown: str):
    """(line, inside a fenced code block) for every line; fence lines count as inside."""
    fence = None
    for line in markdown.splitlines(keepends=True):
        match = FENCE.match(line)
        if match:
            marker = match.group(1)
            if fence is None:
                fence = marker
            elif marker[0] == fence[0] and len(marker) >= len(fence):
                yield line, True
                fence = None
                continue
        yield line, fence is not None


def sections(markdown: str) -> list[str]:
    """Cut the text before every #, ## or ### heading that is not inside a fenced code block.
    (A '# comment' line inside a Python code block is not a heading.)"""
    out: list[str] = []
    buf: list[str] = []
    for line, in_code in _lines(markdown):
        if not in_code and HEADING.match(line) and buf:
            out.append("".join(buf))
            buf = []
        buf.append(line)
    if buf:
        out.append("".join(buf))
    return out


def blocks(section: str) -> list[str]:
    """Paragraphs and whole code blocks: the text cut at blank lines outside code blocks."""
    out: list[str] = []
    buf: list[str] = []
    for line, in_code in _lines(section):
        buf.append(line)
        if not in_code and not line.strip():
            out.append("".join(buf))
            buf = []
    if buf:
        out.append("".join(buf))
    return out


def split_long(section: str, max_chars: int) -> list[str]:
    """Split a section longer than max_chars between paragraphs, keeping code blocks whole.
    A single paragraph or code block longer than max_chars is cut between lines."""
    pieces: list[str] = []
    buf = ""
    for block in blocks(section):
        units = [block] if len(block) <= max_chars else block.splitlines(keepends=True)
        for unit in units:
            if buf and len(buf) + len(unit) > max_chars:
                pieces.append(buf)
                buf = ""
            while len(unit) > max_chars:  # a single line longer than the limit
                pieces.append(unit[:max_chars])
                unit = unit[max_chars:]
            buf += unit
    if buf:
        pieces.append(buf)
    return pieces


def chunks(markdown: str, max_chars: int = 2000) -> list[str]:
    """Heading sections merged up to max_chars; longer sections split at paragraph breaks."""
    out: list[str] = []
    buf = ""
    for section in sections(markdown):
        for piece in [section] if len(section) <= max_chars else split_long(section, max_chars):
            if buf and len(buf) + len(piece) > max_chars:
                out.append(buf.strip())
                buf = ""
            buf += piece
    if buf.strip():
        out.append(buf.strip())
    return [c for c in out if c]


def first_heading(text: str) -> str:
    for line in text.splitlines():
        if HEADING.match(line):
            return line.lstrip("#").strip()
    return ""


def page_chunks(page: dict, max_chars: int = 2000) -> list[dict]:
    """Chunk records of one page. Ids are stable: re-chunking an unchanged page gives the same ids."""
    url, title = page["url"], page.get("title") or ""
    base = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]
    heading = ""
    out = []
    for i, text in enumerate(chunks(page.get("markdown") or "", max_chars)):
        heading = first_heading(text) or heading
        out.append({"id": f"{base}-{i}", "url": url, "title": title, "heading": heading, "text": text})
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("pages", nargs="?", default="pages.jsonl")
    parser.add_argument("--max-chars", type=int, default=2000)
    parser.add_argument("--out", default="chunks.jsonl")
    args = parser.parse_args()

    pages = count = 0
    with open(args.pages, encoding="utf-8") as src, open(args.out, "w", encoding="utf-8") as out:
        for line in src:
            if line.strip():
                pages += 1
                for chunk in page_chunks(json.loads(line), args.max_chars):
                    out.write(json.dumps(chunk, ensure_ascii=False) + "\n")
                    count += 1
    print(f"{pages} pages -> {count} chunks -> {args.out}")


if __name__ == "__main__":
    main()

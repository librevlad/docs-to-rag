from chunk import chunks, page_chunks, sections, split_long

PAGE = """# Modules

A module is a file containing Python definitions.

## Importing

```python
# Fibonacci numbers module
def fib(n):
    pass
```

## Packages

Packages are a way of structuring modules.
"""


def test_sections_cut_before_headings_but_not_inside_code():
    parts = sections(PAGE)
    assert [p.splitlines()[0] for p in parts] == ["# Modules", "## Importing", "## Packages"]
    assert "# Fibonacci numbers module" in parts[1]


def test_tilde_fence_and_longer_closing_fence():
    text = "## A\n~~~\n# not a heading\n~~~~\n## B\n"
    assert [p.splitlines()[0] for p in sections(text)] == ["## A", "## B"]


def test_small_sections_are_merged_up_to_the_limit():
    assert chunks(PAGE, max_chars=10_000) == [PAGE.strip()]
    small = chunks(PAGE, max_chars=120)
    assert len(small) == 3
    assert all(len(c) <= 120 for c in small)


def test_long_section_is_split_in_order():
    paragraphs = [f"paragraph {i} " + "x" * 50 for i in range(10)]
    section = "## Long\n\n" + "\n\n".join(paragraphs)
    pieces = split_long(section, 200)
    assert all(len(p) <= 200 for p in pieces)
    assert "".join(pieces) == section


def test_long_section_keeps_code_blocks_whole():
    code = "```python\ndef a():\n    pass\n\n\ndef b():\n    pass\n```\n"
    section = "## Code\n\n" + "text " * 30 + "\n\n" + code + "\n" + "more " * 30 + "\n"
    pieces = split_long(section, 200)
    assert all(len(p) <= 200 for p in pieces)
    assert any(code in p for p in pieces)
    assert "".join(pieces) == section


def test_huge_code_block_is_cut_between_lines():
    code = "```\n" + "".join(f"line {i:03}\n" for i in range(100)) + "```\n"
    pieces = split_long(code, 200)
    assert all(len(p) <= 200 for p in pieces)
    assert all(p.endswith("\n") for p in pieces)
    assert "".join(pieces) == code


def test_huge_line_is_cut_hard():
    pieces = split_long("y" * 450, 200)
    assert [len(p) for p in pieces] == [200, 200, 50]


def test_page_chunks_keep_url_title_heading_and_stable_ids():
    page = {"url": "https://docs.example.com/modules/", "title": "Modules", "markdown": PAGE}
    first = page_chunks(page, max_chars=120)
    assert [c["heading"] for c in first] == ["Modules", "Importing", "Packages"]
    assert all(c["url"] == page["url"] and c["title"] == "Modules" for c in first)
    assert [c["id"] for c in first] == [c["id"] for c in page_chunks(page, max_chars=120)]
    assert len({c["id"] for c in first}) == 3

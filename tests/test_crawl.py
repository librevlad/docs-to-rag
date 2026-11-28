import gzip

import pytest

from crawl import clean, fix_inline_code, in_scope, key, page_links, parse_sitemap, scope_of


def test_fix_inline_code_joins_a_code_fence_in_mid_sentence():
    broken = ("or you can run ```\npython\n-m pip install --upgrade\n```\n to upgrade it:\n\n"
              "```\n$ pip list\n```\n")
    assert fix_inline_code(broken) == ("or you can run `python -m pip install --upgrade` to upgrade it:\n\n"
                                       "```\n$ pip list\n```\n")


def test_fix_inline_code_leaves_real_fences_alone():
    text = "Run this:\n\n````\n```\nnested\n```\n````\n\n```python\nprint(1)\n```\n"
    assert fix_inline_code(text) == text


def test_clean_drops_fragment_and_rejects_other_schemes():
    assert clean("https://Docs.Example.com/guide/#install") == "https://docs.example.com/guide/"
    assert clean("https://docs.example.com") == "https://docs.example.com/"
    assert clean("mailto:me@example.com") is None
    assert clean("/relative/path") is None


def test_key_treats_index_html_scheme_and_www_as_the_same_page():
    assert key("https://www.example.com/guide/index.html") == key("http://example.com/guide/")
    assert key("https://example.com/guide/?page=2") != key("https://example.com/guide/")


def test_scope_is_the_start_urls_section():
    assert scope_of("https://docs.example.com/guide/") == ("docs.example.com", "/guide/")
    assert scope_of("https://docs.example.com/guide/intro") == ("docs.example.com", "/guide/")
    scopes = [scope_of("https://docs.example.com/guide/")]
    assert in_scope("https://docs.example.com/guide/install/", scopes)
    assert in_scope("https://www.docs.example.com/guide/", scopes)
    assert not in_scope("https://docs.example.com/blog/", scopes)
    assert not in_scope("https://other.example.com/guide/", scopes)
    assert not in_scope("https://docs.example.com/guide/logo.png", scopes)


def test_page_links_are_absolute_and_honour_base_href():
    html = """<html><head><base href="https://docs.example.com/v2/"></head><body>
      <a href="install.html#step-1">Install</a>
      <a href="/guide/">Guide</a>
      <a href="mailto:team@example.com">Mail</a>
      <a href="javascript:void(0)">JS</a>
    </body></html>"""
    assert page_links(html, "https://docs.example.com/v1/page.html") == [
        "https://docs.example.com/v2/install.html",
        "https://docs.example.com/guide/",
    ]


def test_page_links_of_an_empty_or_declared_encoding_document():
    assert page_links("", "https://example.com/") == []
    xhtml = '<?xml version="1.0" encoding="utf-8"?><html><body><a href="a/">A</a></body></html>'
    assert page_links(xhtml, "https://example.com/") == ["https://example.com/a/"]


SITEMAP = b"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://docs.example.com/guide/</loc></url>
  <url><loc> https://docs.example.com/guide/install/ </loc></url>
</urlset>"""
INDEX = b"""<?xml version="1.0" encoding="UTF-8"?>
<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <sitemap><loc>https://docs.example.com/sitemap-1.xml</loc></sitemap>
</sitemapindex>"""


def test_parse_sitemap_plain_gzipped_and_index():
    expected = (False, ["https://docs.example.com/guide/", "https://docs.example.com/guide/install/"])
    assert parse_sitemap(SITEMAP) == expected
    assert parse_sitemap(gzip.compress(SITEMAP)) == expected
    assert parse_sitemap(INDEX) == (True, ["https://docs.example.com/sitemap-1.xml"])


def test_parse_sitemap_rejects_garbage():
    with pytest.raises(Exception):
        parse_sitemap(b"<html>not a sitemap")

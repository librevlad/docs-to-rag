"""The same pages.jsonl as crawl.py, crawled in the cloud by the Website Crawler to Markdown actor on Apify.

    export APIFY_TOKEN=...        # Apify Console > Settings > API & Integrations
    python crawl_apify.py https://docs.python.org/3/tutorial/ --max-pages 200 --out pages.jsonl

Nothing to run or maintain on your side; it also reads linked PDFs. You pay per
page returned (see the actor page for the current price); failed pages,
robots.txt skips and duplicates are free.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from decimal import Decimal

from apify_client import ApifyClient

ACTOR = "librevlad/website-crawler-markdown"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("start_urls", nargs="+")
    parser.add_argument("--max-pages", type=int, default=100)
    parser.add_argument("--max-depth", type=int, default=3)
    parser.add_argument("--sitemap", action="store_true", help="also take in-scope pages from sitemap.xml")
    parser.add_argument("--max-charge-usd", type=Decimal, help="stop the run when it has cost this much")
    parser.add_argument("--out", default="pages.jsonl")
    args = parser.parse_args()
    token = os.environ.get("APIFY_TOKEN")
    if not token:
        sys.exit("set APIFY_TOKEN (Apify Console > Settings > API & Integrations)")

    client = ApifyClient(token)
    run = client.actor(ACTOR).call(
        run_input={
            "startUrls": args.start_urls,
            "maxPages": args.max_pages,
            "maxDepth": args.max_depth,
            "useSitemap": args.sitemap,
            "outputFormat": "markdown",
        },
        max_total_charge_usd=args.max_charge_usd,
    )
    if run is None or run.status != "SUCCEEDED":
        sys.exit(f"run did not succeed: {run.status if run else 'no run'}")

    count = 0
    with open(args.out, "w", encoding="utf-8") as out:
        for item in client.dataset(run.default_dataset_id).iterate_items():
            if item.get("status") != "ok":
                continue
            page = {
                "url": item.get("finalUrl") or item["url"],
                "title": item.get("title") or "",
                "markdown": item.get("markdown") or "",
                "wordCount": item.get("wordCount"),
                "depth": item.get("depth"),
            }
            out.write(json.dumps(page, ensure_ascii=False) + "\n")
            count += 1
    print(f"{count} pages -> {args.out}", file=sys.stderr)


if __name__ == "__main__":
    main()

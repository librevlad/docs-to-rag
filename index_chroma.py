"""Load chunks into a local Chroma collection and ask it a question.

    python index_chroma.py chunks.jsonl                 # index; re-run after a new crawl to refresh
    python index_chroma.py --query "how do I create a virtual environment?"

Re-indexing replaces all chunks of every page in the file, so pages that got
shorter do not leave stale chunks behind. Embeddings use Chroma's default model
(all-MiniLM-L6-v2, runs locally; downloaded on first use).
"""
from __future__ import annotations

import argparse
import json

import chromadb


def load(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as src:
        return [json.loads(line) for line in src if line.strip()]


def index(collection, chunks: list[dict], batch: int = 200) -> None:
    urls = sorted({c["url"] for c in chunks})
    for i in range(0, len(urls), 100):
        collection.delete(where={"url": {"$in": urls[i:i + 100]}})
    for i in range(0, len(chunks), batch):
        part = chunks[i:i + batch]
        collection.add(
            ids=[c["id"] for c in part],
            documents=[c["text"] for c in part],
            metadatas=[{"url": c["url"], "title": c["title"] or "", "heading": c["heading"] or ""} for c in part],
        )


def ask(collection, question: str, k: int = 3) -> list[dict]:
    result = collection.query(query_texts=[question], n_results=k)
    return [
        {"distance": dist, "url": meta["url"], "title": meta["title"], "heading": meta["heading"], "text": doc}
        for doc, meta, dist in zip(result["documents"][0], result["metadatas"][0], result["distances"][0])
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("chunks", nargs="?", help="chunks.jsonl from chunk.py")
    parser.add_argument("--db", default="chroma", help="folder of the local Chroma database")
    parser.add_argument("--collection", default="docs")
    parser.add_argument("--query", help="question to search for")
    parser.add_argument("-k", type=int, default=3, help="how many chunks to return")
    args = parser.parse_args()
    if not args.chunks and not args.query:
        parser.error("give chunks.jsonl to index, --query to search, or both")

    collection = chromadb.PersistentClient(path=args.db).get_or_create_collection(args.collection)
    if args.chunks:
        chunks = load(args.chunks)
        index(collection, chunks)
        print(f"{len(chunks)} chunks indexed, {collection.count()} in '{args.collection}'")
    if args.query:
        for hit in ask(collection, args.query, args.k):
            same = not hit["heading"] or hit["heading"] == hit["title"]
            where = hit["title"] if same else f"{hit['title']} > {hit['heading']}"
            print(f"{hit['distance']:.3f}  {where}\n       {hit['url']}\n       {hit['text'][:200]!r}\n")


if __name__ == "__main__":
    main()

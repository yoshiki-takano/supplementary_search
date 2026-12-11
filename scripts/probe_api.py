"""Derwent API の返却形式を確認する調査用スクリプト。

使い方: python scripts/probe_api.py US11800956B1 [--fields pn,pan,rpa] [--collections usgrants] [--datatype fld_dwpi]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from supplementary.api_client import ALL_PUBLICATION_COLLECTIONS, ApiClient  # noqa: E402


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("query", help="pn または検索式（'=' を含む場合は検索式として扱う）")
    parser.add_argument("--fields", default="pn,pan,cc,an,rpa,racc,cip,cipf,dcip,dcipf,fammembers")
    parser.add_argument("--collections", default=ALL_PUBLICATION_COLLECTIONS)
    parser.add_argument("--datatype", default="fld_dwpi")
    parser.add_argument("--doc-collections", default="", help="documents-by-id の collections（既定: 検索結果に合わせる）")
    parser.add_argument("--search-only", action="store_true")
    parser.add_argument("--max-chars", type=int, default=6000)
    args = parser.parse_args()

    client = ApiClient(os.environ["IP_DATA_API"])
    query = args.query if "=" in args.query else f"pn=({args.query})"
    data = client.search(query, args.collections, args.datatype, 5, return_fields="pn,pan,an")
    print("=== search ===")
    print(json.dumps(data, ensure_ascii=False, indent=1)[: args.max_chars])
    if args.search_only:
        return
    ids = [str(r["id"]) for r in data.get("body", []) or [] if r.get("id")][:2]
    if not ids:
        return
    doc_collections = args.doc_collections or ("derwent" if args.datatype == "dwpi" else args.collections)
    docs = client.documents(ids, args.fields, collections=doc_collections)
    print("=== documents ===")
    print(json.dumps(docs, ensure_ascii=False, indent=1)[: args.max_chars])


if __name__ == "__main__":
    main()

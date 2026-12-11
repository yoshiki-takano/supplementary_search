"""rpa（関連出願）の rpc / rpat コードの出現状況を集計する調査用スクリプト。

使い方: python scripts/probe_rpa_codes.py "py=(2023) AND tid=(battery)" --collections usgrants --size 50
"""

from __future__ import annotations

import argparse
import collections
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from supplementary.api_client import ApiClient  # noqa: E402


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("query")
    parser.add_argument("--collections", default="usgrants")
    parser.add_argument("--size", type=int, default=50)
    args = parser.parse_args()

    client = ApiClient(os.environ["IP_DATA_API"])
    data = client.search(args.query, args.collections, "fld_dwpi", args.size, return_fields="pn")
    ids = [str(r["id"]) for r in data.get("body", []) or []]
    docs = client.documents(ids, "pn,an,rpa", collections=args.collections)

    counter: collections.Counter[tuple[str, str, str, bool]] = collections.Counter()
    examples: dict[tuple[str, str, str, bool], str] = {}
    for doc in docs.get("body", []) or []:
        own_an = next((f.get("value") for f in doc["field"] if f.get("name") == "an"), "")
        for f in doc["field"]:
            if f.get("name") != "rpa":
                continue
            sub = {s.get("name"): s.get("value") for s in f.get("field", []) or []}
            key = (f.get("form", ""), sub.get("rpc", ""), sub.get("rpat", ""), sub.get("ran") == own_an)
            counter[key] += 1
            examples.setdefault(key, f"{doc.get('id')} own_an={own_an} {sub}")
    for key, n in counter.most_common():
        print(n, key, "\n   ", examples[key])


if __name__ == "__main__":
    main()

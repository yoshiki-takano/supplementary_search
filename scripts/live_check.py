"""実 API で少数の起点を処理し、結果の概要を表示する確認用スクリプト。

使い方: python scripts/live_check.py <screener.xlsm> --limit 5 [--rank B] [--country JP] [--granularity publication]
"""

from __future__ import annotations

import argparse
import collections
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from supplementary.api_client import ApiClient  # noqa: E402
from supplementary.extractors import GRANULARITY_FAMILY  # noqa: E402
from supplementary.pipeline import ITEM_CITATION, ITEM_LEGAL, ITEM_RELATED, Options, run  # noqa: E402
from supplementary.screener_io import build_population, default_sheet, list_sheets, read_sheet  # noqa: E402


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("path")
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--rank", action="append")
    parser.add_argument("--country", action="append", default=[])
    parser.add_argument("--granularity", default=GRANULARITY_FAMILY)
    parser.add_argument("--items", default=f"{ITEM_LEGAL},{ITEM_RELATED},{ITEM_CITATION}")
    args = parser.parse_args()

    data = Path(args.path).read_bytes()
    _headers, records = read_sheet(data, default_sheet(list_sheets(data)))
    population = build_population(records, "公報番号", "RANK", "JUDGMENT")
    seeds = population.seeds(args.rank, population.default_judgments())[: args.limit]
    keep = {s.pn_norm for s in seeds}
    # 起点のみ件数を絞り、母集団判定は全件で行う
    original_seeds = population.seeds
    population.seeds = lambda ranks, judgments=None: [  # type: ignore[method-assign]
        r for r in original_seeds(ranks, judgments) if r.pn_norm in keep
    ]

    client = ApiClient(os.environ["IP_DATA_API"])
    options = Options(
        items=args.items.split(","),
        citation_granularity=args.granularity,
        countries=args.country,
        ranks=args.rank,
    )
    start = time.time()
    result = run(client, population, options, lambda msg, frac: print(f"  [{frac:.0%}] {msg}"))
    print(f"seeds={result.seed_count} resolved={result.resolved_count} relations={result.relation_count}")
    print(f"details={len(result.details)} unresolved={len(result.unresolved)} warnings={result.warnings}")
    print(f"downloaded={client.downloaded} remaining={client.download_remaining} elapsed={time.time() - start:.1f}s")
    print(collections.Counter((r["調査種別"], r["詳細"], r["母集団内外"]) for r in result.details))
    for row in result.details[:5]:
        print(row)
    for category in ("法的関連", "関連出願"):
        for row in [r for r in result.details if r["調査種別"] == category][:5]:
            print(row)
    for row in result.unresolved[:10]:
        print(row)


if __name__ == "__main__":
    main()

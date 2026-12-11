"""スクリーナーファイル（.xlsm / .xlsx）の読み込みと母集団の構築。"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from io import BytesIO
from typing import Any

from openpyxl import load_workbook

from .numbers import country_of, normalize_pn

BLANK_RANK = "(空欄)"
DEFAULT_PN_HEADERS = ("公報番号", "Publication Number", "NUMBER")
DEFAULT_RANK_HEADERS = ("RANK", "Rank", "ランク")
DEFAULT_JUDGMENT_HEADERS = ("JUDGMENT", "Judgment", "判定")
DEFAULT_ACCESSION_HEADERS = (
    "DWPI アクセッション番号",
    "DWPIアクセッション番号",
    "DWPI Accession Number",
    "PAN",
)
DEFAULT_JUDGMENTS = ("relevant",)
PREFERRED_SHEETS = ("SearchData",)


def list_sheets(data: bytes) -> list[str]:
    wb = load_workbook(BytesIO(data), read_only=True)
    try:
        return list(wb.sheetnames)
    finally:
        wb.close()


def default_sheet(sheets: list[str]) -> str:
    return next((s for s in PREFERRED_SHEETS if s in sheets), sheets[0] if sheets else "")


def read_sheet(data: bytes, sheet: str, header_row: int = 1) -> tuple[list[str], list[dict[str, Any]]]:
    """ヘッダー行を列名として、空行を除いたデータ行を返す。"""
    wb = load_workbook(BytesIO(data), read_only=True, data_only=True)
    try:
        ws = wb[sheet]
        rows_iter = ws.iter_rows(min_row=header_row, values_only=True)
        header_values = next(rows_iter, ())
        columns: list[tuple[int, str]] = []
        seen: set[str] = set()
        for idx, value in enumerate(header_values):
            name = str(value).strip() if value is not None else ""
            if name and name not in seen:
                seen.add(name)
                columns.append((idx, name))

        records: list[dict[str, Any]] = []
        for row in rows_iter:
            record = {name: row[idx] if idx < len(row) else None for idx, name in columns}
            if any(v not in (None, "") for v in record.values()):
                records.append(record)
        return [name for _, name in columns], records
    finally:
        wb.close()


def guess_column(headers: list[str], candidates: tuple[str, ...]) -> str:
    lowered = {h.lower(): h for h in headers}
    for cand in candidates:
        if cand.lower() in lowered:
            return lowered[cand.lower()]
    return ""


def rank_label(value: Any) -> str:
    text = "" if value is None else str(value).strip()
    return text or BLANK_RANK


def is_relevant(judgment: str) -> bool:
    return judgment.strip().lower() in DEFAULT_JUDGMENTS


def _sorted_options(values: set[str]) -> list[str]:
    return sorted(values - {BLANK_RANK}) + ([BLANK_RANK] if BLANK_RANK in values else [])


@dataclass
class PopulationRow:
    pn: str
    pn_norm: str
    rank: str
    judgment: str = BLANK_RANK
    pan: str = ""


@dataclass
class Population:
    rows: list[PopulationRow] = field(default_factory=list)
    ranks_by_pn: dict[str, list[str]] = field(default_factory=dict)
    judgments_by_pn: dict[str, list[str]] = field(default_factory=dict)
    pns_by_pan: dict[str, set[str]] = field(default_factory=dict)

    def contains(self, pn: str) -> bool:
        return normalize_pn(pn) in self.ranks_by_pn

    def contains_family(self, pan: str) -> bool:
        return bool(pan) and normalize_pn(pan) in self.pns_by_pan

    def family_ranks(self, pan: str) -> list[str]:
        pns = sorted(self.pns_by_pan.get(normalize_pn(pan), set())) if pan else []
        return list(dict.fromkeys(r for pn in pns for r in self.ranks_by_pn.get(pn, [])))

    def family_judgments(self, pan: str) -> list[str]:
        pns = sorted(self.pns_by_pan.get(normalize_pn(pan), set())) if pan else []
        return list(dict.fromkeys(j for pn in pns for j in self.judgments_by_pn.get(pn, [])))

    def accessions_unique(self) -> bool:
        """アクセッション番号があり、同じ番号を持つ公報が複数ない（1 ファミリ 1 公報）か。"""
        return bool(self.pns_by_pan) and all(len(pns) == 1 for pns in self.pns_by_pan.values())

    def ranks_of(self, pn: str) -> list[str]:
        return self.ranks_by_pn.get(normalize_pn(pn), [])

    def judgments_of(self, pn: str) -> list[str]:
        return self.judgments_by_pn.get(normalize_pn(pn), [])

    def rank_options(self) -> list[str]:
        return _sorted_options({r.rank for r in self.rows})

    def judgment_options(self) -> list[str]:
        return _sorted_options({r.judgment for r in self.rows})

    def default_judgments(self) -> list[str]:
        """relevant 系の判定値。該当がなければ全値。"""
        options = self.judgment_options()
        relevant = [o for o in options if is_relevant(o)]
        return relevant or options

    def countries(self) -> list[str]:
        """公報番号の国コード（件数の多い順）。"""
        counts = Counter(c for c in (country_of(r.pn_norm) for r in self.rows) if c)
        return [c for c, _ in counts.most_common()]

    def seeds(self, ranks: list[str] | None, judgments: list[str] | None = None) -> list[PopulationRow]:
        """Rank・判定で絞り込んだ起点（公報番号の重複は除く）。None の条件は絞り込まない。"""
        selected_ranks = None if ranks is None else set(ranks)
        selected_judgments = None if judgments is None else set(judgments)
        seen: set[str] = set()
        result: list[PopulationRow] = []
        for row in self.rows:
            if selected_ranks is not None and row.rank not in selected_ranks:
                continue
            if selected_judgments is not None and row.judgment not in selected_judgments:
                continue
            if row.pn_norm not in seen:
                seen.add(row.pn_norm)
                result.append(row)
        return result


def build_population(
    records: list[dict[str, Any]],
    pn_column: str,
    rank_column: str,
    judgment_column: str = "",
    accession_column: str = "",
) -> Population:
    population = Population()
    for record in records:
        pn = str(record.get(pn_column) or "").strip()
        pn_norm = normalize_pn(pn)
        if not pn_norm:
            continue
        rank = rank_label(record.get(rank_column)) if rank_column else BLANK_RANK
        judgment = rank_label(record.get(judgment_column)) if judgment_column else BLANK_RANK
        pan = normalize_pn(record.get(accession_column)) if accession_column else ""
        population.rows.append(PopulationRow(pn=pn, pn_norm=pn_norm, rank=rank, judgment=judgment, pan=pan))
        if pan:
            population.pns_by_pan.setdefault(pan, set()).add(pn_norm)
        ranks = population.ranks_by_pn.setdefault(pn_norm, [])
        if rank not in ranks:
            ranks.append(rank)
        judgments = population.judgments_by_pn.setdefault(pn_norm, [])
        if judgment not in judgments:
            judgments.append(judgment)
    return population

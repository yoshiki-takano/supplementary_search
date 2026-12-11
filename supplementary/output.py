"""抽出結果の Excel 出力。"""

from __future__ import annotations

from dataclasses import dataclass, field
from io import BytesIO

import pandas as pd

from .numbers import country_of, is_grant
from .pipeline import (
    ACCESSION_COLUMN,
    APPLICATION_LABEL,
    DETAIL_COLUMNS,
    FAMILY_JUDGMENT_COLUMN,
    FAMILY_RANK_COLUMN,
    GRANT_COLUMN,
    GRANT_LABEL,
    OUTSIDE_LABEL,
    SAME_FAMILY_COLUMN,
    SAME_FAMILY_MARK,
    UNRESOLVED_COLUMNS,
)
from .screener_io import is_relevant

CHECK_SHEET = "確認対象"
OTHER_MEMBERS_COLUMN = "同一ファミリ他公報"
CHECK_COLUMNS = [
    "母集団内外",
    ACCESSION_COLUMN,
    "抽出公報番号",
    OTHER_MEMBERS_COLUMN,
    "国",
    GRANT_COLUMN,
    "確認理由",
    "母集団判定",
    "母集団Rank",
    "起点件数",
    "起点公報番号",
    "起点Rank",
    "調査種別",
]
MAX_COLUMN_WIDTH = 60
REP_SPECIFIC_COLUMNS = ["国", GRANT_COLUMN, "母集団内外", "確認理由", "母集団判定", "母集団Rank"]


@dataclass
class CheckOptions:
    """family_unique: 入力のアクセッション番号がユニーク（同一ファミリ除外・ファミリ代表選定を行う）。"""

    family_unique: bool = False
    country_priority: list[str] = field(default_factory=list)
    prefer_grant: bool = True


def _join_unique(values: pd.Series) -> str:
    return ", ".join(dict.fromkeys(str(v) for v in values if str(v)))


def _split(value: str) -> list[str]:
    return [v for v in str(value).split(", ") if v]


def _all_relevant(judgments: str) -> bool:
    values = _split(judgments)
    return bool(values) and all(is_relevant(v) for v in values)


def _relevant_same_rank(judgments: str, ranks: str, seed_rank: str) -> bool:
    return _all_relevant(judgments) and set(_split(ranks)) == {seed_rank}


def _needs_check(row: pd.Series, exclude_same_family: bool) -> bool:
    """relevant 判定済みで起点と同じ Rank の公報（または同一ファミリ）は確認不要とする。"""
    if row["母集団内外"] == OUTSIDE_LABEL:
        return not (
            exclude_same_family
            and row[SAME_FAMILY_COLUMN] == SAME_FAMILY_MARK
            and _relevant_same_rank(row[FAMILY_JUDGMENT_COLUMN], row[FAMILY_RANK_COLUMN], row["起点Rank"])
        )
    return not _relevant_same_rank(row["母集団判定"], row["母集団Rank"], row["起点Rank"])


def _check_reason(row: pd.Series) -> str:
    if row["母集団内外"] == OUTSIDE_LABEL:
        if row[SAME_FAMILY_COLUMN] != SAME_FAMILY_MARK:
            return "母集団外"
        if not _all_relevant(row[FAMILY_JUDGMENT_COLUMN]):
            return f"母集団外（同一ファミリが母集団内・判定: {row[FAMILY_JUDGMENT_COLUMN]}）"
        if set(_split(row[FAMILY_RANK_COLUMN])) != {row["起点Rank"]}:
            return "母集団外（同一ファミリが relevant・起点と Rank 相違）"
        return "母集団外（同一ファミリが母集団内）"
    if _all_relevant(row["母集団判定"]):
        return "relevant（起点と Rank 相違）"
    return f"母集団内（判定: {row['母集団判定']}）"


def details_frame(details: list[dict[str, str]]) -> pd.DataFrame:
    return pd.DataFrame(details, columns=DETAIL_COLUMNS)


def representative(
    pns: list[str],
    country_priority: list[str],
    prefer_grant: bool,
    grants: dict[str, bool] | None = None,
) -> str:
    """出力対象国の並び順 → 登録/公開の優先 → 公報番号順で代表公報を選ぶ。

    grants（公報番号 → 登録か）にない公報は種別コードから推定する。
    """
    grants = grants or {}

    def key(pn: str) -> tuple[int, str, int, str]:
        cc = country_of(pn)
        country_rank = country_priority.index(cc) if cc in country_priority else len(country_priority)
        grant = grants.get(pn, is_grant(pn))
        return (country_rank, cc, 0 if grant == prefer_grant else 1, pn)

    return min(pns, key=key)


def check_target_frame(details: pd.DataFrame, options: CheckOptions | None = None) -> pd.DataFrame:
    """母集団内外をまとめた、確認が必要な公報のユニーク一覧。

    family_unique の場合、同一ファミリが relevant・同 Rank の母集団外公報を除き、アクセッション番号ごとに 1 件にまとめる。
    """
    options = options or CheckOptions()
    if details.empty:
        return pd.DataFrame(columns=CHECK_COLUMNS)
    targets = details[details.apply(_needs_check, axis=1, exclude_same_family=options.family_unique)]
    if targets.empty:
        return pd.DataFrame(columns=CHECK_COLUMNS)
    targets = targets.assign(確認理由=targets.apply(_check_reason, axis=1))

    if options.family_unique:
        group = targets[ACCESSION_COLUMN].where(targets[ACCESSION_COLUMN] != "", targets["抽出公報番号"])
        grants = {
            pn: label == GRANT_LABEL
            for pn, label in zip(targets["抽出公報番号"], targets[GRANT_COLUMN])
            if label in (GRANT_LABEL, APPLICATION_LABEL)
        }
        reps = {}
        for key, rows in targets.groupby(group, sort=False):
            # 母集団内の公報（スクリーニング済み）があればそれを代表にする
            inside = rows[rows["母集団内外"] != OUTSIDE_LABEL]
            candidates = inside if not inside.empty else rows
            reps[key] = representative(
                list(dict.fromkeys(candidates["抽出公報番号"])), options.country_priority, options.prefer_grant, grants
            )
        targets = targets.assign(_rep=group.map(reps))
    else:
        targets = targets.assign(_rep=targets["抽出公報番号"])

    rep_rows = targets[targets["抽出公報番号"] == targets["_rep"]]
    rep_values = rep_rows.groupby("_rep", sort=False)[REP_SPECIFIC_COLUMNS].first()
    grouped = targets.groupby("_rep", sort=False).agg(
        起点件数=("起点公報番号", "nunique"),
        起点公報番号=("起点公報番号", _join_unique),
        起点Rank=("起点Rank", _join_unique),
        調査種別=("調査種別", _join_unique),
        **{
            ACCESSION_COLUMN: (ACCESSION_COLUMN, _join_unique),
            OTHER_MEMBERS_COLUMN: ("抽出公報番号", _join_unique),
        },
    )
    grouped = grouped.join(rep_values).reset_index().rename(columns={"_rep": "抽出公報番号"})
    grouped[OTHER_MEMBERS_COLUMN] = [
        ", ".join(p for p in _split(members) if p != rep)
        for rep, members in zip(grouped["抽出公報番号"], grouped[OTHER_MEMBERS_COLUMN])
    ]
    grouped["_outside"] = grouped["母集団内外"] == OUTSIDE_LABEL
    grouped = grouped.sort_values(["_outside", "起点件数", "抽出公報番号"], ascending=[False, False, True])
    return grouped[CHECK_COLUMNS]


def build_workbook(
    details: list[dict[str, str]],
    unresolved: list[dict[str, str]],
    conditions: list[tuple[str, str]],
    check_options: CheckOptions | None = None,
) -> bytes:
    detail_df = details_frame(details)
    sheets = {
        CHECK_SHEET: check_target_frame(detail_df, check_options),
        "明細": detail_df,
        "条件": pd.DataFrame(conditions, columns=["項目", "値"]),
        "未解決": pd.DataFrame(unresolved, columns=UNRESOLVED_COLUMNS),
    }
    buffer = BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for name, df in sheets.items():
            df.to_excel(writer, sheet_name=name, index=False)
            ws = writer.sheets[name]
            ws.freeze_panes = "A2"
            if len(df.columns):
                ws.auto_filter.ref = ws.dimensions
            for idx, column in enumerate(df.columns, start=1):
                lengths = [len(str(column))] + [len(str(v)) for v in df[column].head(500)]
                width = min(max(lengths) + 2, MAX_COLUMN_WIDTH)
                ws.column_dimensions[ws.cell(row=1, column=idx).column_letter].width = width
    return buffer.getvalue()

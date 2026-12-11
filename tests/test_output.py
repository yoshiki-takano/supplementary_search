from io import BytesIO

from openpyxl import load_workbook

from supplementary.output import CheckOptions, build_workbook, representative


def _detail(
    seed: str,
    rank: str,
    out: str,
    scope: str,
    category: str = "引用",
    pop_rank: str = "",
    judgment: str = "",
    same_family: str = "",
    family_judgment: str = "",
    family_rank: str = "",
    pan: str = "P1",
) -> dict[str, str]:
    return {
        "起点公報番号": seed,
        "起点Rank": rank,
        "調査種別": category,
        "詳細": "ファミリ単位(DPCI)",
        "関連元番号": out,
        "DWPIアクセッション番号": pan,
        "抽出公報番号": out,
        "国": out[:2],
        "母集団内外": scope,
        "母集団Rank": pop_rank,
        "母集団判定": judgment,
        "同一ファミリ母集団内": same_family,
        "同一ファミリ判定": family_judgment,
        "同一ファミリRank": family_rank,
    }


def _records(wb, sheet: str) -> list[dict]:
    rows = list(wb[sheet].iter_rows(values_only=True))
    return [dict(zip(rows[0], r)) for r in rows[1:]]


def test_build_workbook_check_sheet_first_and_combined():
    details = [
        _detail("JP1A", "A", "US1B2", "母集団外"),
        _detail("JP2A", "B", "US1B2", "母集団外", category="被引用"),
        _detail("JP1A", "A", "EP1A1", "母集団外"),
        # relevant かつ起点と同 Rank → 除外
        _detail("JP1A", "A", "JP3A", "母集団内", pop_rank="A", judgment="relevant"),
        # relevant だが起点と Rank 相違 → 残す
        _detail("JP1A", "A", "JP4A", "母集団内", pop_rank="C", judgment="relevant"),
        _detail("JP1A", "A", "JP5A", "母集団内", pop_rank="(空欄)", judgment="non-relevant"),
    ]
    wb = load_workbook(BytesIO(build_workbook(details, [], [("出力対象国", "全て")])))

    assert wb.sheetnames == ["確認対象", "明細", "条件", "未解決"]
    assert wb["明細"].max_row == 7
    records = _records(wb, "確認対象")
    by_pn = {r["抽出公報番号"]: r for r in records}

    assert [r["抽出公報番号"] for r in records] == ["US1B2", "EP1A1", "JP4A", "JP5A"]
    assert list(records[0])[:3] == ["母集団内外", "DWPIアクセッション番号", "抽出公報番号"]
    assert by_pn["US1B2"]["DWPIアクセッション番号"] == "P1"
    assert by_pn["US1B2"]["起点件数"] == 2
    assert by_pn["US1B2"]["起点公報番号"] == "JP1A, JP2A"
    assert by_pn["US1B2"]["調査種別"] == "引用, 被引用"
    assert by_pn["US1B2"]["確認理由"] == "母集団外"
    assert by_pn["JP4A"]["確認理由"] == "relevant（起点と Rank 相違）"
    assert by_pn["JP5A"]["確認理由"] == "母集団内（判定: non-relevant）"


def test_check_sheet_keeps_only_seeds_with_different_rank():
    details = [
        _detail("JP1A", "A", "JP3A", "母集団内", pop_rank="A", judgment="relevant"),
        _detail("JP2A", "B", "JP3A", "母集団内", pop_rank="A", judgment="relevant"),
    ]
    records = _records(load_workbook(BytesIO(build_workbook(details, [], []))), "確認対象")
    assert len(records) == 1
    assert records[0]["起点公報番号"] == "JP2A"
    assert records[0]["起点Rank"] == "B"


def test_check_sheet_same_family_exclusion():
    family = {"same_family": "あり"}
    details = [
        # relevant かつ起点と同 Rank → 除外対象
        _detail("JP1A", "A", "US1B2", "母集団外", family_judgment="relevant", family_rank="A", pan="P1", **family),
        # relevant だが Rank 相違 → 残す
        _detail("JP1A", "A", "US2B2", "母集団外", family_judgment="relevant", family_rank="C", pan="P2", **family),
        # non-relevant → 残す
        _detail("JP1A", "A", "US3B2", "母集団外", family_judgment="non-relevant", family_rank="(空欄)", pan="P3", **family),
        _detail("JP1A", "A", "EP1A1", "母集団外", pan="P4"),
    ]
    excluded = _records(
        load_workbook(BytesIO(build_workbook(details, [], [], CheckOptions(family_unique=True)))), "確認対象"
    )
    by_pn = {r["抽出公報番号"]: r for r in excluded}
    assert sorted(by_pn) == ["EP1A1", "US2B2", "US3B2"]
    assert by_pn["US2B2"]["確認理由"] == "母集団外（同一ファミリが relevant・起点と Rank 相違）"
    assert by_pn["US3B2"]["確認理由"] == "母集団外（同一ファミリが母集団内・判定: non-relevant）"
    assert by_pn["EP1A1"]["確認理由"] == "母集団外"

    kept = _records(load_workbook(BytesIO(build_workbook(details, [], [], CheckOptions()))), "確認対象")
    by_pn = {r["抽出公報番号"]: r for r in kept}
    assert by_pn["US1B2"]["確認理由"] == "母集団外（同一ファミリが母集団内）"


def test_representative_selection_order():
    pns = ["EP3000003A1", "US20200000003A1", "US10000003B2", "JP2021000003A", "JP7000003B2"]
    assert representative(pns, ["US", "JP"], prefer_grant=True) == "US10000003B2"
    assert representative(pns, ["US", "JP"], prefer_grant=False) == "US20200000003A1"
    assert representative(pns, ["JP", "US"], prefer_grant=True) == "JP7000003B2"
    # 優先国にない場合は国コード順
    assert representative(["WO2020000001A1", "EP3000003B1"], ["JP"], prefer_grant=False) == "EP3000003B1"
    # API の登録/公開があれば種別コードより優先
    grants = {"JP2021000003A": True, "JP7000003B2": False}
    assert representative(pns, ["JP"], prefer_grant=True, grants=grants) == "JP2021000003A"


def test_check_sheet_collapses_by_accession_when_family_unique():
    details = [
        _detail("JP1A", "A", "US20200000003A1", "母集団外", pan="P3"),
        _detail("JP2A", "B", "US10000003B2", "母集団外", category="被引用", pan="P3"),
        _detail("JP1A", "A", "JP2021000003A", "母集団外", pan="P3"),
        _detail("JP1A", "A", "EP1A1", "母集団外", pan="P4"),
    ]
    options = CheckOptions(family_unique=True, country_priority=["JP", "US"], prefer_grant=True)
    records = _records(load_workbook(BytesIO(build_workbook(details, [], [], options))), "確認対象")
    by_pn = {r["抽出公報番号"]: r for r in records}

    assert sorted(by_pn) == ["EP1A1", "JP2021000003A"]
    rep = by_pn["JP2021000003A"]
    assert rep["国"] == "JP"
    assert rep["同一ファミリ他公報"] == "US20200000003A1, US10000003B2"
    assert rep["起点件数"] == 2
    assert rep["調査種別"] == "引用, 被引用"

    options = CheckOptions(family_unique=True, country_priority=["US", "JP"], prefer_grant=True)
    records = _records(load_workbook(BytesIO(build_workbook(details, [], [], options))), "確認対象")
    assert sorted(r["抽出公報番号"] for r in records) == ["EP1A1", "US10000003B2"]

    # ユニークでない場合はまとめない
    records = _records(load_workbook(BytesIO(build_workbook(details, [], [], CheckOptions()))), "確認対象")
    assert len(records) == 4


def test_check_sheet_prefers_population_member_as_representative():
    family = {"pan": "P5", "same_family": "あり", "family_judgment": "relevant", "family_rank": "C"}
    details = [
        _detail("JP1A", "A", "CN115699363A", "母集団外", **family),
        _detail("JP1A", "A", "US20230111400A1", "母集団外", **family),
        _detail("JP1A", "A", "KR2749968B1", "母集団内", pop_rank="C", judgment="relevant", pan="P5"),
    ]
    options = CheckOptions(family_unique=True, country_priority=["CN", "US", "KR"], prefer_grant=True)
    records = _records(load_workbook(BytesIO(build_workbook(details, [], [], options))), "確認対象")

    assert [r["抽出公報番号"] for r in records] == ["KR2749968B1"]
    assert records[0]["母集団内外"] == "母集団内"
    assert records[0]["確認理由"] == "relevant（起点と Rank 相違）"
    assert records[0]["同一ファミリ他公報"] == "CN115699363A, US20230111400A1"


def test_build_workbook_empty():
    wb = load_workbook(BytesIO(build_workbook([], [], [])))
    assert wb["明細"].max_row == 1
    assert wb["確認対象"].max_row == 1

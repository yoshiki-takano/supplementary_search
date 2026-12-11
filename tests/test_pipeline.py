import pytest

from supplementary.extractors import (
    CATEGORY_CITED,
    CATEGORY_CITING,
    GRANULARITY_FAMILY,
    GRANULARITY_PUBLICATION,
    citations,
    legal_parents,
    related_accessions,
)
from supplementary.pipeline import (
    ITEM_CITATION,
    ITEM_LEGAL,
    ITEM_RELATED,
    SCOPE_INSIDE,
    SCOPE_OUTSIDE,
    Options,
    normalize_countries,
    run,
)
from supplementary.screener_io import PopulationRow, build_population

from .fake_api import FakeClient, doc, pub, sub

S1 = "JP2020000001A"
S2 = "US10000001B2"

PUBLICATIONS = [
    # 起点 S1 のファミリ P1（分割出願 JP2022000009A を含む）
    pub(S1, "P1", "JP2019000001A", ("JP2019000001A",)),
    pub("JP06000001B2", "P1", "JP2019000001A", ("JP2019000001A",)),
    pub("JP2022000009A_", "P1", "JP2022000008A", ("JP2022000008A", "JP2019000001A")),
    # 起点 S2 と親出願（継続元）のファミリ P6
    pub(S2, "P2", "US15000001A"),
    pub("US9000001B2", "P6", "US14000001A", grant="true"),
    pub("US20150000006A1", "P6", "US14000001A", grant="false"),
    # 引用・被引用・関連アクセッション先
    pub("US20200000003A1", "P3", "US16000003A"),
    pub("JP2021000003A", "P3", "JP2020000003A"),
    pub("CN100000005A", "P5", "CN2019000005A"),
    pub("JP2018000004A", "P4", "JP2017000004A"),
    pub("EP3000004A1", "P4", "EP17000004A", grant="true"),
]

DOCUMENTS = {
    f"{S1}_ID": doc(
        f"{S1}_ID",
        S1,
        "JP2019000001A",
        rpa=[sub(rpc="b690ts", ran="JP2019000001A", rpn=S1)],
        racc=[{"form": "dwpi", "field": [{"name": "member", "value": "R,,P4,Title, with comma"}]}],
        dcip=[sub(pn="US20200000003A1", pan="P3", cc="US")],
        dcipf=[sub(pn="CN100000005A", pan="P5", cc="CN")],
        cip=[sub(pn="JP2021000003A", pan="P3", cc="JP")],
    ),
    f"{S2}_ID": doc(
        f"{S2}_ID",
        S2,
        "US15000001A",
        rpa=[
            sub(rpc="b631", rcn="US15000001A", ran="US14000001A", rpn="US9000001B2", rpat="U"),
            sub(rpc="b680us", ran="US62000001P"),
        ],
    ),
    "JP2022000009A__ID": doc(
        "JP2022000009A__ID",
        "JP2022000009A_",
        "JP2022000008A",
        rpa=[
            sub(rpc="b690ts", ran="JP2022000008A"),
            sub(rpc="b620", ran="JP2019000001A", rpat="U"),
        ],
    ),
}


def _population():
    records = [
        {"公報番号": S1, "RANK": "A", "PAN": "P1"},
        {"公報番号": S2, "RANK": "B", "PAN": "P2"},
        {"公報番号": "US20200000003A1", "RANK": "C", "PAN": "P3"},
    ]
    return build_population(records, "公報番号", "RANK", accession_column="PAN")


def _rows(result):
    return {(r["起点公報番号"], r["調査種別"], r["詳細"], r["抽出公報番号"]): r for r in result.details}


def test_extractors_parse_api_fields():
    s1 = DOCUMENTS[f"{S1}_ID"]
    assert legal_parents("S1", s1) == []
    parents = legal_parents("S2", DOCUMENTS[f"{S2}_ID"])
    assert [(r.detail, r.pn, r.an) for r in parents] == [("親（継続）", "US9000001B2", "US14000001A")]
    assert [r.pan for r in related_accessions("S1", s1)] == ["P4"]
    family = citations("S1", s1, GRANULARITY_FAMILY, [CATEGORY_CITED, CATEGORY_CITING])
    assert [(r.category, r.pn) for r in family] == [(CATEGORY_CITED, "US20200000003A1"), (CATEGORY_CITING, "CN100000005A")]
    publication = citations("S1", s1, GRANULARITY_PUBLICATION, [CATEGORY_CITED])
    assert [r.pn for r in publication] == ["JP2021000003A"]


def test_run_all_items_without_country_filter():
    client = FakeClient(PUBLICATIONS, DOCUMENTS)
    options = Options(items=[ITEM_LEGAL, ITEM_RELATED, ITEM_CITATION], ranks=["A", "B"])
    result = run(client, _population(), options)
    rows = _rows(result)

    cited = rows[(S1, "引用", "ファミリ単位(DPCI)", "US20200000003A1")]
    assert cited["母集団内外"] == "母集団内"
    assert cited["母集団Rank"] == "C"
    assert cited["起点Rank"] == "A"
    assert rows[(S1, "引用", "ファミリ単位(DPCI)", "JP2021000003A")]["母集団内外"] == "母集団外"
    # 同じファミリ P3 の US20200000003A1 が母集団内
    assert rows[(S1, "引用", "ファミリ単位(DPCI)", "JP2021000003A")]["同一ファミリ母集団内"] == "あり"
    assert rows[(S1, "引用", "ファミリ単位(DPCI)", "JP2021000003A")]["同一ファミリRank"] == "C"
    assert rows[(S1, "被引用", "ファミリ単位(DPCI)", "CN100000005A")]["同一ファミリ母集団内"] == ""
    assert (S1, "被引用", "ファミリ単位(DPCI)", "CN100000005A") in rows
    assert (S1, "関連出願", "DWPI関連アクセッション（R）", "EP3000004A1") in rows

    # 同一ファミリ内の分割出願は、ファミリ全体ではなく出願自体の公報のみ
    legal_s1 = [k for k in rows if k[0] == S1 and k[1] == "法的関連"]
    assert legal_s1 == [(S1, "法的関連", "子（分割）", "JP2022000009A")]
    # 別ファミリの親出願はファミリ展開される
    assert (S2, "法的関連", "親（継続）", "US9000001B2") in rows
    assert (S2, "法的関連", "親（継続）", "US20150000006A1") in rows

    # 登録/公開は API の grant を優先し、取得できない場合は種別コードから推定
    assert rows[(S2, "法的関連", "親（継続）", "US9000001B2")]["登録/公開"] == "登録"
    assert rows[(S2, "法的関連", "親（継続）", "US20150000006A1")]["登録/公開"] == "公開"
    assert rows[(S1, "関連出願", "DWPI関連アクセッション（R）", "EP3000004A1")]["登録/公開"] == "登録"
    assert rows[(S1, "関連出願", "DWPI関連アクセッション（R）", "JP2018000004A")]["登録/公開"] == "公開"

    assert result.unresolved == []
    # 起点と同じ出願の公報はドキュメント再取得しない
    assert all("JP06000001B2_ID" not in ids for ids in client.document_requests)


def test_run_country_and_scope_filters():
    client = FakeClient(PUBLICATIONS, DOCUMENTS)
    options = Options(items=[ITEM_LEGAL, ITEM_CITATION], countries=["JP"], scope=SCOPE_OUTSIDE, ranks=["A", "B"])
    result = run(client, _population(), options)

    assert {r["抽出公報番号"] for r in result.details} == {"JP2021000003A", "JP2022000009A"}
    assert all(r["母集団内外"] == "母集団外" for r in result.details)
    assert result.unresolved == []

    inside = run(FakeClient(PUBLICATIONS, DOCUMENTS), _population(), Options(items=[ITEM_CITATION], scope=SCOPE_INSIDE))
    assert {r["抽出公報番号"] for r in inside.details} == {"US20200000003A1"}


def test_run_reports_unknown_seeds_and_rank_filter():
    population = _population()
    population.rows.append(PopulationRow(pn="XX999A", pn_norm="XX999A", rank="A"))
    population.ranks_by_pn["XX999A"] = ["A"]
    result = run(FakeClient(PUBLICATIONS, DOCUMENTS), population, Options(items=[ITEM_RELATED], ranks=["A"]))

    assert result.seed_count == 2
    assert result.resolved_count == 1
    assert [u["起点公報番号"] for u in result.unresolved] == ["XX999A"]
    assert {r["起点公報番号"] for r in result.details} == {S1}


@pytest.mark.parametrize(("values", "expected"), [(["jp", " US ", "JP", "x1", "EPO"], ["JP", "US"])])
def test_normalize_countries(values, expected):
    assert normalize_countries(values) == expected

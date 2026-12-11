from io import BytesIO

from openpyxl import Workbook

from supplementary.screener_io import (
    BLANK_RANK,
    DEFAULT_JUDGMENT_HEADERS,
    DEFAULT_PN_HEADERS,
    DEFAULT_RANK_HEADERS,
    build_population,
    default_sheet,
    guess_column,
    list_sheets,
    read_sheet,
)


def _workbook_bytes() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "SearchData"
    ws.append(["NUID", "RANK", "公報番号", "JUDGMENT"])
    ws.append([1, "A", "JP07382231B2", "relevant"])
    ws.append([2, None, "US10862129B2", "non-relevant"])
    ws.append([None, None, None, None])
    ws.append([3, "B", "JP7382231B2", "relevant"])
    ws.append([4, "A", "EP1000000A1", None])
    wb.create_sheet("other")
    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def test_read_sheet_and_guess_columns():
    data = _workbook_bytes()
    sheets = list_sheets(data)
    assert default_sheet(sheets) == "SearchData"
    headers, records = read_sheet(data, "SearchData")
    assert headers == ["NUID", "RANK", "公報番号", "JUDGMENT"]
    assert len(records) == 4
    assert guess_column(headers, DEFAULT_PN_HEADERS) == "公報番号"
    assert guess_column(headers, DEFAULT_RANK_HEADERS) == "RANK"
    assert guess_column(headers, DEFAULT_JUDGMENT_HEADERS) == "JUDGMENT"


def test_population_ranks_and_seeds():
    headers, records = read_sheet(_workbook_bytes(), "SearchData")
    population = build_population(records, "公報番号", "RANK")

    assert population.rank_options() == ["A", "B", BLANK_RANK]
    assert population.countries() == ["JP", "US", "EP"]
    assert population.contains("JP7382231B2")
    assert population.ranks_of("JP07382231B2") == ["A", "B"]

    seeds = population.seeds(["A"])
    assert [s.pn for s in seeds] == ["JP07382231B2", "EP1000000A1"]
    assert [s.pn for s in population.seeds([BLANK_RANK])] == ["US10862129B2"]
    assert len(population.seeds(None)) == 3


def test_population_judgment_filter():
    headers, records = read_sheet(_workbook_bytes(), "SearchData")
    population = build_population(records, "公報番号", "RANK", "JUDGMENT")

    assert population.judgment_options() == ["non-relevant", "relevant", BLANK_RANK]
    assert population.default_judgments() == ["relevant"]
    assert [s.pn for s in population.seeds(None, ["relevant"])] == ["JP07382231B2"]
    assert [s.pn for s in population.seeds(["A"], ["relevant", BLANK_RANK])] == ["JP07382231B2", "EP1000000A1"]
    # 判定列なしの場合は全行が起点候補
    no_column = build_population(records, "公報番号", "RANK")
    assert len(no_column.seeds(None, no_column.default_judgments())) == 3


def test_population_accessions_unique():
    records = [
        {"公報番号": "JP1A", "PAN": "2019-12345"},
        {"公報番号": "US2B2", "PAN": "2020A0001"},
        {"公報番号": "US2B2", "PAN": "2020A0001"},  # 同一公報の重複行は重複扱いしない
    ]
    population = build_population(records, "公報番号", "", accession_column="PAN")
    assert population.accessions_unique()
    assert population.contains_family("201912345")
    assert not population.contains_family("")

    records.append({"公報番号": "EP3A1", "PAN": "2020A0001"})
    assert not build_population(records, "公報番号", "", accession_column="PAN").accessions_unique()
    assert not build_population(records, "公報番号", "").accessions_unique()

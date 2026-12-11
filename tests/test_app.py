from io import BytesIO

import pytest
from openpyxl import Workbook
from streamlit.testing.v1 import AppTest

import supplementary.pipeline as pipeline
from supplementary.pipeline import Result


def _workbook_bytes() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "SearchData"
    ws.append(["NUID", "RANK", "公報番号", "JUDGMENT"])
    ws.append([1, "A", "JP2020000001A", "relevant"])
    ws.append([2, "B", "US10000001B2", "relevant"])
    ws.append([3, None, "EP1000000A1", "non-relevant"])
    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


@pytest.fixture
def captured(monkeypatch):
    calls = []

    def fake_run(client, population, options, progress=None):
        calls.append((options, client.session.headers["X-ApiKey"]))
        detail = {
            "起点公報番号": "JP2020000001A",
            "起点Rank": "A",
            "調査種別": "引用",
            "詳細": "ファミリ単位(DPCI)",
            "関連元番号": "US1B2",
            "DWPIアクセッション番号": "P1",
            "抽出公報番号": "US1B2",
            "国": "US",
            "母集団内外": "母集団外",
            "母集団Rank": "",
            "母集団判定": "",
            "同一ファミリ母集団内": "",
            "同一ファミリ判定": "",
            "同一ファミリRank": "",
        }
        return Result(details=[detail], unresolved=[], seed_count=2, resolved_count=2, relation_count=1)

    monkeypatch.setenv("IP_DATA_API", "dummy")
    monkeypatch.setattr(pipeline, "run", fake_run)
    return calls


def test_app_runs_extraction_with_selected_conditions(captured):
    at = AppTest.from_file("../app.py", default_timeout=30).run()
    at.file_uploader[0].upload("screener.xlsx", _workbook_bytes())
    at.run()

    assert not at.exception
    assert at.selectbox[0].value == "SearchData"
    assert at.selectbox[1].value == "公報番号"
    assert at.selectbox[2].value == "RANK"
    assert at.selectbox[3].value == "JUDGMENT"
    assert at.multiselect[0].value == ["JP", "US", "EP"]
    assert at.multiselect[1].value == ["relevant"]

    at.multiselect[0].set_value(["JP", "US"])
    at.multiselect[2].set_value(["A", "B"])
    at.button[0].click().run()

    assert not at.exception
    options, used_key = captured[0]
    assert used_key == "dummy"
    assert options.countries == ["JP", "US"]
    assert options.judgments == ["relevant"]
    assert options.ranks == ["A", "B"]
    assert options.items == [pipeline.ITEM_LEGAL, pipeline.ITEM_RELATED, pipeline.ITEM_CITATION]
    assert [m.value for m in at.metric][:3] == ["2 / 2", "1", "1"]


def test_app_uses_api_key_entered_in_sidebar(monkeypatch):
    monkeypatch.delenv("IP_DATA_API", raising=False)
    at = AppTest.from_file("../app.py", default_timeout=30).run()

    assert not at.exception
    assert len(at.info) == 1 and not at.file_uploader

    at.sidebar.text_input[0].input("entered-key").run()

    assert not at.exception
    assert len(at.file_uploader) == 1

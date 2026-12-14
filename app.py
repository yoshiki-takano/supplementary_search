"""スクリーナーファイルを元に、補完調査用の特許番号データを出力する Streamlit アプリ。"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

import streamlit as st

from supplementary.api_client import ENV_API_KEY_NAME, ApiClient
from supplementary.extractors import CATEGORY_CITED, CATEGORY_CITING, GRANULARITY_FAMILY, GRANULARITY_LABELS
from supplementary.output import CHECK_SHEET, CheckOptions, build_workbook, check_target_frame, details_frame
from supplementary.pipeline import (
    ITEM_CITATION,
    ITEM_LEGAL,
    ITEM_RELATED,
    SCOPE_BOTH,
    SCOPE_INSIDE,
    SCOPE_OUTSIDE,
    Options,
    normalize_countries,
    run,
)
from supplementary.screener_io import (
    DEFAULT_ACCESSION_HEADERS,
    DEFAULT_JUDGMENT_HEADERS,
    DEFAULT_PN_HEADERS,
    DEFAULT_RANK_HEADERS,
    build_population,
    default_sheet,
    guess_column,
    list_sheets,
    read_sheet,
)

ITEM_LABELS = {
    ITEM_LEGAL: "法的な関連性（分割・継続など）",
    ITEM_RELATED: "関連出願（DWPI 関連アクセッション）",
    ITEM_CITATION: "引用・被引用",
}
ITEM_DESCRIPTIONS = """
- **法的関連**: 起点特許と出願上の親子関係にある特許です。起点の出願が分割・継続・一部継続・追加・再発行として参照している
  元の出願（親・祖先）と、起点の出願を元にした分割・継続などの出願（子・子孫）を抽出します。
- **関連出願**: Derwent が DWPI で起点特許のファミリと関連付けている別ファミリ（関連アクセッション）です。
  同じ発明に由来するが DWPI ファミリが分かれている出願などが該当します。
- **引用/被引用**: 審査官・出願人による引用関係です。**引用**は起点特許が引用している先行文献（後方引用）、
  **被引用**は起点特許を引用している後発の特許（前方引用）です。粒度は、ファミリ単位（DPCI: ファミリ全体の引用を集約）
  または公報単位（起点公報そのものの引用のみ）から選べます。
"""
SCOPE_LABELS = {SCOPE_BOTH: "両方", SCOPE_INSIDE: "母集団内のみ", SCOPE_OUTSIDE: "母集団外のみ"}
COMMON_COUNTRIES = ["JP", "US", "EP", "WO", "CN", "KR", "TW", "DE", "GB", "FR", "IN", "AU", "CA"]
NO_RANK_COLUMN = "(Rank 列なし)"
NO_JUDGMENT_COLUMN = "(判定列なし)"
NO_ACCESSION_COLUMN = "(アクセッション番号列なし)"
PREFER_GRANT = "grant"
PREFERENCE_LABELS = {PREFER_GRANT: "登録優先", "application": "公開優先"}


@st.cache_data(max_entries=4, show_spinner=False)
def cached_sheets(data: bytes) -> list[str]:
    return list_sheets(data)


@st.cache_data(max_entries=8, show_spinner=False)
def cached_sheet(data: bytes, sheet: str, header_row: int) -> tuple[list[str], list[dict]]:
    return read_sheet(data, sheet, header_row)


st.set_page_config(page_title="補完処理アプリ", page_icon=":material/manage_search:", layout="wide")
st.title("補完処理アプリ")
st.caption("スクリーナーファイルの公報番号を起点に、法的関連・関連出願・引用/被引用の特許を Derwent API で抽出します。")

def preset_api_key() -> str:
    """st.secrets → 環境変数の順に、事前設定された API キーを返す。"""
    try:
        value = st.secrets.get(ENV_API_KEY_NAME, "")
    except Exception:  # secrets.toml が存在しない場合など
        value = ""
    return str(value or os.environ.get(ENV_API_KEY_NAME, "")).strip()


with st.sidebar:
    st.subheader("API 設定")
    preset_key = preset_api_key()
    input_key = st.text_input(
        "Derwent API キー",
        type="password",
        placeholder="設定済みのキーを使用" if preset_key else "API キーを入力",
        help="入力したキーはこのセッションでのみ使用され、保存されません。",
    )
api_key = input_key.strip() or preset_key
if not api_key:
    st.info("サイドバーに Derwent API キーを入力してください。", icon=":material/key:")
    st.stop()

uploaded = st.file_uploader("スクリーナーファイル", type=["xlsm", "xlsx"])
if uploaded is None:
    st.info("スクリーナーファイル（.xlsm / .xlsx）をアップロードしてください。")
    st.stop()

data = uploaded.getvalue()
try:
    sheets = cached_sheets(data)
except Exception as exc:  # openpyxl は破損ファイルで様々な例外を送出する
    st.error(f"ファイルを読み込めません: {exc}")
    st.stop()

with st.container(border=True):
    st.subheader("入力ファイルの設定")
    col_sheet, col_header, col_pn = st.columns(3)
    col_rank, col_judgment, col_accession = st.columns(3)
    sheet = col_sheet.selectbox("シート", sheets, index=sheets.index(default_sheet(sheets)))
    header_row = int(col_header.number_input("ヘッダー行", min_value=1, value=1, step=1))
    headers, records = cached_sheet(data, sheet, header_row)
    if not headers:
        st.error("ヘッダー行に列名がありません。シートとヘッダー行を確認してください。")
        st.stop()
    pn_default = guess_column(headers, DEFAULT_PN_HEADERS)
    pn_column = col_pn.selectbox("公報番号列", headers, index=headers.index(pn_default) if pn_default else 0)
    rank_default = guess_column(headers, DEFAULT_RANK_HEADERS)
    rank_choices = [NO_RANK_COLUMN, *headers]
    rank_column = col_rank.selectbox(
        "Rank 列", rank_choices, index=rank_choices.index(rank_default) if rank_default else 0
    )
    judgment_default = guess_column(headers, DEFAULT_JUDGMENT_HEADERS)
    judgment_choices = [NO_JUDGMENT_COLUMN, *headers]
    judgment_column = col_judgment.selectbox(
        "判定列", judgment_choices, index=judgment_choices.index(judgment_default) if judgment_default else 0
    )
    accession_default = guess_column(headers, DEFAULT_ACCESSION_HEADERS)
    accession_choices = [NO_ACCESSION_COLUMN, *headers]
    accession_column = col_accession.selectbox(
        "アクセッション番号列",
        accession_choices,
        index=accession_choices.index(accession_default) if accession_default else 0,
    )

population = build_population(
    records,
    pn_column,
    "" if rank_column == NO_RANK_COLUMN else rank_column,
    "" if judgment_column == NO_JUDGMENT_COLUMN else judgment_column,
    "" if accession_column == NO_ACCESSION_COLUMN else accession_column,
)
if not population.rows:
    st.warning("公報番号列にデータがありません。")
    st.stop()
exclude_same_family = population.accessions_unique()
st.caption(f"母集団: {len(population.rows):,} 行（ユニーク公報 {len(population.ranks_by_pn):,} 件）")
if exclude_same_family:
    st.caption(
        "アクセッション番号に重複がないため、同一ファミリが母集団内で relevant かつ起点と同じ Rank の母集団外公報は確認対象から除外します。"
    )
elif population.pns_by_pan:
    st.caption("アクセッション番号に重複があるため、同一ファミリによる除外は行いません。")

with st.container(border=True):
    st.subheader("抽出条件")
    items = st.pills(
        "実施項目",
        list(ITEM_LABELS),
        format_func=lambda key: ITEM_LABELS[key],
        selection_mode="multi",
        default=list(ITEM_LABELS),
    )
    with st.expander("各実施項目の説明", icon=":material/help:"):
        st.markdown(ITEM_DESCRIPTIONS)
    granularity = GRANULARITY_FAMILY
    citation_categories = [CATEGORY_CITED, CATEGORY_CITING]
    if ITEM_CITATION in items:
        col_gran, col_dir = st.columns(2)
        with col_gran:
            granularity = st.segmented_control(
                "引用・被引用の粒度",
                list(GRANULARITY_LABELS),
                format_func=lambda key: GRANULARITY_LABELS[key],
                default=GRANULARITY_FAMILY,
                required=True,
            )
        with col_dir:
            citation_categories = st.pills(
                "引用の方向",
                [CATEGORY_CITED, CATEGORY_CITING],
                selection_mode="multi",
                default=citation_categories,
                help="引用: 起点特許が引用している先行文献（後方引用）。被引用: 起点特許を引用している後発の特許（前方引用）。",
            )

    col_scope, col_country, col_preference = st.columns([1, 2, 1])
    with col_scope:
        scope = st.segmented_control(
            "母集団内外", list(SCOPE_LABELS), format_func=lambda key: SCOPE_LABELS[key], default=SCOPE_BOTH, required=True
        )
    with col_country:
        population_countries = population.countries()
        countries_input = st.multiselect(
            "出力対象国（選択した順＝ファミリ代表公報の優先順。未指定の場合は全ての国）",
            list(dict.fromkeys([*population_countries, *COMMON_COUNTRIES])),
            default=population_countries,
            accept_new_options=True,
            placeholder="国コードを選択または入力（例: JP）",
            help="選択した順番が、確認対象のファミリ代表公報を選ぶ際の国の優先順になります（左ほど優先）。"
            "順番を変えるには、国をいったん外して選び直してください。"
            "初期値は公報番号列に含まれる国（件数の多い順）です。",
        )
        priority = normalize_countries(countries_input) or population_countries
        if exclude_same_family and priority:
            st.caption(f"代表公報の国の優先順: {' → '.join(priority)}")
    with col_preference:
        preference = st.segmented_control(
            "ファミリ代表公報",
            list(PREFERENCE_LABELS),
            format_func=lambda key: PREFERENCE_LABELS[key],
            default=PREFER_GRANT,
            required=True,
            disabled=not exclude_same_family,
            help="アクセッション番号がユニークな場合、確認対象をアクセッション番号ごとに 1 件にまとめます。"
            "国は出力対象国の並び順を優先し、同じ国の中で登録/公開をここで選びます。",
        )
    col_judgment_filter, col_rank_filter = st.columns(2)
    with col_judgment_filter:
        judgments = st.multiselect(
            "起点とする判定",
            population.judgment_options(),
            default=population.default_judgments(),
            disabled=judgment_column == NO_JUDGMENT_COLUMN,
            help="初期値は relevant です。",
        )
    with col_rank_filter:
        rank_options = population.rank_options()
        ranks = st.multiselect("起点とする Rank", rank_options, default=rank_options)

countries = normalize_countries(countries_input)
invalid_countries = [c for c in countries_input if c.strip().upper() not in countries]
if invalid_countries:
    st.warning(f"国コードは英字 2 文字で指定してください（無視: {', '.join(invalid_countries)}）")

seeds = population.seeds(ranks, judgments)
problems = []
if not items:
    problems.append("実施項目を 1 つ以上選択してください。")
if ITEM_CITATION in items and not citation_categories:
    problems.append("引用の方向を 1 つ以上選択してください。")
if not seeds:
    problems.append("起点となる特許がありません。判定・Rank の選択を確認してください。")
for problem in problems:
    st.warning(problem)

st.caption(f"起点特許: {len(seeds):,} 件（documents-by-id のダウンロード枠を起点 1 件につき 1 件以上消費します）")
if st.button("抽出を実行", type="primary", icon=":material/play_arrow:", disabled=bool(problems)):
    options = Options(
        items=[i for i in ITEM_LABELS if i in items],
        citation_granularity=granularity,
        citation_categories=citation_categories,
        scope=scope,
        countries=countries,
        ranks=ranks,
        judgments=judgments,
    )
    client = ApiClient(api_key)
    progress_bar = st.progress(0.0, text="開始しています...")
    try:
        result = run(client, population, options, lambda msg, frac: progress_bar.progress(frac, text=msg))
    except RuntimeError as exc:
        progress_bar.empty()
        st.error(str(exc), title="API エラー")
        st.stop()
    progress_bar.empty()

    check_options = CheckOptions(
        family_unique=exclude_same_family,
        country_priority=countries or population_countries,
        prefer_grant=preference == PREFER_GRANT,
    )
    conditions = [
        ("実行日時", f"{datetime.now():%Y-%m-%d %H:%M:%S}"),
        ("入力ファイル", uploaded.name),
        ("シート", sheet),
        ("公報番号列", pn_column),
        ("Rank 列", rank_column),
        ("判定列", judgment_column),
        ("アクセッション番号列", accession_column),
        (
            "同一ファミリが母集団内（relevant・起点と同じ Rank）の公報",
            "確認対象から除外（アクセッション番号がユニーク）" if exclude_same_family else "除外しない",
        ),
        ("実施項目", ", ".join(ITEM_LABELS[i] for i in options.items)),
        (
            "引用・被引用",
            f"{GRANULARITY_LABELS[granularity]} / {', '.join(citation_categories)}" if ITEM_CITATION in items else "-",
        ),
        ("母集団内外", SCOPE_LABELS[scope]),
        ("出力対象国", ", ".join(countries) or "全て"),
        (
            "ファミリ代表公報",
            f"{PREFERENCE_LABELS[preference]}（国の優先順: {', '.join(check_options.country_priority)}）"
            if exclude_same_family
            else "まとめない",
        ),
        ("起点判定", ", ".join(judgments)),
        ("起点 Rank", ", ".join(ranks)),
        ("起点特許数", f"{result.seed_count:,}"),
        ("API で照合できた起点数", f"{result.resolved_count:,}"),
        ("抽出した関連数（展開前）", f"{result.relation_count:,}"),
        ("ダウンロード消費数", f"{client.downloaded:,}"),
        ("ダウンロード残り枠", "-" if client.download_remaining is None else f"{client.download_remaining:,}"),
    ]
    st.session_state["result"] = {
        "result": result,
        "conditions": conditions,
        "workbook": build_workbook(result.details, result.unresolved, conditions, check_options),
        "check_options": check_options,
        "file_name": f"{Path(uploaded.name).stem}_補完調査_{datetime.now():%Y%m%d_%H%M%S}.xlsx",
    }

saved = st.session_state.get("result")
if saved:
    result = saved["result"]
    st.divider()
    st.subheader("抽出結果")
    for warning in result.warnings:
        st.warning(warning)

    detail_df = details_frame(result.details)
    check_df = check_target_frame(detail_df, saved["check_options"])
    with st.container(horizontal=True):
        st.metric("起点特許", f"{result.resolved_count:,} / {result.seed_count:,}", border=True)
        st.metric("確認対象（ユニーク）", f"{len(check_df):,}", border=True)
        st.metric("明細行数", f"{len(detail_df):,}", border=True)
        st.metric("未解決", f"{len(result.unresolved):,}", border=True)

    st.download_button(
        "Excel をダウンロード",
        saved["workbook"],
        file_name=saved["file_name"],
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        icon=":material/download:",
        type="primary",
    )
    view = st.segmented_control(
        "表示するシート", [CHECK_SHEET, "明細", "未解決", "条件"], default=CHECK_SHEET, required=True
    )
    if view == CHECK_SHEET:
        note = "relevant 判定済みで起点と同じ Rank の母集団内公報は除外しています。"
        if saved["check_options"].family_unique:
            note += (
                "同一ファミリが母集団内で relevant かつ起点と同じ Rank の母集団外公報も除外し、"
                "アクセッション番号ごとに代表公報 1 件にまとめています。"
            )
        st.caption(note)
        st.dataframe(check_df, hide_index=True)
    elif view == "明細":
        st.dataframe(detail_df, hide_index=True)
    elif view == "未解決":
        st.dataframe(result.unresolved, hide_index=True)
    else:
        st.table(dict(saved["conditions"]))

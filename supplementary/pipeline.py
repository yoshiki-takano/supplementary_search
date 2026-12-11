"""起点特許の解決 → 関連特許の抽出 → ファミリ展開 → 母集団内外判定 までの処理。"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any

from .api_client import (
    ALL_PUBLICATION_COLLECTIONS,
    DOCUMENTS_BATCH_SIZE,
    QUERY_BATCH_SIZE,
    ApiClient,
    iter_search_records,
    record_value,
)
from .extractors import (
    CATEGORY_CITED,
    CATEGORY_CITING,
    CITATION_FIELDS,
    GRANULARITY_FAMILY,
    Relation,
    citations,
    legal_children,
    legal_parents,
    related_accessions,
)
from .numbers import clean_pn, country_of, is_grant, normalize_pn
from .screener_io import Population, PopulationRow

ITEM_LEGAL = "legal"
ITEM_RELATED = "related"
ITEM_CITATION = "citation"

SCOPE_BOTH = "both"
SCOPE_INSIDE = "inside"
SCOPE_OUTSIDE = "outside"

INSIDE_LABEL = "母集団内"
OUTSIDE_LABEL = "母集団外"

ACCESSION_COLUMN = "DWPIアクセッション番号"
GRANT_COLUMN = "登録/公開"
GRANT_LABEL = "登録"
APPLICATION_LABEL = "公開"
PUBLICATION_FIELDS = "pn,pan,an,grant"
SAME_FAMILY_COLUMN = "同一ファミリ母集団内"
SAME_FAMILY_MARK = "あり"
FAMILY_RANK_COLUMN = "同一ファミリRank"
FAMILY_JUDGMENT_COLUMN = "同一ファミリ判定"
DETAIL_COLUMNS = [
    "起点公報番号",
    "起点Rank",
    "調査種別",
    "詳細",
    "関連元番号",
    "抽出公報番号",
    ACCESSION_COLUMN,
    "国",
    GRANT_COLUMN,
    "母集団内外",
    "母集団Rank",
    "母集団判定",
    SAME_FAMILY_COLUMN,
    FAMILY_JUDGMENT_COLUMN,
    FAMILY_RANK_COLUMN,
]
UNRESOLVED_COLUMNS = ["区分", "起点公報番号", "調査種別", "番号", "理由"]

_TERM_RE = re.compile(r"[^0-9A-Za-z-]")
_COUNTRY_RE = re.compile(r"^[A-Z]{2}$")

ProgressFn = Callable[[str, float], object]


@dataclass
class Options:
    items: list[str]
    citation_granularity: str = GRANULARITY_FAMILY
    citation_categories: list[str] = field(default_factory=lambda: [CATEGORY_CITED, CATEGORY_CITING])
    scope: str = SCOPE_BOTH
    countries: list[str] = field(default_factory=list)
    ranks: list[str] | None = None
    judgments: list[str] | None = None


@dataclass
class SeedInfo:
    row: PopulationRow
    id: str
    pn: str
    pan: str
    an: str


@dataclass
class Result:
    details: list[dict[str, str]]
    unresolved: list[dict[str, str]]
    seed_count: int
    resolved_count: int
    relation_count: int
    warnings: list[str] = field(default_factory=list)


def normalize_countries(values: Iterable[str]) -> list[str]:
    result: list[str] = []
    for value in values:
        code = str(value).strip().upper()
        if _COUNTRY_RE.match(code) and code not in result:
            result.append(code)
    return result


def _term(value: str) -> str:
    return _TERM_RE.sub("", value)


def _chunks(values: list[str], size: int) -> Iterator[list[str]]:
    for start in range(0, len(values), size):
        yield values[start : start + size]


def search_terms(
    client: ApiClient,
    tag: str,
    terms: Iterable[str],
    countries: list[str] | None = None,
    return_fields: str = "pn,pan,an",
    batch_size: int = QUERY_BATCH_SIZE,
) -> Iterator[dict[str, Any]]:
    """tag=(t1 OR t2 ...) を全公報コレクションで検索し、レコードを返す。"""
    unique = list(dict.fromkeys(t for t in (_term(v) for v in terms) if t))
    country_clause = f" AND cc=({' OR '.join(countries)})" if countries else ""
    for chunk in _chunks(unique, batch_size):
        query = f"{tag}=({' OR '.join(chunk)}){country_clause}"
        yield from iter_search_records(client, query, ALL_PUBLICATION_COLLECTIONS, "fld_dwpi", return_fields)


def fetch_documents(
    client: ApiClient, ids: list[str], fields: str, warnings: list[str]
) -> dict[str, dict[str, Any]]:
    docs: dict[str, dict[str, Any]] = {}
    unique = list(dict.fromkeys(ids))
    for chunk in _chunks(unique, DOCUMENTS_BATCH_SIZE):
        remaining = client.download_remaining
        if remaining is not None and remaining < len(chunk):
            warnings.append(
                f"ダウンロード枠の残り（{remaining:,} 件）が不足するため、{len(unique) - len(docs):,} 件の取得を中断しました。"
            )
            break
        data = client.documents(chunk, fields, collections=ALL_PUBLICATION_COLLECTIONS)
        for doc in data.get("body", []) or []:
            if doc.get("id"):
                docs[str(doc["id"])] = doc
    return docs


def seed_document_fields(options: Options) -> str:
    fields = ["pn", "an"]
    if ITEM_LEGAL in options.items:
        fields.append("rpa")
    if ITEM_RELATED in options.items:
        fields.append("racc")
    if ITEM_CITATION in options.items:
        fields += [CITATION_FIELDS[options.citation_granularity][c] for c in options.citation_categories]
    return ",".join(fields)


def resolve_seeds(client: ApiClient, rows: list[PopulationRow]) -> dict[str, SeedInfo]:
    by_norm = {row.pn_norm: row for row in rows}
    infos: dict[str, SeedInfo] = {}
    for rec in search_terms(client, "pn", by_norm.keys()):
        pn = record_value(rec, "pn")
        norm = normalize_pn(pn)
        if norm in by_norm and norm not in infos and rec.get("id"):
            infos[norm] = SeedInfo(
                row=by_norm[norm],
                id=str(rec["id"]),
                pn=clean_pn(pn),
                pan=record_value(rec, "pan"),
                an=record_value(rec, "an"),
            )
    return infos


def find_legal_children(
    client: ApiClient,
    infos: dict[str, SeedInfo],
    seed_docs: dict[str, dict[str, Any]],
    warnings: list[str],
) -> list[Relation]:
    seeds_by_an: dict[str, list[str]] = {}
    for norm, info in infos.items():
        if info.an:
            seeds_by_an.setdefault(normalize_pn(info.an), []).append(norm)

    # 起点と同じ出願の公報は取得済みの起点ドキュメントで判定し、ダウンロード枠を節約する
    candidate_ids: list[str] = []
    for rec in search_terms(client, "rpa", [i.an for i in infos.values() if i.an]):
        if rec.get("id") and normalize_pn(record_value(rec, "an")) not in seeds_by_an:
            candidate_ids.append(str(rec["id"]))

    docs = list(seed_docs.values())
    docs += fetch_documents(client, candidate_ids, "pn,an,rpa", warnings).values()
    relations: list[Relation] = []
    for doc in docs:
        relations += legal_children(doc, seeds_by_an)
    return relations


def extract_relations(
    client: ApiClient,
    infos: dict[str, SeedInfo],
    options: Options,
    warnings: list[str],
    progress: ProgressFn,
) -> tuple[list[Relation], list[str]]:
    progress("起点特許のデータを取得中...", 0.15)
    docs = fetch_documents(client, [i.id for i in infos.values()], seed_document_fields(options), warnings)
    missing = [norm for norm, info in infos.items() if info.id not in docs]

    relations: list[Relation] = []
    for norm, info in infos.items():
        doc = docs.get(info.id)
        if doc is None:
            continue
        if ITEM_LEGAL in options.items:
            relations += legal_parents(norm, doc)
        if ITEM_RELATED in options.items:
            relations += related_accessions(norm, doc)
        if ITEM_CITATION in options.items:
            relations += citations(norm, doc, options.citation_granularity, options.citation_categories)

    if ITEM_LEGAL in options.items:
        progress("分割・継続などの子出願を検索中...", 0.4)
        relations += find_legal_children(client, infos, docs, warnings)
    return list(dict.fromkeys(relations)), missing


@dataclass
class _Publication:
    pn: str
    pan: str
    grant: str = ""  # API の grant 項目（"true" / "false"）。取得できない場合は空


def _publication(rec: dict[str, Any]) -> _Publication:
    return _Publication(clean_pn(record_value(rec, "pn")), record_value(rec, "pan"), record_value(rec, "grant").lower())


def grant_label(pub: _Publication) -> str:
    """API の grant 項目で登録/公開を判定し、取得できない場合は種別コードから推定する。"""
    if pub.grant in ("true", "false"):
        return GRANT_LABEL if pub.grant == "true" else APPLICATION_LABEL
    return GRANT_LABEL if is_grant(pub.pn) else APPLICATION_LABEL


def expand_relations(
    client: ApiClient,
    relations: list[Relation],
    infos: dict[str, SeedInfo],
    countries: list[str],
    progress: ProgressFn,
) -> tuple[list[tuple[Relation, _Publication]], list[Relation]]:
    """関連先を、出力対象国のファミリメンバー公報へ展開する。

    関連先が起点と同じ DWPI ファミリの場合は、ファミリ全体ではなく関連出願自体の公報のみを返す。
    """
    def same_family(rel: Relation, pan: str) -> bool:
        return not pan or pan == infos[rel.seed].pan

    progress("関連先の公報番号を照合中...", 0.55)
    by_pn: dict[str, tuple[str, str]] = {}
    pn_terms = [r.pn for r in relations if r.pn and not r.an and same_family(r, r.pan)]
    for rec in search_terms(client, "pn", pn_terms):
        by_pn.setdefault(normalize_pn(record_value(rec, "pn")), (record_value(rec, "pan"), record_value(rec, "an")))

    targets: dict[Relation, tuple[str, str]] = {}
    for rel in relations:
        pan, an = by_pn.get(normalize_pn(rel.pn), ("", "")) if rel.pn else ("", "")
        targets[rel] = (rel.pan or pan, rel.an or an)

    progress("関連出願の公報を検索中...", 0.65)
    pubs_by_an: dict[str, list[_Publication]] = {}
    an_terms = [an for rel, (pan, an) in targets.items() if an and same_family(rel, pan)]
    for rec in search_terms(client, "an", an_terms, return_fields=PUBLICATION_FIELDS):
        pub = _publication(rec)
        pubs_by_an.setdefault(normalize_pn(record_value(rec, "an")), []).append(pub)

    for rel, (pan, an) in targets.items():
        if not pan:
            pan = next((p.pan for p in pubs_by_an.get(normalize_pn(an), []) if p.pan), "")
            targets[rel] = (pan, an)

    progress("DWPI ファミリを展開中...", 0.75)
    members_by_pan: dict[str, list[_Publication]] = {}
    family_pans = [pan for rel, (pan, _an) in targets.items() if not same_family(rel, pan)]
    for rec in search_terms(client, "pan", family_pans, countries, return_fields=PUBLICATION_FIELDS, batch_size=50):
        pub = _publication(rec)
        members_by_pan.setdefault(pub.pan, []).append(pub)

    hits: list[tuple[Relation, _Publication]] = []
    unresolved: list[Relation] = []
    for rel, (pan, an) in targets.items():
        if not same_family(rel, pan):
            pubs = members_by_pan.get(pan, [])
            # 国指定時に該当国の公報がないのは「該当なし」であり未解決ではない
            if not pubs and not countries:
                unresolved.append(rel)
        elif normalize_pn(an) in pubs_by_an:
            pubs = pubs_by_an[normalize_pn(an)]
        elif rel.pn:
            pubs = [_Publication(rel.pn, pan)]
        else:
            unresolved.append(rel)
            continue
        hits += [(rel, pub) for pub in pubs if not countries or country_of(pub.pn) in countries]
    return hits, unresolved


def build_detail_rows(
    hits: list[tuple[Relation, _Publication]],
    infos: dict[str, SeedInfo],
    population: Population,
    scope: str,
) -> list[dict[str, str]]:
    merged: dict[tuple[str, str, str, str], tuple[Relation, _Publication, list[str]]] = {}
    for rel, pub in hits:
        out_norm = normalize_pn(pub.pn)
        if not out_norm or out_norm == rel.seed:
            continue
        key = (rel.seed, rel.category, rel.detail, out_norm)
        if key not in merged:
            merged[key] = (rel, pub, [rel.ref])
        elif rel.ref not in merged[key][2]:
            merged[key][2].append(rel.ref)

    rows: list[dict[str, str]] = []
    for rel, pub, refs in merged.values():
        inside = population.contains(pub.pn)
        if (scope == SCOPE_INSIDE and not inside) or (scope == SCOPE_OUTSIDE and inside):
            continue
        same_family = not inside and population.contains_family(pub.pan)
        seed = infos[rel.seed].row
        rows.append(
            {
                "起点公報番号": seed.pn,
                "起点Rank": seed.rank,
                "調査種別": rel.category,
                "詳細": rel.detail,
                "関連元番号": "; ".join(refs),
                ACCESSION_COLUMN: pub.pan,
                "抽出公報番号": pub.pn,
                "国": country_of(pub.pn),
                GRANT_COLUMN: grant_label(pub),
                "母集団内外": INSIDE_LABEL if inside else OUTSIDE_LABEL,
                "母集団Rank": ", ".join(population.ranks_of(pub.pn)),
                "母集団判定": ", ".join(population.judgments_of(pub.pn)),
                SAME_FAMILY_COLUMN: SAME_FAMILY_MARK if same_family else "",
                FAMILY_JUDGMENT_COLUMN: ", ".join(population.family_judgments(pub.pan)) if same_family else "",
                FAMILY_RANK_COLUMN: ", ".join(population.family_ranks(pub.pan)) if same_family else "",
            }
        )
    return rows


def run(
    client: ApiClient,
    population: Population,
    options: Options,
    progress: ProgressFn | None = None,
) -> Result:
    report = progress or (lambda _msg, _frac: None)
    warnings: list[str] = []
    seeds = population.seeds(options.ranks, options.judgments)

    report(f"起点特許 {len(seeds):,} 件を照合中...", 0.05)
    infos = resolve_seeds(client, seeds)
    unresolved = [
        {"区分": "起点未収録", "起点公報番号": row.pn, "調査種別": "", "番号": row.pn, "理由": "API で公報が見つかりません"}
        for row in seeds
        if row.pn_norm not in infos
    ]

    relations, missing = extract_relations(client, infos, options, warnings, report)
    for norm in missing:
        row = infos.pop(norm).row
        unresolved.append(
            {"区分": "起点未取得", "起点公報番号": row.pn, "調査種別": "", "番号": row.pn, "理由": "公報データを取得できません"}
        )

    hits, unresolved_relations = expand_relations(client, relations, infos, options.countries, report)
    for rel in unresolved_relations:
        unresolved.append(
            {
                "区分": "関連先未解決",
                "起点公報番号": infos[rel.seed].row.pn,
                "調査種別": f"{rel.category} {rel.detail}",
                "番号": rel.ref,
                "理由": "関連先の公報が見つかりません",
            }
        )

    report("母集団内外を判定中...", 0.95)
    details = build_detail_rows(hits, infos, population, options.scope)
    report("完了", 1.0)
    return Result(
        details=details,
        unresolved=unresolved,
        seed_count=len(seeds),
        resolved_count=len(infos),
        relation_count=len(relations),
        warnings=warnings,
    )

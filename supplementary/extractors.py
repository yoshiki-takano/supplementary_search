"""documents-by-id のレスポンスから関連特許（法的関連・関連出願・引用・被引用）を取り出す。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .numbers import clean_pn, normalize_pn

CATEGORY_LEGAL = "法的関連"
CATEGORY_RELATED = "関連出願"
CATEGORY_CITED = "引用"
CATEGORY_CITING = "被引用"

GRANULARITY_FAMILY = "family"
GRANULARITY_PUBLICATION = "publication"
GRANULARITY_LABELS = {GRANULARITY_FAMILY: "ファミリ単位(DPCI)", GRANULARITY_PUBLICATION: "公報単位"}

# rpa の rpc（ST.36 の INID 6x 相当）。b650/b680/b690 は自出願・仮出願のため対象外
LEGAL_TYPES = {"b610": "追加", "b620": "分割", "b631": "継続", "b632": "一部継続", "b640": "再発行"}

CITATION_FIELDS = {
    GRANULARITY_FAMILY: {CATEGORY_CITED: "dcip", CATEGORY_CITING: "dcipf"},
    GRANULARITY_PUBLICATION: {CATEGORY_CITED: "cip", CATEGORY_CITING: "cipf"},
}


@dataclass(frozen=True)
class Relation:
    seed: str  # 起点の正規化公報番号
    category: str
    detail: str
    ref: str  # API 上の関連元番号（表示用）
    pan: str = ""
    pn: str = ""
    an: str = ""


def items_named(doc: dict[str, Any], name: str) -> list[dict[str, Any]]:
    return [f for f in doc.get("field", []) or [] if f.get("name") == name]


def subfields(item: dict[str, Any]) -> dict[str, str]:
    result: dict[str, str] = {}
    for sub in item.get("field", []) or []:
        name = sub.get("name")
        if name and sub.get("value") is not None and name not in result:
            result[name] = str(sub["value"]).strip()
    return result


def doc_value(doc: dict[str, Any], name: str) -> str:
    items = items_named(doc, name)
    for form in ("orig", "docdb", "dwpi", None):
        for item in items:
            if (form is None or item.get("form") == form) and item.get("value"):
                return str(item["value"]).strip()
    return ""


def legal_entries(doc: dict[str, Any]) -> list[dict[str, str]]:
    """rpa のうち法的関連（分割・継続など）で、自出願以外を参照するもの（form 違いの重複は除く）。"""
    own_an = normalize_pn(doc_value(doc, "an"))
    seen: set[tuple[str, str, str]] = set()
    entries: list[dict[str, str]] = []
    for item in items_named(doc, "rpa"):
        sub = subfields(item)
        rpc = sub.get("rpc", "")[:4]
        ran = sub.get("ran", "")
        if rpc not in LEGAL_TYPES or not ran or normalize_pn(ran) == own_an:
            continue
        key = (rpc, normalize_pn(ran), normalize_pn(sub.get("rcn", "")))
        if key in seen:
            continue
        seen.add(key)
        entries.append({**sub, "type": LEGAL_TYPES[rpc]})
    return entries


def legal_parents(seed: str, doc: dict[str, Any]) -> list[Relation]:
    own_an = normalize_pn(doc_value(doc, "an"))
    relations: list[Relation] = []
    for entry in legal_entries(doc):
        rcn = normalize_pn(entry.get("rcn", ""))
        direction = "親" if not rcn or rcn == own_an else "祖先"
        rpn = clean_pn(entry.get("rpn", ""))
        relations.append(
            Relation(
                seed=seed,
                category=CATEGORY_LEGAL,
                detail=f"{direction}（{entry['type']}）",
                ref=rpn or entry["ran"],
                pn=rpn,
                an=entry["ran"],
            )
        )
    return relations


def legal_children(doc: dict[str, Any], seeds_by_an: dict[str, list[str]]) -> list[Relation]:
    """doc（子候補）の rpa が起点の出願番号を参照していれば、その起点に対する子として返す。"""
    own_an = doc_value(doc, "an")
    own_pn = clean_pn(doc_value(doc, "pn"))
    relations: list[Relation] = []
    for entry in legal_entries(doc):
        seeds = seeds_by_an.get(normalize_pn(entry["ran"]), [])
        rcn = normalize_pn(entry.get("rcn", ""))
        direction = "子" if not rcn or rcn == normalize_pn(own_an) else "子孫"
        for seed in seeds:
            relations.append(
                Relation(
                    seed=seed,
                    category=CATEGORY_LEGAL,
                    detail=f"{direction}（{entry['type']}）",
                    ref=own_pn or own_an,
                    pn=own_pn,
                    an=own_an,
                )
            )
    return relations


def related_accessions(seed: str, doc: dict[str, Any]) -> list[Relation]:
    relations: list[Relation] = []
    for item in items_named(doc, "racc"):
        for member in item.get("field", []) or []:
            # 形式: "種別,,PAN,タイトル"（タイトルにカンマを含むことがある）
            parts = str(member.get("value") or "").split(",", 3)
            if len(parts) < 3 or not parts[2].strip():
                continue
            pan = parts[2].strip()
            kind = parts[0].strip()
            relations.append(
                Relation(
                    seed=seed,
                    category=CATEGORY_RELATED,
                    detail=f"DWPI関連アクセッション（{kind}）" if kind else "DWPI関連アクセッション",
                    ref=pan,
                    pan=pan,
                )
            )
    return relations


def citations(seed: str, doc: dict[str, Any], granularity: str, categories: list[str]) -> list[Relation]:
    relations: list[Relation] = []
    for category in categories:
        field_name = CITATION_FIELDS[granularity][category]
        for item in items_named(doc, field_name):
            sub = subfields(item)
            pn = clean_pn(sub.get("pn", ""))
            pan = sub.get("pan", "")
            if not pn and not pan:
                continue
            relations.append(
                Relation(
                    seed=seed,
                    category=category,
                    detail=GRANULARITY_LABELS[granularity],
                    ref=pn or pan,
                    pan=pan,
                    pn=pn,
                )
            )
    return relations

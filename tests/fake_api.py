"""API をモックしたテスト用のフェイククライアント。"""

from __future__ import annotations

import re
from typing import Any

from supplementary.numbers import normalize_pn

_QUERY_RE = re.compile(r"^(\w+)=\(([^)]*)\)(?: AND cc=\(([^)]*)\))?$")


def pub(pn: str, pan: str, an: str, rpa_refs: tuple[str, ...] = (), grant: str = "") -> dict[str, Any]:
    return {"pn": pn, "pan": pan, "an": an, "rpa_refs": rpa_refs, "grant": grant}


def doc(pub_id: str, pn: str, an: str, **fields: list[dict[str, Any]]) -> dict[str, Any]:
    items: list[dict[str, Any]] = [
        {"name": "pn", "form": "orig", "value": pn},
        {"name": "an", "form": "orig", "value": an},
    ]
    for name, values in fields.items():
        items += [{**v, "name": name} for v in values]
    return {"id": pub_id, "field": items}


def sub(**values: str) -> dict[str, Any]:
    return {"form": "orig", "field": [{"name": k, "value": v} for k, v in values.items()]}


class FakeClient:
    def __init__(self, publications: list[dict[str, Any]], documents: dict[str, dict[str, Any]]) -> None:
        self.publications = publications
        self.docs = documents
        self.download_remaining: int | None = None
        self.downloaded = 0
        self.document_requests: list[list[str]] = []
        self.queries: list[str] = []

    @staticmethod
    def pub_id(p: dict[str, Any]) -> str:
        return p["pn"] + "_ID"

    def search(self, query: str, collections: str, datatype: str, size: int, offset: int = 0, **_: Any):
        self.queries.append(query)
        m = _QUERY_RE.match(query)
        assert m, query
        tag, terms, countries = m.group(1), m.group(2).split(" OR "), m.group(3)
        wanted = {normalize_pn(t) for t in terms}
        allowed = set(countries.split(" OR ")) if countries else None

        def matches(p: dict[str, Any]) -> bool:
            if allowed is not None and p["pn"][:2] not in allowed:
                return False
            if tag == "rpa":
                return any(normalize_pn(r) in wanted for r in p["rpa_refs"])
            return normalize_pn(p[tag]) in wanted

        hits = [p for p in self.publications if matches(p)]
        body = [
            {
                "id": self.pub_id(p),
                "field": [{"name": k, "value": p[k]} for k in ("pn", "pan", "an", "grant") if p[k]],
            }
            for p in hits[offset : offset + size]
        ]
        return {"header": {"found": str(len(hits)), "listref": "ref"}, "body": body}

    def documents(self, ids: list[str], return_fields: str, collections: str = "derwent"):
        self.document_requests.append(list(ids))
        self.downloaded += len(ids)
        return {"header": {}, "body": [self.docs[i] for i in ids if i in self.docs]}

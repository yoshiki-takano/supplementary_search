"""Clarivate Derwent API クライアント（api_calling/dps_query_download.py の ApiClient を移植）。"""

from __future__ import annotations

import time
from typing import Any, Iterator

import requests

BASE_URL = "https://api.clarivate.com"
SEARCH_PATH = "/patents/derwent/search-by-query"
DOCUMENTS_PATH = "/patents/derwent/documents-by-id"
ENV_API_KEY_NAME = "IP_DATA_API"
REQUEST_TIMEOUT_SEC = 120
MAX_RETRIES = 4

SEARCH_PAGE_SIZE = 1000
DOCUMENTS_BATCH_SIZE = 100
QUERY_BATCH_SIZE = 100

ALL_PUBLICATION_COLLECTIONS = (
    "arapps,arutils,apgrants,amgrants,auapps,augrants,auinnov,atapps,atgrants,atutils,bygrants,byutils,"
    "beapps,begrants,brapps,brgrants,brutils,bgapps,bggrants,bgutils,caapps,cagrants,cnapps,cngrants,cnutils,"
    "coapps,crapps,crutils,hrapps,hrgrants,hrutils,cuapps,cugrants,czapps,czgrants,czutils,csgrants,dkapps,"
    "dkgrants,dkutils,epapps,epgrants,eeapps,eegrants,eeutils,eagrants,fiapps,figrants,frapps,frgrants,"
    "gegrants,ddapps,ddgrants,deapps,degrants,deutils,gbapps,gbgrants,grapps,grgrants,gcgrants,hkapps,hkgrants,"
    "hkutils,hugrants,isgrants,inapps,ingrants,idapps,idsimple,ieapps,iegrants,ieutils,ilgrants,itgrants,"
    "jpapps,jpgrants,jputils,krapps,krgrants,krutils,lvgrants,ltgrants,luapps,lugrants,myapps,mygrants,mxapps,"
    "mxgrants,mdgrants,mdutils,mcgrants,mngrants,mnutils,maapps,magrants,nlapps,nlgrants,nzgrants,noapps,"
    "nogrants,oagrants,phapps,phgrants,phutils,plgrants,plutils,ptapps,ptgrants,ptutils,roapps,rogrants,"
    "routils,ruapps,rugrants,ruutils,saapps,sagrants,rsapps,rsgrants,rsutils,sgapps,sggrants,skapps,skgrants,"
    "skutils,sigrants,siutils,zaapps,sugrants,esapps,esgrants,esutils,seapps,segrants,chapps,chgrants,twapps,"
    "twgrants,twutils,thapps,thgrants,thutils,tnapps,trapps,trgrants,trutils,uagrants,uautils,usapps,usgrants,"
    "uyapps,vnapps,vngrants,vnutils,woapps"
)


class ApiClient:
    def __init__(self, api_key: str) -> None:
        self.session = requests.Session()
        self.session.headers.update(
            {"X-ApiKey": api_key, "Content-Type": "application/json", "Accept": "application/json"}
        )
        self.download_remaining: int | None = None
        self.downloaded = 0

    def post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        for attempt in range(MAX_RETRIES + 1):
            try:
                res = self.session.post(f"{BASE_URL}{path}", json=payload, timeout=REQUEST_TIMEOUT_SEC)
            except requests.RequestException as exc:
                if attempt >= MAX_RETRIES:
                    raise RuntimeError(f"API 通信エラー ({path}): {exc}") from exc
                time.sleep(2**attempt)
                continue

            if res.status_code in (429, 500, 502, 503, 504) and attempt < MAX_RETRIES:
                time.sleep(int(res.headers.get("Retry-After", 0) or 0) or 2**attempt)
                continue
            if not res.ok:
                detail = res.text
                try:
                    err = res.json()
                    detail = f"code={err.get('code', '-')}, error={err.get('error') or err.get('message') or err}"
                except ValueError:
                    pass
                raise RuntimeError(f"API リクエスト失敗 [{res.status_code} {res.reason}] ({path}): {detail}")
            return res.json()
        raise RuntimeError(f"API リクエスト失敗 ({path})")

    def search(
        self,
        query: str,
        collections: str,
        datatype: str,
        size: int,
        offset: int = 0,
        return_fields: str = "pn,pan",
        return_listref: bool = False,
        listref: str = "",
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "collections": collections,
            "search-on-datatype": datatype,
            "query": query,
            "return-fields": return_fields,
            "size": max(size, 1),
            "offset": offset,
        }
        if return_listref:
            params["return-listref"] = "true"
        if listref:
            params["listref"] = listref
        return self.post(SEARCH_PATH, {"params": [params]})

    def documents(self, ids: list[str], return_fields: str, collections: str = "derwent") -> dict[str, Any]:
        params = {"collections": collections, "ids": ",".join(ids), "return-fields": return_fields}
        data = self.post(DOCUMENTS_PATH, {"params": [params]})
        self.downloaded += len(ids)
        details = data.get("header", {}).get("download_details", {}) or {}
        for key in ("available_today", "available_this_month", "available_this_year"):
            if isinstance(details.get(key), int):
                self.download_remaining = details[key]
                break
        return data


def parse_found(data: dict[str, Any]) -> int:
    try:
        return int(data.get("header", {}).get("found", 0) or 0)
    except (TypeError, ValueError):
        return 0


def iter_search_records(
    client: ApiClient, query: str, collections: str, datatype: str, return_fields: str
) -> Iterator[dict[str, Any]]:
    """listref でページングしながら検索結果レコードを 1 件ずつ返す。"""
    first = client.search(
        query, collections, datatype, SEARCH_PAGE_SIZE, return_fields=return_fields, return_listref=True
    )
    found = parse_found(first)
    records = first.get("body", []) or []
    yield from records

    listref = str(first.get("header", {}).get("listref", "") or "")
    offset = len(records)
    while offset < found and listref and records:
        page = client.search(
            query,
            collections,
            datatype,
            min(SEARCH_PAGE_SIZE, found - offset),
            offset=offset,
            return_fields=return_fields,
            listref=listref,
        )
        records = page.get("body", []) or []
        yield from records
        offset += len(records)


def field_values(record: dict[str, Any], name: str) -> list[dict[str, Any]]:
    """レコードの field 配列から name に一致する要素を返す。"""
    return [item for item in record.get("field", []) or [] if item.get("name") == name]


def record_value(record: dict[str, Any], name: str) -> str:
    for item in field_values(record, name):
        if item.get("value"):
            return str(item["value"]).strip()
    return ""

"""公報番号の正規化。"""

from __future__ import annotations

import re

_NON_ALNUM_RE = re.compile(r"[^0-9A-Z]")
# 国コード直後の数字の先頭ゼロ（JP07382231B2 → JP7382231B2）
_LEADING_ZERO_RE = re.compile(r"^([A-Z]{2})0+(?=\d)")


def normalize_pn(value: object) -> str:
    """比較用に公報番号を正規化する（大文字化、記号・末尾 _ 除去、先頭ゼロ除去）。"""
    if value is None:
        return ""
    text = _NON_ALNUM_RE.sub("", str(value).strip().upper())
    return _LEADING_ZERO_RE.sub(r"\1", text)


def clean_pn(value: object) -> str:
    """表示用に API の公報番号末尾の '_' を除去する。"""
    return str(value or "").strip().rstrip("_")


def country_of(pn: str) -> str:
    text = normalize_pn(pn)
    return text[:2] if len(text) >= 2 and text[:2].isalpha() else ""


_KIND_RE = re.compile(r"\d([A-Z]\d?)$")
# 公開系の種別コード（A: 公開公報、T: 公表・翻訳文）。それ以外は登録系として扱う
_APPLICATION_KINDS = ("A", "T")


def kind_of(pn: str) -> str:
    m = _KIND_RE.search(normalize_pn(pn))
    return m.group(1) if m else ""


def is_grant(pn: str) -> bool:
    kind = kind_of(pn)
    return bool(kind) and not kind.startswith(_APPLICATION_KINDS)

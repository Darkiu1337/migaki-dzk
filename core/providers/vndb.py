"""VNDB Kana API metadata provider (public JSON, no auth required)."""
from __future__ import annotations

import json
import re

from .base import MetadataProvider, ProviderCapabilities, normalize_result, safe_http_json

VNDB_API_URL = "https://api.vndb.org/kana/vn"
_VNDB_ID_RE = re.compile(r"\b(v\d+)\b", re.IGNORECASE)
_VNDB_URL_RE = re.compile(r"vndb\.org/(v\d+)", re.IGNORECASE)
_BBCODE_RE = re.compile(r"\[/?(?:url|b|i|u|s|spoiler|code|quote)(?:=[^\]]*)?\]", re.IGNORECASE)

_FIELDS = (
    "id, title, alttitle, released, devstatus, description, "
    "image.url, developers.name, tags.name"
)

_DEVSTATUS_MAP = {
    0: "completed",
    1: "ongoing",
    2: "abandoned",
}


def _clean_description(text: str) -> str:
    if not text:
        return ""
    return _BBCODE_RE.sub("", text).strip()


def parse_vndb_vn(item: dict) -> dict:
    vid = str(item.get("id") or "").lower()
    title = str(item.get("title") or item.get("alttitle") or vid).strip()
    devstatus = _DEVSTATUS_MAP.get(item.get("devstatus"), "unknown")
    devs = item.get("developers") or []
    developer = ", ".join(str(d.get("name") or "").strip() for d in devs if isinstance(d, dict) and d.get("name"))
    img = item.get("image") or {}
    cover_url = str(img.get("url") or "").strip() if isinstance(img, dict) else ""
    if cover_url.startswith("//"):
        cover_url = "https:" + cover_url
    tags = [
        str(t.get("name") or "").strip()
        for t in (item.get("tags") or [])
        if isinstance(t, dict) and t.get("name")
    ]
    return normalize_result(
        provider="vndb",
        source_id=vid,
        url=f"https://vndb.org/{vid}" if vid else "",
        title=title,
        version="",
        dev_status=devstatus,
        developer=developer,
        release_date=str(item.get("released") or "").strip(),
        synopsis=_clean_description(str(item.get("description") or "")),
        cover_url=cover_url,
        tags=tags,
    )


def parse_vndb_id(ref: str) -> str:
    raw = str(ref or "").strip()
    m = _VNDB_URL_RE.search(raw)
    if m:
        return m.group(1).lower()
    if re.fullmatch(r"v\d+", raw, re.IGNORECASE):
        return raw.lower()
    return ""


class VndbProvider(MetadataProvider):
    id = "vndb"
    label = "VNDB"
    capabilities = ProviderCapabilities(
        can_search=True,
        can_lookup_id=True,
        can_lookup_url=True,
        can_check_updates=False,
        can_browse=False,
        can_download=False,
        requires_auth=False,
    )

    def match_ref(self, ref: str) -> bool:
        return bool(parse_vndb_id(ref))

    def search(self, query: str, limit: int = 8) -> list[dict]:
        q = str(query or "").strip()
        if not q:
            return []
        payload = json.dumps({
            "filters": ["search", "=", q],
            "fields": _FIELDS,
            "results": max(1, min(20, int(limit))),
        }).encode("utf-8")
        data = safe_http_json(
            VNDB_API_URL,
            method="POST",
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            body=payload,
            provider=self.id,
        )
        results = data.get("results") if isinstance(data, dict) else []
        if not isinstance(results, list):
            return []
        return [parse_vndb_vn(item) for item in results if isinstance(item, dict)]

    def lookup(self, ref: str) -> dict | None:
        vid = parse_vndb_id(ref)
        if not vid:
            m = _VNDB_ID_RE.search(str(ref or ""))
            vid = m.group(1).lower() if m else ""
        if not vid:
            return None
        payload = json.dumps({
            "filters": ["id", "=", vid],
            "fields": _FIELDS,
            "results": 1,
        }).encode("utf-8")
        data = safe_http_json(
            VNDB_API_URL,
            method="POST",
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            body=payload,
            provider=self.id,
        )
        results = data.get("results") if isinstance(data, dict) else []
        if isinstance(results, list) and results and isinstance(results[0], dict):
            return parse_vndb_vn(results[0])
        return None

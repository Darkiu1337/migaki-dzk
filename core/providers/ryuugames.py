"""Ryuugames WordPress REST API metadata provider (public JSON)."""
from __future__ import annotations

import html
import re
import urllib.parse

from .base import (
    MetadataProvider,
    ProviderCapabilities,
    normalize_result,
    safe_http_json,
    strip_html,
)

RYUUGAMES_API_URL = "https://www.ryuugames.com/wp-json/wp/v2/posts"
_RYUU_URL_RE = re.compile(r"https?://(?:www\.)?ryuugames\.com/([^/?#]+)", re.IGNORECASE)
_RJ_RE = re.compile(r"(?<![A-Za-z0-9])((?:RJ|VJ|BJ)\d{6,8})(?![A-Za-z0-9])", re.IGNORECASE)
_VER_RE = re.compile(r"\b(v\d+(?:\.\d+)+[a-z]?)\b", re.IGNORECASE)
_PREFIX_TAG_RE = re.compile(r"^\s*(?:\[(?:eng|raw|jp|jpn|mtl|complete[d]?|win|linux)\]\s*)+", re.IGNORECASE)


def parse_ryuugames_slug(ref: str) -> str:
    m = _RYUU_URL_RE.match(str(ref or "").strip())
    if not m:
        return ""
    slug = m.group(1).strip("/")
    if slug.lower() in ("wp-json", "category", "tag", "page"):
        return ""
    return slug


def parse_ryuugames_post(post: dict) -> dict:
    pid = str(post.get("id") or "")
    raw_title = html.unescape(((post.get("title") or {}).get("rendered") or "")).strip()
    clean_title = _PREFIX_TAG_RE.sub("", raw_title).strip() or raw_title
    link = str(post.get("link") or "").strip()
    slug = str(post.get("slug") or "").strip()
    modified = str(post.get("modified") or "").strip()
    updated_date = modified.split("T", 1)[0] if "T" in modified else modified
    date_str = str(post.get("date") or "").strip()
    release_date = date_str.split("T", 1)[0] if "T" in date_str else date_str

    cover_url = ""
    embedded = post.get("_embedded") or {}
    if isinstance(embedded, dict):
        media = embedded.get("wp:featuredmedia") or []
        if isinstance(media, list) and media and isinstance(media[0], dict):
            cover_url = str(media[0].get("source_url") or "").strip()

    excerpt = html.unescape(strip_html(((post.get("excerpt") or {}).get("rendered") or "")))
    extra = {}
    m_rj = _RJ_RE.search(f"{raw_title} {slug}")
    if m_rj:
        extra["dlsite_code"] = m_rj.group(1).upper()
    m_ver = _VER_RE.search(raw_title)
    version = m_ver.group(1) if m_ver else ""
    dev_status = "completed" if re.search(r"\bcompleted?\b", raw_title, re.IGNORECASE) else "unknown"

    return normalize_result(
        provider="ryuugames",
        source_id=pid or slug,
        url=link,
        title=clean_title,
        version=version,
        dev_status=dev_status,
        developer="",
        release_date=release_date,
        updated_date=updated_date,
        synopsis=excerpt,
        cover_url=cover_url,
        tags=[],
        extra=extra,
    )


class RyuugamesProvider(MetadataProvider):
    id = "ryuugames"
    label = "Ryuugames"
    capabilities = ProviderCapabilities(
        can_search=True,
        can_lookup_id=False,
        can_lookup_url=True,
        can_check_updates=True,
        can_browse=False,
        can_download=False,
        requires_auth=False,
    )

    def match_ref(self, ref: str) -> bool:
        return bool(parse_ryuugames_slug(ref))

    def search(self, query: str, limit: int = 8) -> list[dict]:
        q = str(query or "").strip()
        if not q:
            return []
        qs = urllib.parse.urlencode({
            "search": q,
            "per_page": max(1, min(15, int(limit))),
            "_embed": "1",
        })
        data = safe_http_json(
            f"{RYUUGAMES_API_URL}?{qs}",
            headers={"Accept": "application/json"},
            provider=self.id,
        )
        if not isinstance(data, list):
            return []
        return [parse_ryuugames_post(item) for item in data if isinstance(item, dict)]

    def lookup(self, ref: str) -> dict | None:
        slug = parse_ryuugames_slug(ref)
        if not slug:
            return None
        qs = urllib.parse.urlencode({"slug": slug, "_embed": "1"})
        data = safe_http_json(
            f"{RYUUGAMES_API_URL}?{qs}",
            headers={"Accept": "application/json"},
            provider=self.id,
        )
        if isinstance(data, list) and data and isinstance(data[0], dict):
            return parse_ryuugames_post(data[0])
        return None

    def check_update(self, source: dict) -> dict | None:
        url = str((source or {}).get("url") or "").strip()
        if not url or not parse_ryuugames_slug(url):
            return None
        item = self.lookup(url)
        if not item:
            return None
        return {
            "version": str(item.get("version") or "").strip(),
            "updated_date": str(item.get("updated_date") or "").strip(),
            "title": str(item.get("title") or "").strip(),
            "dev_status": str(item.get("dev_status") or "unknown").strip(),
        }

    def check_source_updates(self, targets: list[tuple[str, dict]]) -> dict[str, dict]:
        import time
        out: dict[str, dict] = {}
        for idx, (gid, src) in enumerate(targets):
            if idx > 0:
                time.sleep(0.35)
            res = self.check_update(src)
            if res:
                out[gid] = res
        return out

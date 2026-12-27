"""Kimochi.info best-effort metadata provider (direct URL lookup via OG/JSON-LD).

`/wp-json` requires authentication (HTTP 401) and search HTML is non-standard,
so Kimochi intentionally supports only pasted direct URLs without bypassing
anti-bot checks.
"""
from __future__ import annotations

import html
import json
import re
import urllib.parse

from .base import (
    MetadataProvider,
    ProviderCapabilities,
    ProviderError,
    normalize_result,
    safe_http_request,
    strip_html,
)

_META_PROP_RE = re.compile(
    r'<meta[^>]+(?:property|name)\s*=\s*(?:"([^"]+)"|\'([^\']+)\')[^>]+content\s*=\s*(?:"([^"]*)"|\'([^\']*)\')',
    re.IGNORECASE,
)
_META_REV_RE = re.compile(
    r'<meta[^>]+content\s*=\s*(?:"([^"]*)"|\'([^\']*)\')[^>]+(?:property|name)\s*=\s*(?:"([^"]+)"|\'([^\']+)\')',
    re.IGNORECASE,
)
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_JSONLD_RE = re.compile(
    r'<script[^>]+type\s*=\s*["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.IGNORECASE | re.DOTALL,
)
_RJ_RE = re.compile(r"(?<![A-Za-z0-9])((?:RJ|VJ|BJ)\d{6,8})(?![A-Za-z0-9])", re.IGNORECASE)
_VER_RE = re.compile(r"\b(v\d+(?:\.\d+)+[a-z]?)\b", re.IGNORECASE)


def is_kimochi_url(ref: str) -> bool:
    try:
        parsed = urllib.parse.urlsplit(str(ref or "").strip())
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    return parsed.scheme.lower() == "https" and (host == "kimochi.info" or host.endswith(".kimochi.info"))


def parse_kimochi_html(page_html: str, url: str) -> dict | None:
    if not page_html:
        return None
    meta: dict[str, str] = {}
    for k1, k2, v1, v2 in _META_PROP_RE.findall(page_html):
        meta.setdefault((k1 or k2).strip().lower(), html.unescape((v1 if k1 else v2).strip()))
    for v1, v2, k1, k2 in _META_REV_RE.findall(page_html):
        meta.setdefault((k1 or k2).strip().lower(), html.unescape((v1 if v1 else v2).strip()))

    title = meta.get("og:title") or ""
    if not title:
        mt = _TITLE_RE.search(page_html)
        if mt:
            title = html.unescape(strip_html(mt.group(1)))
    synopsis = meta.get("og:description") or meta.get("description") or ""
    cover_url = meta.get("og:image") or ""
    updated_date = meta.get("article:modified_time") or ""
    release_date = meta.get("article:published_time") or ""

    for raw_ld in _JSONLD_RE.findall(page_html):
        try:
            ld = json.loads(raw_ld.strip())
        except ValueError:
            continue
        items = ld.get("@graph", [ld]) if isinstance(ld, dict) else (ld if isinstance(ld, list) else [])
        for obj in items:
            if not isinstance(obj, dict):
                continue
            if not title and obj.get("headline"):
                title = str(obj["headline"]).strip()
            if not synopsis and obj.get("description"):
                synopsis = strip_html(str(obj["description"]))
            if not updated_date and obj.get("dateModified"):
                updated_date = str(obj["dateModified"]).strip()
            if not release_date and obj.get("datePublished"):
                release_date = str(obj["datePublished"]).strip()
            if not cover_url and isinstance(obj.get("image"), dict) and obj["image"].get("url"):
                cover_url = str(obj["image"]["url"]).strip()

    if not title or title.lower().startswith("just a moment"):
        return None
    if updated_date and "T" in updated_date:
        updated_date = updated_date.split("T", 1)[0]
    if release_date and "T" in release_date:
        release_date = release_date.split("T", 1)[0]
    if cover_url.startswith("//"):
        cover_url = "https:" + cover_url

    parsed = urllib.parse.urlsplit(url)
    slug = parsed.path.strip("/") or url
    extra = {}
    m_rj = _RJ_RE.search(f"{title} {slug}")
    if m_rj:
        extra["dlsite_code"] = m_rj.group(1).upper()
    m_ver = _VER_RE.search(title)
    version = m_ver.group(1) if m_ver else ""

    return normalize_result(
        provider="kimochi",
        source_id=slug,
        url=url,
        title=title,
        version=version,
        dev_status="unknown",
        release_date=release_date,
        updated_date=updated_date,
        synopsis=synopsis,
        cover_url=cover_url,
        extra=extra,
    )


class KimochiProvider(MetadataProvider):
    id = "kimochi"
    label = "Kimochi.info"
    capabilities = ProviderCapabilities(
        can_search=False,
        can_lookup_id=False,
        can_lookup_url=True,
        can_check_updates=False,
        can_browse=False,
        can_download=False,
        requires_auth=False,
    )

    def match_ref(self, ref: str) -> bool:
        return is_kimochi_url(ref)

    def lookup(self, ref: str) -> dict | None:
        url = str(ref or "").strip()
        if not is_kimochi_url(url):
            raise ProviderError("Provide a direct https://kimochi.info/ URL.", provider=self.id)
        try:
            _status, _headers, data, final_url = safe_http_request(
                url,
                headers={"Accept": "text/html,application/xhtml+xml"},
                max_bytes=1024 * 1024,
                provider=self.id,
            )
        except ProviderError as exc:
            if exc.status_code in (401, 403):
                raise ProviderError(
                    "Kimochi.info blocked this request (HTTP %d)." % exc.status_code,
                    provider=self.id,
                    status_code=exc.status_code,
                ) from exc
            raise
        parsed = parse_kimochi_html(data.decode("utf-8", errors="replace"), final_url)
        if not parsed:
            raise ProviderError(
                "No readable metadata found on this Kimochi.info page.",
                provider=self.id,
            )
        return parsed

"""DLsite product.json metadata provider (public JSON by RJ/VJ/BJ work number)."""
from __future__ import annotations

import re
import urllib.parse

from .base import MetadataProvider, ProviderCapabilities, ProviderError, normalize_result, safe_http_json

_CODE_RE = re.compile(r"(?<![A-Za-z0-9])((?:RJ|VJ|BJ)\d{6,8})(?![A-Za-z0-9])", re.IGNORECASE)
_DLSITE_URL_RE = re.compile(r"dlsite\.com/[^/]+/(?:work|announce)/=/product_id/((?:RJ|VJ|BJ)\d{6,8})", re.IGNORECASE)
_SITE_SECTIONS = ("maniax", "home", "pro")


def parse_dlsite_code(ref: str) -> str:
    raw = str(ref or "").strip()
    m = _DLSITE_URL_RE.search(raw)
    if m:
        return m.group(1).upper()
    if re.fullmatch(r"(?:RJ|VJ|BJ)\d{6,8}", raw, re.IGNORECASE):
        return raw.upper()
    return ""


def _date_only(value: str) -> str:
    s = str(value or "").strip()
    return s.split(" ", 1)[0] if " " in s else s


def parse_dlsite_product(item: dict, *, section: str = "maniax") -> dict:
    workno = str(item.get("workno") or "").upper()
    title = str(item.get("work_name") or item.get("work_name_masked") or workno).strip()
    maker = str(item.get("maker_name") or "").strip()
    img = item.get("image_main") or {}
    cover_url = ""
    if isinstance(img, dict):
        cover_url = str(img.get("url") or "").strip()
        if cover_url.startswith("//"):
            cover_url = "https:" + cover_url
    tags = []
    for g in (item.get("genres") or []):
        if isinstance(g, dict) and g.get("name"):
            tags.append(str(g["name"]).strip())
    work_type = str(item.get("work_type_string") or "").strip()
    if work_type:
        tags.append(work_type)
    url = f"https://www.dlsite.com/{section}/work/=/product_id/{workno}.html" if workno else ""
    extra = {}
    age = str(item.get("age_category_string") or "").strip()
    if age:
        extra["age_category"] = age
    return normalize_result(
        provider="dlsite",
        source_id=workno,
        url=url,
        title=title,
        version="",
        dev_status="completed",  # Published store releases default to completed unless overridden
        developer=maker,
        release_date=_date_only(item.get("regist_date") or ""),
        updated_date=_date_only(item.get("update_date") or ""),
        synopsis=str(item.get("intro_s") or "").strip(),
        cover_url=cover_url,
        tags=tags,
        extra=extra,
    )


class DlsiteProvider(MetadataProvider):
    id = "dlsite"
    label = "DLsite"
    capabilities = ProviderCapabilities(
        can_search=True,
        can_lookup_id=True,
        can_lookup_url=True,
        can_check_updates=True,
        can_browse=False,
        can_download=False,
        requires_auth=False,
    )

    def match_ref(self, ref: str) -> bool:
        return bool(parse_dlsite_code(ref))

    def search(self, query: str, limit: int = 8) -> list[dict]:
        # DLsite product.json is keyed by RJ/VJ/BJ workno.
        m = _CODE_RE.search(str(query or ""))
        if not m:
            return []
        hit = self.lookup(m.group(1))
        return [hit] if hit else []

    def lookup(self, ref: str) -> dict | None:
        code = parse_dlsite_code(ref)
        if not code:
            m = _CODE_RE.search(str(ref or ""))
            code = m.group(1).upper() if m else ""
        if not code:
            return None
        last_err: ProviderError | None = None
        for section in _SITE_SECTIONS:
            qs = urllib.parse.urlencode({"workno": code, "locale": "en_US"})
            url = f"https://www.dlsite.com/{section}/api/=/product.json?{qs}"
            try:
                data = safe_http_json(
                    url,
                    headers={"Accept": "application/json"},
                    provider=self.id,
                )
            except ProviderError as exc:
                last_err = exc
                continue
            if isinstance(data, list) and data and isinstance(data[0], dict):
                return parse_dlsite_product(data[0], section=section)
        if last_err:
            raise last_err
        return None

    def check_update(self, source: dict) -> dict | None:
        ref = str((source or {}).get("id") or (source or {}).get("url") or "").strip()
        if not ref:
            return None
        item = self.lookup(ref)
        if not item:
            return None
        return {
            "version": "",  # DLsite product.json has update_date only; never write ISO date into latest_version.
            "updated_date": str(item.get("updated_date") or "").strip()[:10],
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

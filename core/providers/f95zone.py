"""F95zone two-tier metadata provider.

Tier 1 (public, zero auth): batch version check via `checker.php`.
Tier 2 (optional user-supplied session cookie stored in `provider_auth.json`
with mode 0600): search and metadata lookup via `latest_data.php`.

Thread HTML pages (`/threads/<id>/`) sit behind Cloudflare verification and are
never fetched or bypassed.
"""
from __future__ import annotations

import re
import urllib.parse

from . import auth
from .base import (
    MetadataProvider,
    ProviderCapabilities,
    ProviderError,
    normalize_result,
    safe_http_json,
)

F95_CHECKER_URL = "https://f95zone.to/sam/checker.php"
F95_LATEST_URL = "https://f95zone.to/sam/latest_alpha/latest_data.php"
F95_LATEST_REFERER = "https://f95zone.to/sam/latest_alpha/"
CHECKER_CHUNK_SIZE = 50

_THREAD_URL_RE = re.compile(r"f95zone\.to/threads/(?:[^/?#]*\.)?(\d+)", re.IGNORECASE)


def parse_thread_id(ref: str) -> str:
    raw = str(ref or "").strip()
    m = _THREAD_URL_RE.search(raw)
    if m:
        return m.group(1)
    if re.fullmatch(r"\d{2,10}", raw):
        return raw
    return ""


def _map_prefixes_to_dev_status(prefixes) -> str:
    if not isinstance(prefixes, list):
        return "unknown"
    joined = " ".join(str(p).lower() for p in prefixes)
    if "completed" in joined:
        return "completed"
    if "abandoned" in joined:
        return "abandoned"
    if "on hold" in joined or "onhold" in joined:
        return "on_hold"
    if prefixes:
        return "ongoing"
    return "unknown"


def parse_f95_latest_item(item: dict) -> dict:
    tid = str(item.get("thread_id") or "").strip()
    title = str(item.get("title") or "").strip()
    creator = str(item.get("creator") or "").strip()
    version = str(item.get("version") or "").strip()
    cover = str(item.get("cover") or "").strip()
    if cover.startswith("//"):
        cover = "https:" + cover
    prefixes = item.get("prefixes")
    prefix_labels = [str(p).strip() for p in prefixes if str(p).strip()] if isinstance(prefixes, list) else []
    tags = []
    raw_tags = item.get("tags")
    if isinstance(raw_tags, list):
        tags = [str(t).strip() for t in raw_tags if str(t).strip()]
    dev_status = _map_prefixes_to_dev_status(prefix_labels)
    extra = {}
    if prefix_labels:
        extra["prefixes"] = prefix_labels
    return normalize_result(
        provider="f95zone",
        source_id=tid,
        url=f"https://f95zone.to/threads/{tid}/" if tid else "",
        title=title,
        version=version,
        dev_status=dev_status,
        developer=creator,
        updated_date=str(item.get("date") or "").strip(),
        cover_url=cover,
        tags=tags,
        extra=extra,
    )


def parse_checker_payload(payload: object) -> dict[str, str]:
    if not isinstance(payload, dict) or payload.get("status") != "ok":
        return {}
    msg = payload.get("msg")
    if not isinstance(msg, dict):
        return {}
    out: dict[str, str] = {}
    for k, v in msg.items():
        tid = str(k).strip()
        ver = str(v or "").strip()
        if tid and ver and ver.lower() != "unknown":
            out[tid] = ver
    return out


class F95zoneProvider(MetadataProvider):
    id = "f95zone"
    label = "F95zone"
    capabilities = ProviderCapabilities(
        can_search=True,
        can_lookup_id=True,
        can_lookup_url=True,
        can_check_updates=True,
        can_browse=False,
        can_download=False,
        requires_auth=True,  # Search/metadata requires optional cookie; check_updates is public.
    )

    def match_ref(self, ref: str) -> bool:
        raw = str(ref or "").strip()
        return bool(_THREAD_URL_RE.search(raw))

    def _auth_headers(self) -> dict[str, str]:
        cookie = auth.get_provider_cookie(self.id)
        if not cookie:
            raise ProviderError(
                "F95zone session cookie is not configured. Add it in Settings to search F95zone.",
                provider=self.id,
                status_code=403,
            )
        return {
            "Accept": "application/json",
            "Referer": F95_LATEST_REFERER,
            "Cookie": cookie,
        }

    def check_updates(self, thread_ids: list[str]) -> dict[str, str]:
        """Public Tier 1 batch version check via checker.php (no cookie needed)."""
        clean_ids = []
        seen = set()
        for raw in thread_ids:
            tid = parse_thread_id(raw)
            if tid and tid not in seen:
                seen.add(tid)
                clean_ids.append(tid)
        if not clean_ids:
            return {}
        merged: dict[str, str] = {}
        for i in range(0, len(clean_ids), CHECKER_CHUNK_SIZE):
            chunk = clean_ids[i:i + CHECKER_CHUNK_SIZE]
            qs = urllib.parse.urlencode({"threads": ",".join(chunk)})
            data = safe_http_json(
                f"{F95_CHECKER_URL}?{qs}",
                headers={"Accept": "application/json"},
                provider=self.id,
            )
            merged.update(parse_checker_payload(data))
        return merged

    def _latest_query(self, params: dict) -> list[dict]:
        headers = self._auth_headers()
        qs = urllib.parse.urlencode(params)
        try:
            payload = safe_http_json(
                f"{F95_LATEST_URL}?{qs}",
                headers=headers,
                provider=self.id,
            )
        except ProviderError as exc:
            if exc.status_code in (401, 403):
                raise ProviderError(
                    "F95zone session expired. Update the cookie in Settings.",
                    provider=self.id,
                    status_code=exc.status_code,
                ) from exc
            raise
        if not isinstance(payload, dict):
            return []
        if payload.get("status") != "ok":
            msg = str(payload.get("msg") or "")
            if "logged in" in msg.lower():
                raise ProviderError(
                    "F95zone session expired. Update the cookie in Settings.",
                    provider=self.id,
                    status_code=403,
                )
            raise ProviderError(msg or "F95zone returned an error.", provider=self.id)
        msg_obj = payload.get("msg")
        rows = msg_obj.get("data") if isinstance(msg_obj, dict) else []
        if not isinstance(rows, list):
            return []
        return [parse_f95_latest_item(item) for item in rows if isinstance(item, dict)]

    def search(self, query: str, limit: int = 8) -> list[dict]:
        q = str(query or "").strip()
        if not q:
            return []
        return self._latest_query({
            "cmd": "list",
            "cat": "games",
            "search": q,
            "page": 1,
            "rows": max(1, min(30, int(limit))),
            "sort": "date",
        })

    def lookup(self, ref: str) -> dict | None:
        tid = parse_thread_id(ref)
        if not tid:
            return None
        # Tier 1 fallback if no cookie: return version-only result from checker.php.
        if not auth.get_provider_cookie(self.id):
            versions = self.check_updates([tid])
            ver = versions.get(tid, "")
            return normalize_result(
                provider=self.id,
                source_id=tid,
                url=f"https://f95zone.to/threads/{tid}/",
                title="",
                version=ver,
                dev_status="unknown",
            )
        results = self._latest_query({
            "cmd": "list",
            "cat": "games",
            "search": tid,
            "page": 1,
            "rows": 10,
            "sort": "date",
        })
        for r in results:
            if r.get("id") == tid:
                return r
        # Fall back to checker.php for exact version when latest_data doesn't match ID search.
        versions = self.check_updates([tid])
        return normalize_result(
            provider=self.id,
            source_id=tid,
            url=f"https://f95zone.to/threads/{tid}/",
            title="",
            version=versions.get(tid, ""),
            dev_status="unknown",
        )

    def test_connection(self) -> dict:
        self._latest_query({
            "cmd": "list",
            "cat": "games",
            "page": 1,
            "rows": 1,
            "sort": "date",
        })
        return {"ok": True, "provider": self.id}

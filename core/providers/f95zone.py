"""F95zone two-tier metadata provider.

Tier 1 (public, zero auth): batch version check via `checker.php`.
Tier 2 (optional user-supplied session cookie stored in `provider_auth.json`
with mode 0600): search and metadata lookup via `latest_data.php`.

Thread HTML pages (`/threads/<id>/`) sit behind Cloudflare verification and are
never fetched or bypassed.
"""
from __future__ import annotations

import re
import threading
import time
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
F95_MIN_INTERVAL = 0.75

_F95_RATE_LOCK = threading.Lock()
_F95_LAST_REQ = 0.0

_THREAD_URL_RE = re.compile(r"f95zone\.to/threads/(?:[^/?#]*\.)?(\d+)", re.IGNORECASE)

# MySQL/InnoDB FULLTEXT stopwords + common 1-2 char words that make latest_data.php return [].
_F95_STOPWORDS = frozenset({
    "a", "about", "all", "an", "and", "are", "as", "at", "be", "been", "but", "by",
    "can", "com", "de", "en", "for", "from", "go", "had", "has", "have", "her", "his",
    "how", "i", "in", "into", "is", "it", "its", "just", "la", "more", "my", "not",
    "of", "on", "only", "or", "our", "out", "over", "some", "such", "than", "that",
    "the", "them", "then", "they", "this", "to", "und", "very", "was", "were", "what",
    "when", "where", "who", "will", "with", "www", "you", "your",
})

UK_US_SPELLING: dict[str, str] = {
    "neighbourhood": "neighborhood",
    "colour": "color",
    "favour": "favor",
    "honour": "honor",
    "armour": "armor",
    "saviour": "savior",
    "rumour": "rumor",
    "humour": "humor",
    "flavour": "flavor",
    "behaviour": "behavior",
    "centre": "center",
    "theatre": "theater",
    "defence": "defense",
    "licence": "license",
    "grey": "gray",
}

_F95_POSSESSIVE_RE = re.compile(r"['’]s\b", re.IGNORECASE)
_F95_NON_WORD_RE = re.compile(r"[^A-Za-z0-9\u3040-\u30ff\u4e00-\u9faf]+")
_F95_CJK_RE = re.compile(r"[\u3040-\u30ff\u4e00-\u9faf]")


def _is_cjk_token(tok: str) -> bool:
    return bool(_F95_CJK_RE.search(tok))


def sanitize_f95_query(query: str) -> list[str]:
    """Return MySQL FULLTEXT-safe tokens for F95zone `latest_data.php`."""
    raw = str(query or "").strip()
    if not raw:
        return []
    cleaned = _F95_POSSESSIVE_RE.sub("", raw)
    cleaned = _F95_NON_WORD_RE.sub(" ", cleaned)
    raw_tokens = [t for t in cleaned.split() if t]
    tokens: list[str] = []
    for tok in raw_tokens:
        low = tok.lower()
        if low in _F95_STOPWORDS:
            continue
        if _is_cjk_token(tok):
            if len(tok) >= 2:
                tokens.append(tok)
        elif len(tok) >= 3:
            tokens.append(tok)
    if tokens:
        return tokens
    fallback = [t for t in raw_tokens if t.lower() not in _F95_STOPWORDS and len(t) >= 2]
    return fallback if fallback else ([raw] if raw else [])


def _f95_fallback_queries(tokens: list[str], primary: str) -> list[str]:
    """Build at most 2 deduplicated fallback queries when primary returns []."""
    cands: list[str] = []
    seen = {primary.lower()}

    def _add(q: str) -> None:
        s = str(q or "").strip()
        key = s.lower()
        if s and key not in seen:
            seen.add(key)
            cands.append(s)

    # 1. UK -> US spelling normalization.
    us_tokens = [
        (UK_US_SPELLING[t.lower()].capitalize() if t[:1].isupper() else UK_US_SPELLING[t.lower()])
        if t.lower() in UK_US_SPELLING else t
        for t in tokens
    ]
    if [t.lower() for t in us_tokens] != [t.lower() for t in tokens]:
        _add(" ".join(us_tokens))

    # 2. Glued CamelCase form (e.g. "Rule Universe" -> "RuleUniverse").
    if 2 <= len(us_tokens) <= 3:
        _add("".join(us_tokens))

    # 3. Reduced token queries for bloated subtitles or extra words.
    if len(us_tokens) >= 3:
        _add(" ".join(us_tokens[:2]))
        longest = sorted(enumerate(us_tokens), key=lambda p: (-len(p[1]), p[0]))[:2]
        longest_ordered = [tok for _, tok in sorted(longest, key=lambda p: p[0])]
        _add(" ".join(longest_ordered))

    # 4. Prefix / suffix fallback for glued lowercase folder names (e.g. "summertimesaga", "goodluke").
    if len(us_tokens) == 1:
        tok = us_tokens[0]
        if tok.isascii() and tok.isalpha() and len(tok) >= 8:
            if len(tok) > 8:
                _add(tok[:8])
            suffix_len = 4 if len(tok) == 8 else 5
            _add(tok[-suffix_len:])

    return cands[:2]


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

    def _pace_request(self) -> None:
        global _F95_LAST_REQ
        if F95_MIN_INTERVAL <= 0:
            return
        with _F95_RATE_LOCK:
            now = time.monotonic()
            wait = F95_MIN_INTERVAL - (now - _F95_LAST_REQ)
            if wait > 0:
                time.sleep(wait)
            _F95_LAST_REQ = time.monotonic()

    def _latest_query(self, params: dict) -> list[dict]:
        headers = self._auth_headers()
        qs = urllib.parse.urlencode(params)
        url = f"{F95_LATEST_URL}?{qs}"
        payload = None
        for attempt in range(2):
            self._pace_request()
            try:
                payload = safe_http_json(url, headers=headers, provider=self.id)
                break
            except ProviderError as exc:
                if exc.status_code in (401, 403):
                    raise ProviderError(
                        "F95zone session expired. Update the cookie in Settings.",
                        provider=self.id,
                        status_code=exc.status_code,
                    ) from exc
                if exc.status_code == 429:
                    if attempt == 0 and F95_MIN_INTERVAL > 0:
                        wait = min(max(exc.retry_after or 5.0, 2.0), 30.0)
                        time.sleep(wait)
                        continue
                    raise ProviderError(
                        "F95zone rate limit reached (HTTP 429). Try again in a minute.",
                        provider=self.id,
                        status_code=429,
                        retry_after=exc.retry_after,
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

    def search(self, query: str, limit: int = 8, *, allow_fallback: bool = True) -> list[dict]:
        q = str(query or "").strip()
        if not q:
            return []
        tokens = sanitize_f95_query(q)
        primary = " ".join(tokens) if tokens else q
        rows = self._latest_query({
            "cmd": "list",
            "cat": "games",
            "search": primary,
            "page": 1,
            "rows": 30,
            "sort": "likes",
        })
        if allow_fallback and not rows and tokens:
            for fb in _f95_fallback_queries(tokens, primary):
                rows = self._latest_query({
                    "cmd": "list",
                    "cat": "games",
                    "search": fb,
                    "page": 1,
                    "rows": 30,
                    "sort": "likes",
                })
                if rows:
                    break
        return rows[:max(1, min(30, int(limit)))]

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

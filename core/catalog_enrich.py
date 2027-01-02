"""Automatic metadata enrichment pipeline for Migaki's game catalog (E6).

Default provider preference order:
    f95zone -> ryuugames -> dlsite -> kimochi

Icon policy:
    Use a genuine local game icon whenever available (including preserving a
    previously cached genuine local icon when the folder is temporarily absent
    or `icoextract` is unavailable); otherwise download the provider's cover
    image and promote it to the game's library icon.

Name policy:
    Update the display name with the canonical provider title when a confident
    match is found, preserving the original name in `catalog.original_name`.
"""
from __future__ import annotations

from datetime import datetime, timezone
from difflib import SequenceMatcher
import os
import re
import shutil
import time

from . import catalog_local, icons, library, store
from .providers import auth, base, covers, dlsite, f95zone, kimochi, registry

DEFAULT_ENRICH_ORDER = ("f95zone", "ryuugames", "dlsite", "kimochi")
MATCH_THRESHOLD = 0.78

_STOPWORDS = frozenset({
    "the", "of", "a", "an", "in", "to", "my", "and", "or", "for", "with", "on", "at", "by", "from",
})
_GENERIC_TITLES = frozenset({
    "game", "rpg", "test", "project", "untitled", "novel", "visual novel", "demo", "play", "start",
})
_ROMAN_NUMERALS = {
    "ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7", "viii": "8", "ix": "9", "x": "10",
}
_SUBTITLE_SEP_RE = re.compile(r"\s*(?:[~–—:]|\s-\s)\s*")
_BRACKET_RE = re.compile(r"\[[^\]]*\]|\([^\)]*\)")
_VER_CLEAN_RE = re.compile(r"\b(?:v|ver\.?)\s*\d+(?:\.\d+)*[a-z]?\b|\b\d+\.\d+(?:\.\d+)*[a-z]?\b", re.IGNORECASE)
_NON_ALNUM_RE = re.compile(r"[^a-z0-9\u3040-\u30ff\u4e00-\u9faf]+")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]+")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _clean_ctrl(text: str) -> str:
    return _CTRL_RE.sub(" ", str(text or "")).strip()


def _normalize_for_match(text: str) -> str:
    s = str(text or "").lower().replace("’", "'")
    s = _BRACKET_RE.sub(" ", s)
    s = _VER_CLEAN_RE.sub(" ", s)
    s = re.sub(
        r"\b(?:eng|english|raw|jp|jpn|mtl|ai\s*tl|uncensored|decensored|cracked|patch|win|linux|mac|pc|full|demo)\b",
        " ",
        s,
    )
    s = _NON_ALNUM_RE.sub(" ", s)
    toks = [f95zone.UK_US_SPELLING.get(t, t) for t in s.split()]
    return " ".join(toks).strip()


def _significant_tokens(norm: str) -> list[str]:
    toks = [t for t in norm.split() if t and t not in _STOPWORDS]
    return toks if toks else norm.split()


def _sequel_numbers(norm: str) -> tuple[str, ...]:
    """Extract normalized sequel/part numbers (Arabic or Roman >= II)."""
    nums: list[str] = []
    for tok in norm.split():
        if tok.isdigit() and len(tok) <= 2:
            nums.append(str(int(tok)))
        elif tok in _ROMAN_NUMERALS:
            nums.append(_ROMAN_NUMERALS[tok])
    return tuple(nums)


def _score_pair(query: str, candidate: str) -> float:
    nq = _normalize_for_match(query)
    nc = _normalize_for_match(candidate)
    if not nq or not nc:
        return 0.0
    if nq in _GENERIC_TITLES or nc in _GENERIC_TITLES:
        return 0.0
    if nq == nc:
        return 0.98

    sq = nq.replace(" ", "")
    sc = nc.replace(" ", "")
    if sq and sq == sc and len(sq) >= 5:
        return 0.94

    # Reject mismatched or one-sided sequel/part numbers (e.g. "Amakano" vs "Amakano 2", "Part 1" vs "Part 2").
    q_nums = _sequel_numbers(nq)
    c_nums = _sequel_numbers(nc)
    if q_nums != c_nums:
        return 0.0

    # Subtitle prefix match requires at least 2 significant tokens (prevents "Summer" -> "Summer: The Lost Island").
    q_toks = _significant_tokens(nq)
    cand_main = _normalize_for_match(_SUBTITLE_SEP_RE.split(str(candidate or ""), 1)[0])
    if cand_main and (cand_main == nq or (len(sq) >= 5 and cand_main.replace(" ", "") == sq)):
        if len(q_toks) >= 2:
            return 0.90

    # Contiguous word-boundary match requires >= 2 tokens and high length ratio.
    if len(q_toks) >= 2 and (f" {nq} " in f" {nc} " or f" {nc} " in f" {nq} "):
        ratio = min(len(nq), len(nc)) / max(len(nq), len(nc))
        if ratio >= 0.72:
            return 0.85

    c_toks = _significant_tokens(nc)
    if not q_toks or not c_toks:
        return 0.0
    q_set = set(q_toks)
    c_set = set(c_toks)
    overlap = len(q_set & c_set)
    if overlap == 0:
        return 0.0
    if len(q_set) >= 2 and overlap < 2:
        return 0.0
    if len(q_set) == 1 and len(next(iter(q_set))) < 5:
        return 0.0

    seq_ratio = max(SequenceMatcher(None, nq, nc).ratio(), SequenceMatcher(None, sq, sc).ratio())
    precision = overlap / len(c_set)
    recall = overlap / len(q_set)
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    score = 0.55 * f1 + 0.45 * seq_ratio
    if overlap == len(q_set) and len(q_set) >= 2 and recall == 1.0 and precision >= 0.67:
        score = max(score, 0.82)
    return round(score, 4)


def score_title_match(query_titles: list[str] | str, candidate_title: str) -> float:
    """Return confidence in [0.0, 1.0] for matching *candidate_title* against query titles."""
    titles = [query_titles] if isinstance(query_titles, str) else list(query_titles)
    best = 0.0
    for q in titles:
        if not str(q or "").strip():
            continue
        sc = _score_pair(q, candidate_title)
        if sc > best:
            best = sc
    return best


def _linked_source_map(game: dict) -> dict[str, dict]:
    out: dict[str, dict] = {}
    cat = game.get("catalog") if isinstance(game.get("catalog"), dict) else {}
    for src in (cat.get("sources") or []):
        if isinstance(src, dict):
            prov = str(src.get("provider") or "").strip().lower()
            if prov and prov not in out:
                out[prov] = src
    return out


def _dedupe_titles(items: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in items:
        s = _clean_ctrl(raw)
        if not s:
            continue
        if _normalize_for_match(s) in _GENERIC_TITLES:
            continue
        key = s.lower()
        if key not in seen:
            seen.add(key)
            out.append(s)
    return out


def _pick_best_candidate(
    titles: list[str],
    candidates: list[dict],
    threshold: float = MATCH_THRESHOLD,
    detected_developer: str = "",
) -> tuple[dict | None, float]:
    best_item = None
    best_score = 0.0
    dev_norm = _normalize_for_match(detected_developer) if detected_developer else ""
    for item in candidates:
        cand_title = str(item.get("title") or "").strip()
        if not cand_title:
            continue
        sc = score_title_match(titles, cand_title)
        if dev_norm and sc > 0.0:
            cand_dev = _normalize_for_match(str(item.get("developer") or ""))
            if cand_dev and (dev_norm in cand_dev or cand_dev in dev_norm):
                sc = min(0.99, round(sc + 0.05, 4))
        if sc > best_score:
            best_score = sc
            best_item = item
    if best_item is not None and best_score >= threshold:
        return best_item, best_score
    return None, best_score


def resolve_best_metadata(
    game: dict,
    gid: str = "",
    *,
    provider_order: tuple[str, ...] | list[str] | None = None,
    threshold: float = MATCH_THRESHOLD,
    f95_has_cookie: bool | None = None,
    prechecked_f95_versions: dict[str, str] | None = None,
) -> dict:
    """Search providers in preference order and return the best confident match."""
    order = tuple(str(p).strip().lower() for p in (provider_order or DEFAULT_ENRICH_ORDER) if str(p).strip())
    path = str(game.get("path") or "")
    runner = str(game.get("runner") or "proton")
    name = str(game.get("name") or gid)

    local_hints = catalog_local.detect_local_metadata(path=path, runner=runner, name=name)
    acronym_title = str(local_hints.get("acronym_title") or "").strip()
    detected_developer = str(local_hints.get("detected_developer") or "").strip()
    local_f95_tid = str(local_hints.get("f95_thread_id") or "").strip()
    engine_title = str(local_hints.get("engine_title") or "").strip()
    engine_main = ""
    if len(engine_title) > 45:
        split_main = _SUBTITLE_SEP_RE.split(engine_title, 1)[0].strip()
        if split_main and split_main != engine_title:
            engine_main = split_main
    titles = _dedupe_titles([
        acronym_title,
        engine_title,
        engine_main,
        local_hints.get("exe_title", ""),
        local_hints.get("name_title", ""),
        local_hints.get("clean_title", ""),
        name,
    ])
    text_query = titles[0] if titles else ""
    if local_hints.get("dlsite_code") and text_query.upper() == local_hints["dlsite_code"].upper():
        text_query = next((t for t in titles if t.upper() != local_hints["dlsite_code"].upper()), "")
    search_queries = _dedupe_titles([
        acronym_title,
        engine_main or engine_title,
        local_hints.get("exe_title", ""),
        local_hints.get("name_title", ""),
        local_hints.get("clean_title", ""),
        text_query,
    ])

    linked = _linked_source_map(game)
    dlsite_code = str(local_hints.get("dlsite_code") or "").strip().upper()
    if not dlsite_code and "dlsite" in linked:
        dlsite_code = dlsite.parse_dlsite_code(linked["dlsite"].get("id") or linked["dlsite"].get("url") or "")

    if f95_has_cookie is None:
        f95_has_cookie = bool(auth.get_provider_cookie("f95zone"))
    f95_version_only = ""
    errors: dict[str, str] = {}
    notes: list[str] = []

    for pid in order:
        prov = registry.get_provider(pid)
        if prov is None:
            continue
        try:
            if pid == "f95zone":
                f95_src = linked.get("f95zone")
                tid = f95zone.parse_thread_id((f95_src.get("id") or f95_src.get("url") or "") if f95_src else "")
                if not tid and local_f95_tid:
                    tid = f95zone.parse_thread_id(local_f95_tid)
                if tid and f95_has_cookie:
                    hit = prov.lookup(tid)
                    if hit and hit.get("title"):
                        return {"match": hit, "score": 1.0, "provider": pid, "local_hints": local_hints, "errors": errors, "notes": notes, "f95_version": hit.get("version", "")}
                    # Keep the linked thread's version; never replace a linked tid via generic text search.
                    if hit and hit.get("version"):
                        f95_version_only = str(hit["version"]).strip()
                    notes.append("f95zone_version_only")
                    continue
                elif tid:
                    if prechecked_f95_versions is not None:
                        f95_version_only = prechecked_f95_versions.get(tid, "")
                    else:
                        vers = prov.check_updates([tid])
                        f95_version_only = vers.get(tid, "")
                    notes.append("f95zone_version_only")
                    continue
                if not f95_has_cookie:
                    notes.append("f95zone_no_cookie")
                    continue
                f95_queries: list[str] = []
                seen_sanitized: set[tuple[str, ...]] = set()
                for q in search_queries:
                    toks = f95zone.sanitize_f95_query(q)
                    if not toks:
                        continue
                    key = tuple(t.lower() for t in toks)
                    if key not in seen_sanitized:
                        seen_sanitized.add(key)
                        f95_queries.append(q)
                    if len(f95_queries) >= 2:
                        break
                for qi, q in enumerate(f95_queries):
                    hits = prov.search(q, limit=30, allow_fallback=(qi == 0))
                    best, sc = _pick_best_candidate(titles, hits, threshold=threshold, detected_developer=detected_developer)
                    if best:
                        return {"match": best, "score": sc, "provider": pid, "local_hints": local_hints, "errors": errors, "notes": notes, "f95_version": best.get("version", "")}

            elif pid == "ryuugames":
                ry_src = linked.get("ryuugames")
                if ry_src and ry_src.get("url"):
                    hit = prov.lookup(ry_src["url"])
                    if hit and hit.get("title"):
                        return {"match": hit, "score": 1.0, "provider": pid, "local_hints": local_hints, "errors": errors, "notes": notes, "f95_version": f95_version_only}
                for q in search_queries[:2]:
                    if len(_normalize_for_match(q)) < 4:
                        continue
                    hits = prov.search(q, limit=6)
                    best, sc = _pick_best_candidate(titles, hits, threshold=threshold, detected_developer=detected_developer)
                    if best:
                        return {"match": best, "score": sc, "provider": pid, "local_hints": local_hints, "errors": errors, "notes": notes, "f95_version": f95_version_only}

            elif pid == "dlsite":
                if dlsite_code:
                    hit = prov.lookup(dlsite_code)
                    if hit and hit.get("title"):
                        return {"match": hit, "score": 1.0, "provider": pid, "local_hints": local_hints, "errors": errors, "notes": notes, "f95_version": f95_version_only}
                else:
                    notes.append("dlsite_no_code")

            elif pid == "kimochi":
                ki_src = linked.get("kimochi")
                if ki_src and ki_src.get("url") and kimochi.is_kimochi_url(ki_src["url"]):
                    hit = prov.lookup(ki_src["url"])
                    if hit and hit.get("title"):
                        return {"match": hit, "score": 1.0, "provider": pid, "local_hints": local_hints, "errors": errors, "notes": notes, "f95_version": f95_version_only}
                else:
                    notes.append("kimochi_no_url")

            else:
                if prov.capabilities.can_search and text_query:
                    hits = prov.search(text_query, limit=6)
                    best, sc = _pick_best_candidate(titles, hits, threshold=threshold)
                    if best:
                        return {"match": best, "score": sc, "provider": pid, "local_hints": local_hints, "errors": errors, "notes": notes, "f95_version": f95_version_only}
        except base.ProviderError as exc:
            errors[pid] = str(exc)
        except Exception as exc:
            errors[pid] = f"Unexpected error: {exc}"

    return {
        "match": None,
        "score": 0.0,
        "provider": "",
        "local_hints": local_hints,
        "errors": errors,
        "notes": notes,
        "f95_version": f95_version_only,
    }


def _upsert_source(sources: list, hit: dict) -> list[dict]:
    out = [dict(s) for s in sources if isinstance(s, dict)]
    prov = str(hit.get("provider") or "manual").strip().lower()
    src_id = _clean_ctrl(hit.get("id") or "")
    url = _clean_ctrl(hit.get("url") or "")
    extra = dict(hit.get("extra")) if isinstance(hit.get("extra"), dict) else {}
    cover_url = _clean_ctrl(hit.get("cover_url") or "")
    if cover_url:
        extra["cover_url"] = cover_url
    entry = {
        "provider": prov,
        "id": src_id,
        "url": url,
        "title": _clean_ctrl(hit.get("title") or ""),
        "version": _clean_ctrl(hit.get("version") or ""),
        "dev_status": str(hit.get("dev_status") or "unknown").strip() or "unknown",
        "synced_at": _clean_ctrl(hit.get("synced_at") or _utc_now_iso()),
        "extra": extra,
    }
    for i, existing in enumerate(out):
        if existing.get("provider") == prov and (
            (src_id and existing.get("id") == src_id) or (url and existing.get("url") == url)
        ):
            merged_extra = dict(existing.get("extra")) if isinstance(existing.get("extra"), dict) else {}
            merged_extra.update(extra)
            entry["extra"] = merged_extra
            out[i] = entry
            return out
    out.append(entry)
    return out


def apply_enrichment(
    game: dict,
    gid: str,
    local_hints: dict,
    match: dict | None,
    *,
    f95_version: str = "",
    update_name: bool = True,
    update_icon: bool = True,
    dry_run: bool = False,
) -> tuple[dict, dict]:
    """Return ``(updated_game, action_summary)`` without mutating personal fields."""
    cand = dict(game)
    cat = dict(cand.get("catalog") if isinstance(cand.get("catalog"), dict) else library.default_catalog())
    runner = str(cand.get("runner") or "proton")
    path = str(cand.get("path") or "")
    old_name = str(cand.get("name") or gid)

    summary = {
        "gid": gid,
        "old_name": old_name,
        "new_name": old_name,
        "renamed": False,
        "provider": match.get("provider", "") if match else "",
        "source_id": match.get("id", "") if match else "",
        "icon_action": "unchanged",
        "cover_saved": False,
    }

    det_ver = _clean_ctrl(local_hints.get("detected_version") or "")
    if det_ver and not str(cat.get("installed_version") or "").strip():
        cat["installed_version"] = det_ver

    if f95_version and not (match and match.get("version")):
        cat["latest_version"] = _clean_ctrl(f95_version)
        cat["last_checked_at"] = _utc_now_iso()

    if match:
        now_iso = _utc_now_iso()
        new_title = _clean_ctrl(match.get("title") or "")
        if new_title:
            cat["preferred_title"] = new_title
            if update_name and new_title != old_name:
                if not str(cat.get("original_name") or "").strip():
                    cat["original_name"] = old_name
                cand["name"] = new_title
                summary["new_name"] = new_title
                summary["renamed"] = True

        if match.get("dev_status") and match["dev_status"] != "unknown":
            cat["dev_status"] = match["dev_status"]
        if match.get("version"):
            cat["latest_version"] = _clean_ctrl(match["version"])
            cat["last_checked_at"] = now_iso
        if match.get("developer") and not str(cat.get("developer") or "").strip():
            cat["developer"] = _clean_ctrl(match["developer"])
        if match.get("release_date"):
            cat["release_date"] = _clean_ctrl(match["release_date"])
        if match.get("updated_date"):
            cat["updated_date"] = _clean_ctrl(match["updated_date"])
        if match.get("synopsis") and not str(cat.get("synopsis") or "").strip():
            cat["synopsis"] = str(match["synopsis"]).strip()
        if match.get("tags"):
            existing_tags = list(cat.get("tags") or [])
            cat["tags"] = existing_tags + [_clean_ctrl(t) for t in match["tags"] if _clean_ctrl(t)]

        # Icon policy: genuine local icon always wins — including a previously cached local icon.
        cover_url = str(match.get("cover_url") or "").strip()
        prev_sources = cat.get("sources") or []
        same_source_cover = bool(cover_url) and any(
            isinstance(s, dict)
            and str(s.get("provider") or "").lower() == str(match.get("provider") or "").lower()
            and str(s.get("id") or "") == str(match.get("id") or "")
            and str((s.get("extra") or {}).get("cover_url") or "").strip() == cover_url
            for s in prev_sources
        )
        cat["sources"] = _upsert_source(prev_sources, match)

        if not str(cat.get("added_at") or "").strip():
            cat["added_at"] = now_iso

        local_cover_path = ""
        if cover_url and not dry_run:
            existing_cover = str(cat.get("cover") or "").strip()
            if existing_cover and same_source_cover and os.path.isfile(existing_cover):
                local_cover_path = existing_cover
                summary["cover_saved"] = True
            else:
                try:
                    local_cover_path = covers.download_cover(cover_url)
                    cat["cover"] = local_cover_path
                    summary["cover_saved"] = True
                except base.ProviderError:
                    local_cover_path = ""

        if update_icon:
            has_cached_local = (cat.get("icon_source") == "local" and bool(icons.cached_icon(gid)))
            if dry_run:
                local_src = icons.find_local_icon_source(runner, path)
                usable_local = has_cached_local or (
                    local_src is not None
                    and (local_src[0] == "img" or shutil.which("icoextract") is not None)
                )
                if usable_local:
                    summary["icon_action"] = "local"
                elif cover_url:
                    summary["icon_action"] = "provider"
            else:
                if has_cached_local:
                    summary["icon_action"] = "local"
                else:
                    local_icon = icons.resolve_local_icon(runner, path, gid)
                    if local_icon:
                        cat["icon_source"] = "local"
                        summary["icon_action"] = "local"
                    elif local_cover_path:
                        try:
                            icons.promote_cover_as_icon(local_cover_path, gid)
                            cat["icon_source"] = "provider"
                            summary["icon_action"] = "provider"
                        except ValueError:
                            pass

    cand["catalog"] = library.normalize_catalog(cat)
    return cand, summary


def _needs_enrichment(game: dict) -> bool:
    cat = game.get("catalog") if isinstance(game.get("catalog"), dict) else {}
    return not (cat.get("sources") and (cat.get("cover") or cat.get("preferred_title")))


def _merge_enrichment_into_latest(latest: dict, orig_name: str, updated: dict, match: dict | None, f95_version: str, det_ver: str) -> dict:
    """Merge enrichment result onto the freshest store snapshot without clobbering concurrent edits."""
    out = dict(latest)
    latest_cat = dict(out.get("catalog") if isinstance(out.get("catalog"), dict) else library.default_catalog())
    upd_cat = updated["catalog"]

    # Preserve name if user renamed the game concurrently during HTTP fetch.
    if str(out.get("name") or "") == orig_name and updated.get("name") != orig_name:
        if not str(latest_cat.get("original_name") or "").strip() and upd_cat.get("original_name"):
            latest_cat["original_name"] = upd_cat["original_name"]
        out["name"] = updated["name"]

    if det_ver and not str(latest_cat.get("installed_version") or "").strip():
        latest_cat["installed_version"] = det_ver
    if f95_version and not (match and match.get("version")):
        latest_cat["latest_version"] = _clean_ctrl(f95_version)
        if upd_cat.get("last_checked_at"):
            latest_cat["last_checked_at"] = upd_cat["last_checked_at"]

    if match:
        for k in ("preferred_title", "dev_status", "latest_version", "last_checked_at",
                  "release_date", "updated_date", "cover", "added_at"):
            val = upd_cat.get(k)
            if val and (k != "dev_status" or val != "unknown"):
                latest_cat[k] = val
        for k in ("developer", "synopsis"):
            if not str(latest_cat.get(k) or "").strip() and upd_cat.get(k):
                latest_cat[k] = upd_cat[k]
        if upd_cat.get("icon_source") and not (latest_cat.get("icon_source") == "local"):
            latest_cat["icon_source"] = upd_cat["icon_source"]
        if match.get("tags"):
            new_tags = [_clean_ctrl(t) for t in match["tags"] if _clean_ctrl(t)]
            latest_cat["tags"] = list(latest_cat.get("tags") or []) + new_tags
        latest_cat["sources"] = _upsert_source(latest_cat.get("sources") or [], match)

    out["catalog"] = library.normalize_catalog(latest_cat)
    return out


def enrich_games(
    gids: list[str] | None = None,
    *,
    only_missing: bool = False,
    provider_order: tuple[str, ...] | list[str] | None = None,
    update_name: bool = True,
    update_icon: bool = True,
    dry_run: bool = False,
    rate_delay: float = 0.15,
) -> dict:
    """Enrich selected (or all) games in the library atomically."""
    games = store.load_games()
    order = tuple(provider_order or DEFAULT_ENRICH_ORDER)
    targets = [g for g in (gids or sorted(games.keys())) if g in games]
    if only_missing:
        targets = [g for g in targets if _needs_enrichment(games[g])]

    items: list[dict] = []
    matched = 0
    renamed = 0
    icons_local = 0
    icons_provider = 0
    skipped = 0
    by_provider: dict[str, int] = {}
    pending_saves: list[tuple[str, str, dict, dict | None, str, str, dict]] = []
    flush_count = 0

    def _flush_pending() -> None:
        nonlocal flush_count
        if not pending_saves:
            return
        batch = list(pending_saves)
        pending_saves.clear()
        save_errors: dict[str, str] = {}

        def _save_batch(cur_games):
            for _gid, _orig, _upd, _m, _fv, _dv, _summary in batch:
                if _gid not in cur_games:
                    continue
                merged = _merge_enrichment_into_latest(cur_games[_gid], _orig, _upd, _m, _fv, _dv)
                bad = ""
                for field in ("name", "catalog"):
                    reason = library.validate_field(field, merged.get(field))
                    if reason:
                        bad = reason
                        break
                if bad:
                    save_errors[_gid] = bad
                    continue
                cur_games[_gid] = merged

        store.mutate_games(_save_batch, backup=(flush_count == 0))
        flush_count += 1
        for _gid, _orig, _upd, _m, _fv, _dv, _summary in batch:
            if _gid in save_errors:
                _summary["save_error"] = save_errors[_gid]

    has_f95_cookie = bool(auth.get_provider_cookie("f95zone"))
    prechecked_f95_versions: dict[str, str] | None = None
    if not has_f95_cookie and "f95zone" in order and len(targets) > 1:
        f95_prov = registry.get_provider("f95zone")
        if f95_prov is not None:
            tids: list[str] = []
            seen_tids: set[str] = set()
            for gid in targets:
                linked = _linked_source_map(games[gid])
                f95_src = linked.get("f95zone")
                if not f95_src:
                    continue
                tid = f95zone.parse_thread_id(f95_src.get("id") or f95_src.get("url") or "")
                if tid and tid not in seen_tids:
                    seen_tids.add(tid)
                    tids.append(tid)
            if tids:
                try:
                    prechecked_f95_versions = f95_prov.check_updates(tids)
                except base.ProviderError:
                    prechecked_f95_versions = None

    for idx, gid in enumerate(targets):
        game = games[gid]
        if idx > 0 and rate_delay > 0:
            time.sleep(rate_delay)
        res = resolve_best_metadata(
            game, gid, provider_order=order,
            f95_has_cookie=has_f95_cookie,
            prechecked_f95_versions=prechecked_f95_versions,
        )
        match = res.get("match")
        f95_ver = str(res.get("f95_version") or "").strip()
        det_ver = str(res["local_hints"].get("detected_version") or "").strip()

        if match is None and not f95_ver and not det_ver:
            skipped += 1
            items.append({
                "gid": gid,
                "old_name": game.get("name", gid),
                "new_name": game.get("name", gid),
                "matched": False,
                "provider": "",
                "score": 0.0,
                "renamed": False,
                "icon_action": "unchanged",
                "errors": res.get("errors", {}),
            })
            continue

        orig_name = str(game.get("name") or gid)
        updated, summary = apply_enrichment(
            game,
            gid,
            res["local_hints"],
            match,
            f95_version=f95_ver,
            update_name=update_name,
            update_icon=update_icon,
            dry_run=dry_run,
        )
        summary["matched"] = match is not None
        summary["score"] = res.get("score", 0.0)
        if res.get("errors"):
            summary["errors"] = res["errors"]
        if match is not None:
            matched += 1
            prov = summary["provider"]
            by_provider[prov] = by_provider.get(prov, 0) + 1
            if summary["renamed"]:
                renamed += 1
            if summary["icon_action"] == "local":
                icons_local += 1
            elif summary["icon_action"] == "provider":
                icons_provider += 1
        else:
            skipped += 1

        if not dry_run:
            pending_saves.append((gid, orig_name, updated, match, f95_ver, det_ver, summary))
            if len(pending_saves) >= 5:
                _flush_pending()

        items.append(summary)
        if rate_delay > 0 and idx + 1 < len(targets):
            f95_err = str((res.get("errors") or {}).get("f95zone") or "")
            if "429" in f95_err:
                time.sleep(max(rate_delay, 5.0))

    if not dry_run and pending_saves:
        _flush_pending()

    return {
        "ok": True,
        "dry_run": dry_run,
        "provider_order": list(order),
        "f95_cookie_configured": has_f95_cookie,
        "processed": len(targets),
        "matched": matched,
        "renamed": renamed,
        "icons_local": icons_local,
        "icons_provider": icons_provider,
        "skipped": skipped,
        "by_provider": by_provider,
        "items": items,
    }


def repair_f95_catalog_entries() -> dict:
    """Offline migration repairing numeric F95zone prefixes and tag IDs in games.json."""
    stats = {"processed": 0, "status_fixed": 0, "tags_fixed": 0, "prefixes_labeled": 0, "changes": []}

    def _mutate(cur_games: dict) -> None:
        for gid, game in sorted(cur_games.items()):
            if not isinstance(game, dict):
                continue
            cat = game.get("catalog")
            if not isinstance(cat, dict):
                continue
            sources = cat.get("sources") or []
            f95_sources = [s for s in sources if isinstance(s, dict) and s.get("provider") == "f95zone"]
            if not f95_sources:
                continue
            stats["processed"] += 1
            changed_fields: list[str] = []
            derived_status = ""
            for src in sources:
                if not isinstance(src, dict) or src.get("provider") != "f95zone":
                    continue
                extra = src.get("extra") if isinstance(src.get("extra"), dict) else {}
                raw_prefixes = extra.get("prefixes")
                if isinstance(raw_prefixes, list) and raw_prefixes:
                    st = f95zone._map_prefixes_to_dev_status(raw_prefixes)
                    if st and st != "unknown" and not derived_status:
                        derived_status = st
                    if src.get("dev_status") in ("", "unknown", "ongoing") and st and st != src.get("dev_status"):
                        src["dev_status"] = st
                    labels = f95zone.resolve_f95_prefixes(raw_prefixes)
                    if labels != raw_prefixes:
                        extra["prefixes"] = labels
                        src["extra"] = extra
                        stats["prefixes_labeled"] += 1
                        changed_fields.append("prefixes")

            cur_status = str(cat.get("dev_status") or "unknown")
            if derived_status and cur_status in ("", "unknown", "ongoing") and derived_status != cur_status:
                cat["dev_status"] = derived_status
                stats["status_fixed"] += 1
                changed_fields.append(f"dev_status:{cur_status}->{derived_status}")

            raw_tags = cat.get("tags")
            if isinstance(raw_tags, list) and any(str(t).strip().isdigit() for t in raw_tags):
                new_tags = f95zone.resolve_f95_tags(raw_tags)
                if new_tags != raw_tags:
                    cat["tags"] = new_tags
                    stats["tags_fixed"] += 1
                    changed_fields.append("tags")

            if changed_fields:
                game["catalog"] = library.normalize_catalog(cat)
                stats["changes"].append({"gid": gid, "name": game.get("name", gid), "fields": changed_fields})

    store.mutate_games(_mutate)
    stats["ok"] = True
    return stats

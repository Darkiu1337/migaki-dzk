"""Automatic metadata enrichment pipeline for Migaki's game catalog (E6).

Default provider preference order:
    f95zone -> ryuugames -> dlsite -> kimochi

Icon policy:
    Use a genuine local game icon whenever available; otherwise download the
    provider's cover image and promote it to the game's library icon.

Name policy:
    Update the display name with the canonical provider title when a confident
    match is found, preserving the original name in `catalog.original_name`.
"""
from __future__ import annotations

from datetime import datetime, timezone
from difflib import SequenceMatcher
import re
import time

from . import catalog_local, icons, library, store
from .providers import auth, base, covers, dlsite, f95zone, kimochi, registry, ryuugames

DEFAULT_ENRICH_ORDER = ("f95zone", "ryuugames", "dlsite", "kimochi")
MATCH_THRESHOLD = 0.78

_STOPWORDS = frozenset({
    "the", "of", "a", "an", "in", "to", "my", "and", "or", "for", "with", "on", "at", "by", "from",
})
_SUBTITLE_SEP_RE = re.compile(r"\s*(?:[~–—:]|\s-\s)\s*")
_BRACKET_RE = re.compile(r"\[[^\]]*\]|\([^\)]*\)")
_VER_CLEAN_RE = re.compile(r"\b(?:v|ver\.?)\s*\d+(?:\.\d+)*[a-z]?\b|\b\d+\.\d+(?:\.\d+)*[a-z]?\b", re.IGNORECASE)
_NON_ALNUM_RE = re.compile(r"[^a-z0-9\u3040-\u30ff\u4e00-\u9faf]+")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _normalize_for_match(text: str) -> str:
    s = str(text or "").lower()
    s = _BRACKET_RE.sub(" ", s)
    s = _VER_CLEAN_RE.sub(" ", s)
    s = re.sub(r"\b(?:eng|english|raw|jp|jpn|mtl|ai\s*tl|uncensored|decensored|cracked|patch|win|linux|mac|pc|full|demo)\b", " ", s)
    s = _NON_ALNUM_RE.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


def _significant_tokens(norm: str) -> list[str]:
    toks = [t for t in norm.split() if t and t not in _STOPWORDS]
    return toks if toks else norm.split()


def _score_pair(query: str, candidate: str) -> float:
    nq = _normalize_for_match(query)
    nc = _normalize_for_match(candidate)
    if not nq or not nc:
        return 0.0
    if nq == nc:
        return 0.98
    sq = nq.replace(" ", "")
    sc = nc.replace(" ", "")
    if sq and sq == sc and len(sq) >= 5:
        return 0.94

    # Check exact prefix match before subtitle separator (e.g. "Dohna Dohna" vs "Dohna Dohna ~Lets Do Bad Things Together~")
    cand_main = _normalize_for_match(_SUBTITLE_SEP_RE.split(str(candidate or ""), 1)[0])
    if cand_main and (cand_main == nq or (len(sq) >= 5 and cand_main.replace(" ", "") == sq)):
        q_toks = _significant_tokens(nq)
        if len(q_toks) >= 2 or len(nq) >= 5:
            return 0.90

    # Contiguous word-boundary match when shorter covers a large share of longer.
    if (f" {nq} " in f" {nc} " or f" {nc} " in f" {nq} "):
        ratio = min(len(nq), len(nc)) / max(len(nq), len(nc))
        if ratio >= 0.65:
            return 0.85

    q_toks = _significant_tokens(nq)
    c_toks = _significant_tokens(nc)
    if not q_toks or not c_toks:
        return 0.0
    q_set = set(q_toks)
    c_set = set(c_toks)
    overlap = len(q_set & c_set)
    if overlap == 0:
        return 0.0
    # Guard against single short-word accidents in WordPress full-text search.
    if len(q_set) >= 2 and overlap < 2:
        return 0.0
    if len(q_set) == 1 and len(next(iter(q_set))) < 5:
        return 0.0

    # Also compare compact forms without spaces to handle "Friendlyhousewife" vs "Friendly Housewife".
    sq = nq.replace(" ", "")
    sc = nc.replace(" ", "")
    seq_ratio = max(SequenceMatcher(None, nq, nc).ratio(), SequenceMatcher(None, sq, sc).ratio())
    precision = overlap / len(c_set)
    recall = overlap / len(q_set)
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    score = 0.55 * f1 + 0.45 * seq_ratio
    if overlap == len(q_set) and len(q_set) >= 2 and recall == 1.0:
        score = max(score, 0.82 if precision >= 0.5 else score)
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
        s = str(raw or "").strip()
        if not s:
            continue
        key = s.lower()
        if key not in seen:
            seen.add(key)
            out.append(s)
    return out


def _pick_best_candidate(titles: list[str], candidates: list[dict], threshold: float = MATCH_THRESHOLD) -> tuple[dict | None, float]:
    best_item = None
    best_score = 0.0
    for item in candidates:
        cand_title = str(item.get("title") or "").strip()
        if not cand_title:
            continue
        sc = score_title_match(titles, cand_title)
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
) -> dict:
    """Search providers in preference order and return the best confident match."""
    order = tuple(str(p).strip().lower() for p in (provider_order or DEFAULT_ENRICH_ORDER) if str(p).strip())
    path = str(game.get("path") or "")
    runner = str(game.get("runner") or "proton")
    name = str(game.get("name") or gid)

    local_hints = catalog_local.detect_local_metadata(path=path, runner=runner, name=name)
    titles = _dedupe_titles([
        local_hints.get("engine_title", ""),
        local_hints.get("exe_title", ""),
        local_hints.get("clean_title", ""),
        name,
    ])
    # Primary search query prefers exe_title when clean_title is a short acronym
    primary_query = local_hints.get("suggested_query") or (titles[0] if titles else name)
    # If suggested_query is a DLsite code, still keep best text query for text-search providers.
    text_query = local_hints.get("engine_title") or local_hints.get("exe_title") or local_hints.get("clean_title") or name
    if local_hints.get("dlsite_code") and text_query.upper() == local_hints["dlsite_code"].upper():
        text_query = local_hints.get("clean_title") or name
    search_queries = _dedupe_titles([text_query, local_hints.get("exe_title", ""), local_hints.get("clean_title", "")])

    linked = _linked_source_map(game)
    dlsite_code = str(local_hints.get("dlsite_code") or "").strip().upper()
    if not dlsite_code and "dlsite" in linked:
        dlsite_code = dlsite.parse_dlsite_code(linked["dlsite"].get("id") or linked["dlsite"].get("url") or "")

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
                if tid and f95_has_cookie:
                    hit = prov.lookup(tid)
                    if hit and hit.get("title"):
                        return {"match": hit, "score": 1.0, "provider": pid, "local_hints": local_hints, "errors": errors, "notes": notes, "f95_version": hit.get("version", "")}
                elif tid:
                    vers = prov.check_updates([tid])
                    f95_version_only = vers.get(tid, "")
                    notes.append("f95zone_version_only")
                    continue
                if not f95_has_cookie:
                    notes.append("f95zone_no_cookie")
                    continue
                for q in search_queries[:2]:
                    hits = prov.search(q, limit=8)
                    best, sc = _pick_best_candidate(titles, hits, threshold=threshold)
                    if best:
                        return {"match": best, "score": sc, "provider": pid, "local_hints": local_hints, "errors": errors, "notes": notes, "f95_version": best.get("version", "")}

            elif pid == "ryuugames":
                ry_src = linked.get("ryuugames")
                if ry_src and ry_src.get("url"):
                    hit = prov.lookup(ry_src["url"])
                    if hit and hit.get("title"):
                        return {"match": hit, "score": 1.0, "provider": pid, "local_hints": local_hints, "errors": errors, "notes": notes, "f95_version": f95_version_only}
                for q in search_queries[:2]:
                    if len(_normalize_for_match(q)) < 3:
                        continue
                    hits = prov.search(q, limit=6)
                    best, sc = _pick_best_candidate(titles, hits, threshold=threshold)
                    if best:
                        if not dlsite_code and best.get("extra", {}).get("dlsite_code"):
                            dlsite_code = str(best["extra"]["dlsite_code"]).upper()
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
                if prov.capabilities.can_search and primary_query:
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
    src_id = str(hit.get("id") or "").strip()
    url = str(hit.get("url") or "").strip()
    entry = {
        "provider": prov,
        "id": src_id,
        "url": url,
        "title": str(hit.get("title") or "").strip(),
        "version": str(hit.get("version") or "").strip(),
        "dev_status": str(hit.get("dev_status") or "unknown").strip() or "unknown",
        "synced_at": str(hit.get("synced_at") or _utc_now_iso()).strip(),
        "extra": hit.get("extra") if isinstance(hit.get("extra"), dict) else {},
    }
    for i, existing in enumerate(out):
        if existing.get("provider") == prov and (
            (src_id and existing.get("id") == src_id) or (url and existing.get("url") == url)
        ):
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

    # Always fill installed_version from offline detection when empty.
    det_ver = str(local_hints.get("detected_version") or "").strip()
    if det_ver and not str(cat.get("installed_version") or "").strip():
        cat["installed_version"] = det_ver

    if f95_version and not (match and match.get("version")):
        cat["latest_version"] = f95_version
        cat["last_checked_at"] = _utc_now_iso()

    if match:
        now_iso = _utc_now_iso()
        new_title = str(match.get("title") or "").strip()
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
            cat["latest_version"] = str(match["version"]).strip()
            cat["last_checked_at"] = now_iso
        if match.get("developer") and not str(cat.get("developer") or "").strip():
            cat["developer"] = str(match["developer"]).strip()
        if match.get("release_date"):
            cat["release_date"] = str(match["release_date"]).strip()
        if match.get("updated_date"):
            cat["updated_date"] = str(match["updated_date"]).strip()
        if match.get("synopsis") and not str(cat.get("synopsis") or "").strip():
            cat["synopsis"] = str(match["synopsis"]).strip()
        if match.get("tags"):
            existing_tags = list(cat.get("tags") or [])
            cat["tags"] = existing_tags + list(match["tags"])

        cat["sources"] = _upsert_source(cat.get("sources") or [], match)

        if not str(cat.get("added_at") or "").strip():
            cat["added_at"] = now_iso

        # Icon policy: prefer genuine local icon first; fall back to provider cover.
        cover_url = str(match.get("cover_url") or "").strip()
        local_cover_path = ""
        if cover_url and not dry_run:
            try:
                local_cover_path = covers.download_cover(cover_url)
                cat["cover"] = local_cover_path
                summary["cover_saved"] = True
            except base.ProviderError:
                local_cover_path = ""

        if update_icon:
            if dry_run:
                has_local = icons.find_local_icon_source(runner, path) is not None
                if has_local:
                    summary["icon_action"] = "local"
                elif cover_url:
                    summary["icon_action"] = "provider"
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

    for idx, gid in enumerate(targets):
        game = games[gid]
        if idx > 0 and rate_delay > 0:
            time.sleep(rate_delay)
        res = resolve_best_metadata(game, gid, provider_order=order)
        match = res.get("match")
        if match is None:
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

        updated, summary = apply_enrichment(
            game,
            gid,
            res["local_hints"],
            match,
            f95_version=res.get("f95_version", ""),
            update_name=update_name,
            update_icon=update_icon,
            dry_run=dry_run,
        )
        summary["matched"] = True
        summary["score"] = res.get("score", 0.0)
        matched += 1
        prov = summary["provider"]
        by_provider[prov] = by_provider.get(prov, 0) + 1
        if summary["renamed"]:
            renamed += 1
        if summary["icon_action"] == "local":
            icons_local += 1
        elif summary["icon_action"] == "provider":
            icons_provider += 1

        if not dry_run:
            def _save(cur_games, _gid=gid, _updated=updated):
                if _gid in cur_games:
                    # Re-apply only catalog/name changes onto latest snapshot so concurrent edits survive.
                    latest = dict(cur_games[_gid])
                    latest["name"] = _updated["name"]
                    latest_cat = dict(latest.get("catalog") if isinstance(latest.get("catalog"), dict) else library.default_catalog())
                    upd_cat = _updated["catalog"]
                    # Preserve personal fields from latest snapshot.
                    for pk in ("archived", "user_status", "rating", "favorite", "notes"):
                        upd_cat[pk] = latest_cat.get(pk, upd_cat.get(pk))
                    latest["catalog"] = library.normalize_catalog(upd_cat)
                    cur_games[_gid] = latest

            store.mutate_games(_save)

        items.append(summary)

    return {
        "ok": True,
        "dry_run": dry_run,
        "provider_order": list(order),
        "f95_cookie_configured": bool(auth.get_provider_cookie("f95zone")),
        "processed": len(targets),
        "matched": matched,
        "renamed": renamed,
        "icons_local": icons_local,
        "icons_provider": icons_provider,
        "skipped": skipped,
        "by_provider": by_provider,
        "items": items,
    }

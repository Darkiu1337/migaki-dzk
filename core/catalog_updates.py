"""Catalog update checking across metadata providers (polymorphic dispatch)."""
from __future__ import annotations

from datetime import datetime, timezone

from . import library, store
from .providers import base, dlsite, f95zone, ryuugames


def check_updates(*, gid: str = "") -> dict:
    """Check linked provider sources for updates and persist results to `games.json`."""
    games = store.load_games()
    target_gids = [gid] if gid else list(games.keys())

    f95_targets: list[tuple[str, dict]] = []
    f95_gid_to_tid: dict[str, str] = {}
    ryuu_targets: list[tuple[str, dict]] = []
    dlsite_targets: list[tuple[str, dict]] = []

    for cur_gid in target_gids:
        game = games.get(cur_gid)
        if not isinstance(game, dict):
            continue
        cat = game.get("catalog") if isinstance(game.get("catalog"), dict) else {}
        for src in (cat.get("sources") or []):
            if not isinstance(src, dict):
                continue
            prov_name = str(src.get("provider") or "").lower()
            if prov_name == "f95zone" and cur_gid not in f95_gid_to_tid:
                tid = f95zone.parse_thread_id(src.get("id") or src.get("url") or "")
                if tid:
                    f95_gid_to_tid[cur_gid] = tid
                    f95_targets.append((cur_gid, src))
            elif prov_name == "ryuugames" and src.get("url") and ryuugames.parse_ryuugames_slug(src.get("url")):
                if not any(g == cur_gid for g, _ in ryuu_targets):
                    ryuu_targets.append((cur_gid, src))
            elif prov_name == "dlsite" and (src.get("id") or src.get("url")):
                if not any(g == cur_gid for g, _ in dlsite_targets):
                    dlsite_targets.append((cur_gid, src))

    total_checked = len(f95_targets) + len(ryuu_targets) + len(dlsite_targets)
    if total_checked == 0:
        return {"ok": True, "checked": 0, "updated": [], "versions": {}, "errors": {}}

    errors: dict[str, str] = {}
    results_by_prov: dict[str, dict[str, dict]] = {"f95zone": {}, "ryuugames": {}, "dlsite": {}}
    provider_batches = (
        ("f95zone", f95zone.F95zoneProvider, f95_targets),
        ("ryuugames", ryuugames.RyuugamesProvider, ryuu_targets),
        ("dlsite", dlsite.DlsiteProvider, dlsite_targets),
    )
    for pname, pcls, targets in provider_batches:
        if not targets:
            continue
        prov = pcls()
        try:
            results_by_prov[pname] = prov.check_source_updates(targets)
        except base.ProviderError as exc:
            errors[pname] = str(exc)

    f95_res = results_by_prov["f95zone"]
    ryuu_results = results_by_prov["ryuugames"]
    dlsite_results = results_by_prov["dlsite"]
    f95_versions = {
        f95_gid_to_tid[cur_gid]: str(info.get("version") or "")
        for cur_gid, info in f95_res.items()
        if cur_gid in f95_gid_to_tid and info.get("version")
    }

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    updated: list[dict] = []
    updated_gids: set[str] = set()

    def _apply(items):
        # 1. F95zone batch results
        for cur_gid, tid in f95_gid_to_tid.items():
            if cur_gid not in items:
                continue
            cand = dict(items[cur_gid])
            cat = dict(cand.get("catalog") if isinstance(cand.get("catalog"), dict) else library.default_catalog())
            srcs = [dict(s) if isinstance(s, dict) else s for s in (cat.get("sources") or [])]
            matched_indices = [
                idx for idx, s in enumerate(srcs)
                if isinstance(s, dict)
                and s.get("provider") == "f95zone"
                and f95zone.parse_thread_id(s.get("id") or s.get("url") or "") == tid
            ]
            if not matched_indices:
                continue
            cat["last_checked_at"] = now_iso
            ver = f95_versions.get(tid, "")
            if ver:
                prev_lat = str(cat.get("latest_version") or "")
                cat["latest_version"] = ver
                for idx in matched_indices:
                    srcs[idx]["version"] = ver
                    srcs[idx]["synced_at"] = now_iso
                cat["sources"] = srcs
                if library.versions_differ(cat.get("installed_version", ""), ver, cat.get("ignored_version", "")) or (ver != prev_lat and not cat.get("installed_version")):
                    updated.append({"gid": cur_gid, "provider": "f95zone", "thread_id": tid, "latest_version": ver})
                    updated_gids.add(cur_gid)
            cand["catalog"] = library.normalize_catalog(cat)
            items[cur_gid] = cand

        # 2. Ryuugames per-source results
        for cur_gid, res in ryuu_results.items():
            if cur_gid not in items:
                continue
            cand = dict(items[cur_gid])
            cat = dict(cand.get("catalog") if isinstance(cand.get("catalog"), dict) else library.default_catalog())
            srcs = [dict(s) if isinstance(s, dict) else s for s in (cat.get("sources") or [])]
            has_f95 = cur_gid in f95_gid_to_tid and bool(f95_versions.get(f95_gid_to_tid[cur_gid]))
            ver = str(res.get("version") or "").strip()
            upd_date = str(res.get("updated_date") or "").strip()[:10]
            cat["last_checked_at"] = now_iso
            for s in srcs:
                if isinstance(s, dict) and str(s.get("provider") or "").lower() == "ryuugames":
                    if ver:
                        s["version"] = ver
                    s["synced_at"] = now_iso
                    if upd_date:
                        extra = dict(s.get("extra") if isinstance(s.get("extra"), dict) else {})
                        extra["updated_date"] = upd_date
                        s["extra"] = extra
            cat["sources"] = srcs
            if ver and not has_f95:
                prev_lat = str(cat.get("latest_version") or "")
                cat["latest_version"] = ver
                if cur_gid not in updated_gids and (
                    library.versions_differ(cat.get("installed_version", ""), ver, cat.get("ignored_version", ""))
                    or (ver != prev_lat and not cat.get("installed_version"))
                ):
                    updated.append({"gid": cur_gid, "provider": "ryuugames", "latest_version": ver})
                    updated_gids.add(cur_gid)
            cand["catalog"] = library.normalize_catalog(cat)
            items[cur_gid] = cand

        # 3. DLsite per-source ISO date comparison (NEVER write ISO date into latest_version)
        for cur_gid, res in dlsite_results.items():
            if cur_gid not in items:
                continue
            cand = dict(items[cur_gid])
            cat = dict(cand.get("catalog") if isinstance(cand.get("catalog"), dict) else library.default_catalog())
            srcs = [dict(s) if isinstance(s, dict) else s for s in (cat.get("sources") or [])]
            new_date = str(res.get("updated_date") or "").strip()[:10]
            cat["last_checked_at"] = now_iso
            base_cat_date = str(cat.get("updated_date") or "").strip()[:10]
            if not library.ISO_DATE_RE.fullmatch(base_cat_date):
                base_cat_date = ""
            if library.ISO_DATE_RE.fullmatch(new_date):
                for s in srcs:
                    if isinstance(s, dict) and str(s.get("provider") or "").lower() == "dlsite":
                        s["synced_at"] = now_iso
                        extra = dict(s.get("extra") if isinstance(s.get("extra"), dict) else {})
                        seen = str(extra.get("last_seen_update_date") or "").strip()[:10]
                        if not library.ISO_DATE_RE.fullmatch(seen):
                            seen = base_cat_date
                        elif base_cat_date and base_cat_date > seen:
                            seen = base_cat_date
                        if not seen:
                            extra["last_seen_update_date"] = new_date
                            if not base_cat_date:
                                cat["updated_date"] = new_date
                        elif new_date > seen:
                            extra["last_seen_update_date"] = seen
                            extra["latest_update_date"] = new_date
                            ign = str(cat.get("ignored_version") or "").strip().lower()
                            ign_dl = str(extra.get("ignored_update_date") or "").strip()[:10]
                            if cur_gid not in updated_gids and ign != f"{library.DLSITE_IGNORE_PREFIX}{new_date.lower()}" and ign_dl != new_date:
                                updated.append({"gid": cur_gid, "provider": "dlsite", "updated_date": new_date})
                                updated_gids.add(cur_gid)
                        else:
                            extra["last_seen_update_date"] = seen
                        s["extra"] = extra
            cat["sources"] = srcs
            cand["catalog"] = library.normalize_catalog(cat)
            items[cur_gid] = cand

    store.mutate_games(_apply)
    if errors and not f95_versions and not ryuu_results and not dlsite_results:
        first_err = next(iter(errors.values()))
        return {"ok": False, "error": first_err, "checked": total_checked, "updated": [], "errors": errors}
    return {
        "ok": True,
        "checked": total_checked,
        "updated": updated,
        "versions": {cur_gid: f95_versions.get(tid, "") for cur_gid, tid in f95_gid_to_tid.items()},
        "errors": errors,
        "last_checked_at": now_iso,
    }

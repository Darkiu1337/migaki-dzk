"""Folder scanner and library reconciliation (extracted from `core/detect.py`)."""
from __future__ import annotations

import os
import re
from pathlib import Path

from . import catalog_local, detect, fs_safe, store, upgrade

_is_same_or_nested = fs_safe.is_same_or_nested
_is_under_dir = detect._is_under_dir
_is_likely_unmounted_drive = detect._is_likely_unmounted_drive
_iter_game_dirs = detect._iter_game_dirs
_exe_rank_tier = detect._exe_rank_tier
_rank_windows_exes = detect._rank_windows_exes
_launch_target_from_detection = detect._launch_target_from_detection
detect_engine = detect.detect_engine
is_windows_pe = detect.is_windows_pe
list_windows_exes = detect.list_windows_exes
pe_arch = detect.pe_arch
game_folder_for = detect.game_folder_for
_SCAN_IGNORED_DIRS = detect._SCAN_IGNORED_DIRS


def scan_folder(parent_dir: str | Path, games: dict | None = None, max_depth: int = 2) -> dict:
    """Analyze *parent_dir* for game subfolders, duplicates, and removed library entries."""
    raw = str(parent_dir or "").strip()
    if not raw or not os.path.isdir(raw):
        return {"ok": False, "error": f"Folder does not exist: {raw or '(empty)'}"}

    norm_parent = os.path.normpath(os.path.realpath(os.path.abspath(os.path.expanduser(raw))))
    if games is None:
        from . import store
        games = store.load_games()
    if not isinstance(games, dict):
        games = {}

    # 1. Resolve duplicate library entries & removed/missing entries
    def _entry_key_path(entry: dict) -> str:
        p = str(entry.get("path", "") or "").strip()
        if not p:
            return ""
        return os.path.normpath(os.path.realpath(os.path.abspath(os.path.expanduser(p))))

    def _entry_key_folder(entry: dict) -> str:
        runner = str(entry.get("runner", "proton") or "proton")
        p = str(entry.get("path", "") or "").strip()
        if not p:
            return ""
        f = game_folder_for(runner, p)
        if not f:
            return ""
        return os.path.normpath(os.path.realpath(os.path.abspath(os.path.expanduser(f))))

    # Sort deterministically, preferring entries whose path currently exists on disk.
    sorted_items = sorted(
        ((gid, g) for gid, g in games.items() if isinstance(g, dict)),
        key=lambda kv: (not os.path.exists(str(kv[1].get("path", "") or "")), kv[0]),
    )

    kept_by_path: dict[str, tuple[str, dict]] = {}
    kept_by_folder: dict[str, tuple[str, dict]] = {}
    dup_gids: set[str] = set()
    duplicate_entries: list[dict] = []

    for gid, g in sorted_items:
        ep = _entry_key_path(g)
        ef = _entry_key_folder(g)
        keeper = None
        if ep and ep in kept_by_path:
            keeper = kept_by_path[ep]
        elif ef and _is_under_dir(ef, norm_parent) and ef in kept_by_folder:
            keeper = kept_by_folder[ef]
        if keeper is not None:
            kept_gid, kept_g = keeper
            dup_gids.add(gid)
            duplicate_entries.append({
                "gid": gid,
                "name": str(g.get("name") or gid),
                "path": str(g.get("path") or ""),
                "runner": str(g.get("runner") or "proton"),
                "kept_gid": kept_gid,
                "kept_name": str(kept_g.get("name") or kept_gid),
            })
            continue
        if ep:
            kept_by_path[ep] = (gid, g)
        if ef:
            kept_by_folder[ef] = (gid, g)

    removed: list[dict] = []
    removed_gids: set[str] = set()
    missing_exe_folders: set[str] = set()
    existing_paths: set[str] = set()
    existing_folders: set[str] = set()

    for gid, g in sorted(
        ((gid, g) for gid, g in games.items() if isinstance(g, dict)),
        key=lambda kv: kv[0],
    ):
        if gid in dup_gids:
            continue
        ep_raw = str(g.get("path", "") or "").strip()
        ep = _entry_key_path(g)
        ef = _entry_key_folder(g)
        under_parent = bool(ef) and _is_under_dir(ef, norm_parent)
        folder_exists = bool(ef) and os.path.isdir(ef)
        path_exists = bool(ep_raw) and os.path.exists(ep_raw)

        if under_parent and not folder_exists:
            removed.append({
                "gid": gid,
                "name": str(g.get("name") or gid),
                "path": ep_raw,
                "folder": ef,
                "runner": str(g.get("runner") or "proton"),
                "reason": "folder_removed",
            })
            removed_gids.add(gid)
            continue
        if under_parent and not path_exists:
            removed.append({
                "gid": gid,
                "name": str(g.get("name") or gid),
                "path": ep_raw,
                "folder": ef,
                "runner": str(g.get("runner") or "proton"),
                "reason": "missing_executable",
            })
            removed_gids.add(gid)
            missing_exe_folders.add(ef)
            continue
        if not under_parent and ef and not folder_exists and not _is_likely_unmounted_drive(ef):
            removed.append({
                "gid": gid,
                "name": str(g.get("name") or gid),
                "path": ep_raw,
                "folder": ef,
                "runner": str(g.get("runner") or "proton"),
                "reason": "folder_removed",
            })
            removed_gids.add(gid)
            continue

        if ep:
            existing_paths.add(ep)
        if ef:
            existing_folders.add(ef)

    # 2. Discover candidate game subfolders
    found, skipped = _iter_game_dirs(norm_parent, max_depth=max_depth)
    if not found:
        parent_det = detect_engine(norm_parent)
        if parent_det[0] != "unknown" and parent_det[2] in ("high", "medium"):
            real_root = os.path.normpath(os.path.abspath(parent_det[3] or norm_parent))
            found = [(os.path.basename(real_root), real_root, parent_det)]
            skipped = []

    ready: list[dict] = []
    needs_selection: list[dict] = []
    already_in_library: list[dict] = []

    for disp_name, root, detected in found:
        engine, _det_runner, confidence, _det_root, detail = detected
        real_root = os.path.normpath(os.path.realpath(os.path.abspath(root)))

        if real_root in existing_folders and real_root not in missing_exe_folders:
            already_in_library.append({
                "folder_name": disp_name,
                "folder": root,
                "engine": engine,
            })
            continue

        # Directive 1: Native Linux (including Ren'Py with Linux runtime, Unity/Godot Linux, AppImage)
        if engine in ("renpy-native", "unity-linux", "godot-linux", "appimage", "elf"):
            target = _launch_target_from_detection(root, detected)
            if target and os.path.isfile(target) and not is_windows_pe(target):
                real_tgt = os.path.normpath(os.path.realpath(os.path.abspath(target)))
                if real_tgt in existing_paths:
                    already_in_library.append({"folder_name": disp_name, "folder": root, "engine": engine})
                    continue
                ready.append({
                    "name": disp_name,
                    "folder_name": disp_name,
                    "folder": root,
                    "engine": engine,
                    "detail": detail,
                    "confidence": confidence,
                    "runner": "native",
                    "target": target,
                    "status": "ready",
                })
                continue

        # Directive 2: Browser-based RPG Maker MV/MZ and TyranoScript -> Linux rpgmaker runner
        if engine in ("rpgmaker-mv", "tyrano"):
            ready.append({
                "name": disp_name,
                "folder_name": disp_name,
                "folder": root,
                "engine": engine,
                "detail": detail,
                "confidence": confidence,
                "runner": "rpgmaker",
                "target": root,
                "status": "ready",
            })
            continue

        # Directive 3: Windows / Proton engines
        exes = _rank_windows_exes(root, list_windows_exes(root))
        if not exes:
            skipped.append(disp_name)
            continue
        if len(exes) == 1:
            exe = exes[0]
            real_exe = os.path.normpath(os.path.realpath(os.path.abspath(exe)))
            if real_exe in existing_paths:
                already_in_library.append({"folder_name": disp_name, "folder": root, "engine": engine})
                continue
            ready.append({
                "name": disp_name,
                "folder_name": disp_name,
                "folder": root,
                "engine": engine,
                "detail": detail,
                "confidence": confidence,
                "runner": "proton",
                "target": exe,
                "status": "ready",
            })
            continue

        # Multiple Windows executables: queue for continuous popup selection
        cands = []
        for idx, exe in enumerate(exes):
            base = os.path.basename(exe)
            arch = pe_arch(exe)
            try:
                size_bytes = os.path.getsize(exe)
            except OSError:
                size_bytes = 0
            tier = _exe_rank_tier(root, exe)
            label = f"{base} ({arch})" if arch else base
            cands.append({
                "filename": base,
                "label": label,
                "path": exe,
                "runner": "proton",
                "arch": arch,
                "size_bytes": size_bytes,
                "recommended": (idx == 0 and tier in (0, 1)),
            })
        needs_selection.append({
            "name": disp_name,
            "folder_name": disp_name,
            "folder": root,
            "engine": engine,
            "detail": detail,
            "confidence": confidence,
            "runner": "proton",
            "target": "",
            "status": "needs_selection",
            "candidates": cands,
        })

    # 3. Collapse sibling un-cataloged folders & detect version upgrades against library entries.
    from . import catalog_local as _cat_local
    from . import upgrade as _upgrade

    def _item_sort_key(it: dict):
        ver = str(it.get("version") or "")
        folder = str(it.get("folder") or "")
        try:
            mtime = os.path.getmtime(folder) if folder and os.path.isdir(folder) else 0.0
        except OSError:
            mtime = 0.0
        return ver, mtime

    def _pick_newer_item(items: list[dict]) -> dict:
        best = items[0]
        for cand in items[1:]:
            bv, bm = _item_sort_key(best)
            cv, cm = _item_sort_key(cand)
            vcmp = _upgrade.compare_versions(bv, cv)
            if vcmp == 1 or (vcmp in (0, None) and cm > bm):
                best = cand
        return best

    item_metas: dict[int, dict] = {}

    def _item_group_key(it: dict) -> str:
        folder = str(it.get("folder") or "")
        runner = str(it.get("runner") or "proton")
        name = str(it.get("name") or "")
        meta = _cat_local.detect_local_metadata(it.get("target") or folder, runner, name)
        item_metas[id(it)] = meta
        it["version"] = str(meta.get("detected_version") or "").strip()
        better_name = str(meta.get("acronym_title") or "").strip()
        if better_name and _cat_local._is_short_acronym(_cat_local._clean_title(name)):
            it["name"] = better_name
        if meta.get("dlsite_code"):
            return "dlsite:" + str(meta["dlsite_code"]).upper()
        keys = _upgrade.title_keys(meta.get("engine_title") or meta.get("clean_title") or name)
        if not keys:
            return ""
        return "title:" + sorted(keys, key=lambda k: (-len(k), k))[0]

    # Attach detected versions and collapse duplicate sibling folders in ready.
    ready_groups: dict[str, list[dict]] = {}
    ungrouped_ready: list[dict] = []
    for it in ready:
        gk = _item_group_key(it)
        if gk:
            ready_groups.setdefault(gk, []).append(it)
        else:
            ungrouped_ready.append(it)

    collapsed_ready: list[dict] = list(ungrouped_ready)
    for _gk, group in ready_groups.items():
        if len(group) == 1:
            collapsed_ready.append(group[0])
            continue
        winner = _pick_newer_item(group)
        older_folders = []
        for other in group:
            if other is winner:
                continue
            of = str(other.get("folder") or "")
            if not of or of == winner.get("folder"):
                continue
            sv = _upgrade.detect_folder_saves(
                of, str(other.get("runner") or ""), str(winner.get("folder") or ""), str(winner.get("runner") or "")
            )
            older_folders.append({
                "folder": of,
                "folder_name": str(other.get("folder_name") or os.path.basename(of)),
                "runner": str(other.get("runner") or "proton"),
                "version": str(other.get("version") or ""),
                "saves": sv,
            })
        if older_folders:
            winner["older_folders"] = older_folders
        collapsed_ready.append(winner)

    ready = collapsed_ready

    # Match discovered items against existing library entries (including archived and removed).
    lib_index = _upgrade.build_library_index(games)
    upgrades: list[dict] = []
    upgraded_gids: set[str] = set()
    final_ready: list[dict] = []

    for it in ready:
        target = str(it.get("target") or it.get("folder") or "")
        runner = str(it.get("runner") or "proton")
        name = str(it.get("name") or "")
        m = _upgrade.match_existing_game(
            target, runner=runner, name=name, games=games, skip_gids=upgraded_gids,
            library_index=lib_index, local_meta=item_metas.get(id(it)),
        )
        if m.get("matched") and (
            m.get("relation") in ("upgrade", "relink", "possible_upgrade")
            or m.get("existing_archived")
            or m.get("gid") in removed_gids
        ):
            mgid = str(m["gid"])
            upgraded_gids.add(mgid)
            upgrades.append({
                "gid": mgid,
                "existing_name": m["existing_name"],
                "existing_runner": m["existing_runner"],
                "existing_path": m["existing_path"],
                "existing_archived": bool(m["existing_archived"]),
                "old_folder": m["old_folder"],
                "old_folder_exists": bool(m["old_folder_exists"]),
                "old_version": m["old_version"],
                "new_folder": m["new_folder"],
                "target": target,
                "runner": runner,
                "engine": str(it.get("engine") or ""),
                "detail": str(it.get("detail") or ""),
                "new_version": m["new_version"],
                "relation": m["relation"],
                "match_reason": m["match_reason"],
                "saves": m["saves"],
                "merge_remove_gid": "",
                "older_folders": it.get("older_folders") or [],
            })
        else:
            final_ready.append(it)

    ready = final_ready

    # Also check needs_selection items (using their recommended candidate target).
    final_needs_sel: list[dict] = []
    for it in needs_selection:
        cands = it.get("candidates") or []
        rec_path = cands[0]["path"] if cands else str(it.get("folder") or "")
        rec_runner = cands[0].get("runner", "proton") if cands else str(it.get("runner") or "proton")
        name = str(it.get("name") or "")
        m = _upgrade.match_existing_game(
            rec_path, runner=rec_runner, name=name, games=games, skip_gids=upgraded_gids,
            library_index=lib_index,
        )
        if m.get("matched") and (
            m.get("relation") in ("upgrade", "relink", "possible_upgrade")
            or m.get("existing_archived")
            or m.get("gid") in removed_gids
        ):
            mgid = str(m["gid"])
            upgraded_gids.add(mgid)
            upgrades.append({
                "gid": mgid,
                "existing_name": m["existing_name"],
                "existing_runner": m["existing_runner"],
                "existing_path": m["existing_path"],
                "existing_archived": bool(m["existing_archived"]),
                "old_folder": m["old_folder"],
                "old_folder_exists": bool(m["old_folder_exists"]),
                "old_version": m["old_version"],
                "new_folder": m["new_folder"],
                "target": rec_path,
                "runner": rec_runner,
                "engine": str(it.get("engine") or ""),
                "detail": str(it.get("detail") or ""),
                "new_version": m["new_version"],
                "relation": m["relation"],
                "match_reason": m["match_reason"],
                "saves": m["saves"],
                "merge_remove_gid": "",
                "older_folders": [],
            })
        else:
            final_needs_sel.append(it)

    needs_selection = final_needs_sel

    # Detect existing duplicate-version pairs already in the library (e.g. archived v0.6b + installed v0.7).
    lib_by_gid: dict[str, tuple] = {}
    ordered_gids: list[str] = []
    records = lib_index["records"]
    for gid in sorted(records.keys()):
        if gid in upgraded_gids or gid in dup_gids:
            continue
        rec = records[gid]
        g = rec["game"]
        ef = rec["ef_real"]
        ep = rec["ep_real"]
        archived = rec["archived"]
        exists = bool(ep) and os.path.exists(ep)
        under = bool(ef) and _is_under_dir(ef, norm_parent)
        lib_by_gid[gid] = (gid, g, ef, ep, archived, exists, under, rec["identity"], rec["version"], rec["richness"])
        ordered_gids.append(gid)

    by_dlsite = lib_index["by_dlsite"]
    by_provider_id = lib_index["by_provider_id"]
    by_title_key = lib_index["by_title_key"]
    paired_gids: set[str] = set()
    for gid_a in ordered_gids:
        if gid_a in paired_gids:
            continue
        item_a = lib_by_gid[gid_a]
        _, ga, ef_a, ep_a, arch_a, ex_a, under_a, id_a, ver_a, rich_a = item_a
        peer_gids: set[str] = set()
        for code in id_a["dlsite_codes"]:
            peer_gids.update(by_dlsite.get(code, ()))
        for pid in id_a["provider_ids"]:
            peer_gids.update(by_provider_id.get(pid, ()))
        for tk in id_a["title_keys"]:
            peer_gids.update(by_title_key.get(tk, ()))
        peers = sorted(p for p in peer_gids if p > gid_a and p in lib_by_gid and p not in paired_gids)
        for gid_b in peers:
            item_b = lib_by_gid[gid_b]
            _, gb, ef_b, ep_b, arch_b, ex_b, under_b, id_b, ver_b, rich_b = item_b
            if not (under_a or under_b):
                continue
            if ef_a and ef_b and ef_a == ef_b:
                continue
            reason = ""
            if id_a["dlsite_codes"] and (id_a["dlsite_codes"] & id_b["dlsite_codes"]):
                reason = "dlsite_code"
            elif id_a["provider_ids"] and (id_a["provider_ids"] & id_b["provider_ids"]):
                reason = "provider_id"
            elif id_a["title_keys"] and (id_a["title_keys"] & id_b["title_keys"]):
                reason = "title_match"
            if not reason:
                continue

            vcmp = _upgrade.compare_versions(ver_a, ver_b)
            # Only pair when one is missing/archived while the other exists, or versions strictly differ.
            if not ((ex_a != ex_b) or (arch_a != arch_b) or (vcmp in (1, -1))):
                continue

            # Determine which entry holds the NEWER installed path on disk.
            if ex_a and not ex_b:
                new_item, old_item = item_a, item_b
                new_ver, old_ver = ver_a, ver_b
            elif ex_b and not ex_a:
                new_item, old_item = item_b, item_a
                new_ver, old_ver = ver_b, ver_a
            elif arch_a and not arch_b and ex_b:
                new_item, old_item = item_b, item_a
                new_ver, old_ver = ver_b, ver_a
            elif arch_b and not arch_a and ex_a:
                new_item, old_item = item_a, item_b
                new_ver, old_ver = ver_a, ver_b
            elif vcmp == 1:
                new_item, old_item = item_b, item_a
                new_ver, old_ver = ver_b, ver_a
            elif vcmp == -1:
                new_item, old_item = item_a, item_b
                new_ver, old_ver = ver_a, ver_b
            else:
                continue

            new_gid, new_g, new_ef, _new_ep, _new_arch, new_ex, _new_under, _, _, rich_new = new_item
            old_gid, old_g, old_ef, _old_ep, old_arch, _old_ex, _old_under, _, _, rich_old = old_item
            if not new_ex:
                continue

            # Keep the richer-catalog gid (e.g. archived game with F95zone metadata) and remove the redundant one.
            if rich_old > rich_new:
                keep_gid, keep_g, merge_remove = old_gid, old_g, new_gid
            else:
                keep_gid, keep_g, merge_remove = new_gid, new_g, old_gid

            old_exists = bool(old_ef) and os.path.isdir(old_ef) and not _upgrade._is_same_or_nested(old_ef, new_ef)
            saves = (
                _upgrade.detect_folder_saves(
                    old_ef, str(old_g.get("runner") or ""), new_ef, str(new_g.get("runner") or "")
                )
                if old_exists
                else {"total_files": 0, "total_bytes": 0, "locations": [], "summary": ""}
            )
            vcmp_eff = _upgrade.compare_versions(old_ver, new_ver)
            relation = "upgrade" if vcmp_eff == 1 else ("relink" if (old_arch or not old_exists) else "possible_upgrade")

            paired_gids.add(gid_a)
            paired_gids.add(gid_b)
            upgraded_gids.add(old_gid)
            upgraded_gids.add(new_gid)
            upgrades.append({
                "gid": keep_gid,
                "existing_name": str(keep_g.get("name") or keep_gid),
                "existing_runner": str(old_g.get("runner") or "proton"),
                "existing_path": str(old_g.get("path") or ""),
                "existing_archived": bool(old_arch),
                "old_folder": old_ef,
                "old_folder_exists": old_exists,
                "old_version": old_ver,
                "new_folder": new_ef,
                "target": str(new_g.get("path") or ""),
                "runner": str(new_g.get("runner") or "proton"),
                "engine": "",
                "detail": str(new_g.get("name") or new_gid),
                "new_version": new_ver,
                "relation": relation,
                "match_reason": reason,
                "saves": saves,
                "merge_remove_gid": merge_remove,
                "older_folders": [],
            })
            break

    if upgraded_gids:
        removed = [r for r in removed if r.get("gid") not in upgraded_gids]
        duplicate_entries = [
            d for d in duplicate_entries
            if d.get("gid") not in upgraded_gids and d.get("kept_gid") not in upgraded_gids
        ]

    return {
        "ok": True,
        "parent": norm_parent,
        "ready": ready,
        "needs_selection": needs_selection,
        "upgrades": upgrades,
        "removed": removed,
        "duplicate_entries": duplicate_entries,
        "already_in_library": already_in_library,
        "skipped": skipped,
    }

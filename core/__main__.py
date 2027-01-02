"""core CLI — unified JSON & shell interface shared by the Qt GUI, bash TUI, and runners.

Subcommands:
  launch, command, add, set, remove,
  detect, reconcile, variants, gpus, protons, icon, locale-check,
  upscale-show, upscale-render, upscale-note,
  tools-status, tools-toggle, rpgmaker-fix-pkg,
  strays, kill-strays, stop-session
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import sys
import threading

_TLS = threading.local()


def _jprint(obj):
    cap = getattr(_TLS, "capture", None)
    if cap is not None:
        cap.append(obj)
        return
    print(json.dumps(obj, ensure_ascii=False))


def _sync_rpgmaker_plugins(path, gid=""):
    if not path or not os.path.exists(path):
        return []
    from . import tools_rpgmaker
    root = path if os.path.isdir(path) else os.path.dirname(path)
    return tools_rpgmaker.sync_installed_plugins(root, game_id=gid)


def _launch(args):
    from . import commands, store
    game = store.load_games().get(args.gid)
    if not game:
        print(f"error: unknown game id '{args.gid}'", file=sys.stderr)
        return 1
    path = game.get("path", "")
    if not os.path.exists(path):
        print(f"error: path no longer exists: {path}", file=sys.stderr)
        return 1
    _sync_rpgmaker_plugins(path, args.gid)
    extra_env = commands.extra_env(game, unfiltered=commands.filter_disabled(game))
    os.environ.update(extra_env)
    if commands.filter_disabled(game):
        commands.disable_filter_env(os.environ)
    argv = commands.build_command(game, args.gid)
    os.execv(argv[0], argv)
    return 0


def _command(args):
    from . import commands, store
    game = store.load_games().get(args.gid)
    if not game:
        _jprint({"error": f"unknown game id '{args.gid}'"})
        return 1
    updated_plugins = []
    if getattr(args, "sync_plugins", False):
        updated_plugins = _sync_rpgmaker_plugins(game.get("path", ""), args.gid)
    unfiltered = args.mode == "unfiltered"
    if unfiltered:
        argv = commands.build_unfiltered_command(game, args.gid)
        disable_vk = True
    else:
        argv = commands.build_command(game, args.gid)
        disable_vk = commands.filter_disabled(game)
    extra_env = commands.extra_env(game, unfiltered=unfiltered)
    mode_label = commands.run_mode(game, args.gid, unfiltered=unfiltered)
    env_parts = [f"{k}={shlex.quote(v)}" for k, v in extra_env.items()]
    if disable_vk:
        env_parts.append("DISABLE_VKBASALT=1")
    cmd_parts = env_parts + [shlex.quote(a) for a in argv]
    _jprint({
        "argv": argv,
        "extra_env": extra_env,
        "disable_vkbasalt": disable_vk,
        "mode": mode_label,
        "command": " ".join(cmd_parts),
        "updated_plugins": updated_plugins,
    })
    return 0


def _fail(reason):
    _jprint({"ok": False, "error": reason})
    print(f"error: {reason}", file=sys.stderr)
    return 1


def _add(args):
    from . import library, store
    from datetime import datetime, timezone
    catalog_only = bool(getattr(args, "catalog_only", False))
    data = {
        "name": args.name,
        "runner": args.runner,
        "path": "" if catalog_only and not args.path else args.path,
        "variant": args.variant,
        "gpu": args.gpu,
        "fps": args.fps,
        "hud": args.hud,
        "prefix_mode": args.prefix_mode,
        "lang": args.lang,
        "upscale": args.upscale,
        "shaders": args.shaders,
    }
    if catalog_only:
        cat = library.default_catalog()
        cat["archived"] = "1"
        cat["added_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        data["catalog"] = cat
    for field in list(data):
        data[field] = library.normalize_field(field, data[field])
    reason = library.validate_entry(data)
    if reason:
        return _fail(reason)
    holder = {}

    def _insert(games):
        reason = library.validate_entry(data, games=games)
        if reason:
            holder["error"] = reason
            return
        gid = store.unique_id(games, library.slugify(data.get("name", "")))
        games[gid] = data
        holder["gid"] = gid

    store.mutate_games(_insert)
    if holder.get("error"):
        return _fail(holder["error"])
    if getattr(_TLS, "capture", None) is not None:
        _jprint({"ok": True, "gid": holder["gid"]})
    else:
        print(holder["gid"])
    return 0


def _set(args):
    from . import library, store
    reason = library.validate_field(args.field, args.value)
    if reason:
        return _fail(reason)
    value = library.normalize_field(args.field, args.value)
    result = {}

    def _apply(games):
        if args.gid not in games:
            result["error"] = f"unknown game id '{args.gid}'"
            return
        candidate = dict(games[args.gid])
        candidate[args.field] = value
        check_dups = games if args.field == "path" else None
        reason = library.validate_entry(candidate, games=check_dups, gid=args.gid)
        if reason:
            result["error"] = reason
            return
        games[args.gid] = candidate

    store.mutate_games(_apply)
    if result.get("error"):
        return _fail(result["error"])
    return 0


def _remove(args):
    from . import store
    store.remove_game(args.gid)
    return 0


def _list(args):
    from . import store
    _jprint({"games": store.load_games()})
    return 0


def _detect(args):
    from . import detect
    summary = detect.detect_summary(args.path)
    if args.json:
        _jprint(summary)
    else:
        print(
            f"{summary['engine']}|{summary['runner']}|{summary['confidence']}|"
            f"{summary['root']}|{summary['detail']}"
        )
    return 0


def _scan_folder(args):
    from . import detect
    res = detect.scan_folder(args.path)
    _jprint(res)
    return 0 if res.get("ok") else 1


def _match_upgrade(args):
    from . import upgrade
    res = upgrade.match_existing_game(args.path, runner=args.runner or "", name=args.name or "")
    _jprint(res)
    return 0 if res.get("ok") else 1


def _apply_upgrade(args):
    from . import upgrade
    res = upgrade.apply_upgrade(
        args.gid,
        args.path,
        new_runner=args.runner or "",
        new_version=args.version or "",
        migrate_saves_flag=bool(args.migrate_saves),
        remove_old_folder_flag=bool(args.remove_old),
        merge_remove_gid=args.merge_remove_gid or "",
        protected_dirs=args.protected_dir or None,
    )
    _jprint(res)
    return 0 if res.get("ok") else 1


def _trash_folder(args):
    from . import store, upgrade
    saves_copied = 0
    saves_backup_dir = ""
    if args.migrate_saves_to:
        mres = upgrade.migrate_saves(
            args.old_folder,
            args.migrate_saves_to,
            old_runner=args.old_runner or "",
            new_runner=args.new_runner or "",
            gid=args.gid or "game",
        )
        if not mres.get("ok"):
            _jprint({
                "ok": False,
                "error": mres.get("error") or "Save migration failed.",
                "saves_copied": mres.get("copied", 0),
            })
            return 1
        saves_copied = int(mres.get("copied") or 0)
        saves_backup_dir = str(mres.get("backup_dir") or "")
    res = upgrade.trash_old_folder(
        args.old_folder,
        new_folder=args.new_folder or args.migrate_saves_to or "",
        games=store.load_games(),
        skip_gids=set(args.skip_gid) if args.skip_gid else None,
        protected_dirs=args.protected_dir or None,
    )
    res["saves_copied"] = saves_copied
    res["saves_backup_dir"] = saves_backup_dir
    _jprint(res)
    return 0 if res.get("ok") else 1


def _reconcile(args):
    from . import detect
    res = detect.reconcile(args.path, args.runner)
    if args.json:
        _jprint(res)
    else:
        print(f"{res['runner']}|{res['target']}|{res['severity']}|{res['message']}")
    return 0


def _metadata(_args):
    from . import commands, library, paths, system, upscale
    _jprint({
        "variants": system.variant_catalog(),
        "upscale_filters": upscale.filter_metadata(),
        "locales": [""] + list(paths.LOCALES),
        "dev_statuses": list(library.DEV_STATUSES),
        "user_statuses": list(library.USER_STATUSES),
        "providers": [p for p in library.CATALOG_PROVIDERS if p != "manual"],
        "runners": list(library.RUNNERS),
        "hud_toggles": [
            {"field": field, "keys": list(keys), "default": default}
            for field, keys, default in commands.HUD_TOGGLES
        ],
        "hud_positions": list(commands.HUD_POSITIONS),
        "fps_presets": ["off", "vsync", "30", "60", "90", "120", "144"],
        "present_modes": ["auto", "fifo", "mailbox", "fifo_relaxed", "immediate"],
        "fps_methods": ["auto", "dxvk", "early", "late"],
    })
    return 0


def _variants(args):
    from . import system, upscale
    _jprint({
        "variants": system.variant_catalog(),
        "upscale_filters": upscale.filter_metadata(),
    })
    return 0


def _gpus(args):
    from . import system
    fp = system.gpu_fingerprint()
    if not args.refresh:
        cached, stale = system.gpu_cache(fingerprint=fp)
        if cached and not stale:
            gpus = cached
        elif cached:
            # Return stale cache immediately without waking sleeping GPUs.
            gpus = cached
        else:
            # Non-waking DRM sysfs summary when cache is cold and --refresh wasn't requested.
            gpus = ["auto (discrete GPU preferred)"]
    else:
        details = system.list_gpu_details()
        gpus = ["auto (discrete GPU preferred)"] + [g["name"] for g in details]
        if len(gpus) > 1:
            system.save_gpu_cache(gpus, fp, details=details)
    if args.json:
        # Read DRM sysfs directly without invoking glxinfo 3 times on every call.
        conn_vs = system.connector_gpu_vendors()
        disp_v = "" if conn_vs else system.display_gpu_vendor()
        present_vs = sorted(set(conn_vs) | ({disp_v} if disp_v else set()))
        output_v = (disp_v if disp_v and disp_v in conn_vs else (conn_vs[0] if conn_vs else disp_v))
        _jprint({
            "gpus": gpus,
            "present_vendors": present_vs,
            "output_vendor": output_v,
            "display_vendor": disp_v,
        })
    else:
        for name in gpus:
            print(name)
    return 0


def _protons(args):
    from . import system
    _jprint({"protons": system.list_protons()})
    return 0


def _icon(args):
    from . import icons, store
    game = store.load_games().get(args.gid)
    if not game:
        _jprint({"gid": args.gid, "icon": ""})
        return 0
    path = icons.resolve_icon(game.get("runner", ""), game.get("path", ""), args.gid)
    _jprint({"gid": args.gid, "icon": path or ""})
    return 0


def _locale_check(args):
    from . import system
    _jprint({"locale": args.locale, "available": system.locale_available(args.locale)})
    return 0


def _upscale_show(args):
    from . import upscale
    prof = upscale.profile(args.gid)
    mon = upscale._size(prof.get("output"))
    rec = upscale.recommend(prof, mon=mon)
    _jprint(dict(prof, verdict=rec["verdict"], scale=rec["scale"], recommend=rec))
    return 0


def _upscale_render(args):
    from . import upscale
    prof = upscale.profile(args.gid)
    print(f"{prof['render']} {prof['output']}")
    return 0


def _upscale_note(args):
    from . import upscale
    upscale.note(
        args.gid, input=args.input, cnn=args.cnn, out=args.out,
        render=args.render, output=args.output,
    )
    prof = upscale.profile(args.gid)
    rec = upscale.recommend(prof)
    print(
        f"upscale: {rec['verdict']} input={prof['observed_input'] or '-'} "
        f"cnn={prof['observed_cnn'] or '-'} out={prof['output'] or '-'}"
    )
    return 0


def _tools_status(args):
    from . import detect, store, tools_renpy, tools_rpgmaker, tools_rpgmaker_decrypt, tools_unren
    path = args.path or ""
    gid = args.gid or ""
    if gid and not path:
        game = store.load_games().get(gid) or {}
        path = game.get("path", "")
    det = detect.detect_summary(path) if path else {
        "engine": "unknown", "runner": "ask", "confidence": "low",
        "root": "", "detail": "", "target": "", "arch": "",
        "supports_rpgmaker_tools": False, "supports_renpy_tools": False,
    }
    root = det.get("root") or (path if os.path.isdir(path) else os.path.dirname(path))
    if det.get("supports_rpgmaker_tools") and root:
        js_dir = tools_rpgmaker.find_js_dir(root)
        plugins_text = None
        if js_dir is not None:
            try:
                plugins_text, _enc, _bom = tools_rpgmaker._read_plugins_text(js_dir / "plugins.js")
            except OSError:
                plugins_text = ""
        updated_plugins = tools_rpgmaker.sync_installed_plugins(
            root, game_id=gid, js_dir=js_dir, plugins_text=plugins_text,
        )
        rpg = tools_rpgmaker.status(
            root, game_id=gid, js_dir=js_dir, plugins_text=plugins_text,
        )
        rpg["updated_plugins"] = updated_plugins
        rpg["decrypter"] = tools_rpgmaker_decrypt.scan_game(root)
    else:
        rpg = {"supported": False}
    if det.get("supports_renpy_tools") and (path or root):
        rp = tools_renpy.status(path or root, game_id=gid)
        rp["unren"] = tools_unren.status(path or root, game_id=gid)
    else:
        rp = {"supported": False}
    _jprint({
        "gid": gid,
        "detect": det,
        "rpgmaker": rpg,
        "renpy": rp,
    })
    return 0


def _tools_toggle(args):
    from . import detect, store, tools_renpy, tools_rpgmaker, tools_unren
    path = args.path or ""
    gid = args.gid or ""
    if gid and not path:
        game = store.load_games().get(gid) or {}
        path = game.get("path", "")
    if not path:
        _jprint({"ok": False, "message": "Game path is empty."})
        return 1
    det = detect.detect_summary(path)
    root = det.get("root") or (path if os.path.isdir(path) else os.path.dirname(path))
    enabled = args.state == "on"
    tool = args.tool
    if tool in ("hide_textbox", "no_alt_skip", "save_slots_100", "live_editor"):
        res = tools_rpgmaker.toggle_plugin(root, tool, enabled, game_id=gid)
    elif tool == "renpy_urm":
        res = tools_renpy.toggle_urm(path or root, enabled, game_id=gid)
    elif tool == "renpy_textbox":
        res = tools_renpy.toggle_textbox(path or root, enabled, game_id=gid)
    elif tool in tools_unren.TWEAKS:
        res = tools_unren.toggle_tweak(path or root, tool, enabled, game_id=gid)
    else:
        _jprint({"ok": False, "message": f"Unknown tool '{tool}'."})
        return 1
    _jprint(res)
    return 0 if res.get("ok") else 1


def _unren_action(args):
    from . import store, tools_unren
    path = args.path or ""
    gid = args.gid or ""
    if gid and not path:
        game = store.load_games().get(gid) or {}
        path = game.get("path", "")
    if not path:
        _jprint({"ok": False, "message": "Game path is empty.", "logs": []})
        return 1
    res = tools_unren.run_action(
        path,
        args.action,
        overwrite=args.overwrite,
        try_harder=args.try_harder,
        game_id=gid,
    )
    _jprint(res)
    return 0 if res.get("ok") else 1


def _rpgmaker_fix_pkg(args):
    from . import detect, paths, store, tools_rpgmaker
    path = args.path or ""
    gid = args.gid or ""
    if gid and not path:
        game = store.load_games().get(gid) or {}
        path = game.get("path", "")
    det = detect.detect_summary(path) if path else {}
    root = det.get("root") or (path if os.path.isdir(path) else os.path.dirname(path))
    res = tools_rpgmaker.apply_package_fixes(
        root, game_id=gid, backup_dir=paths.BACKUPS_DIR
    )
    _jprint(res)
    return 0 if res.get("ok") else 1


def _rpgmaker_ensure_package(args):
    from . import tools_rpgmaker
    _jprint(tools_rpgmaker.ensure_root_package_json(args.path))
    return 0


def _rpgmaker_layout(args):
    from . import detect
    _jprint(detect.rpgmaker_layout(args.path))
    return 0


def _rpgmaker_decrypt(args):
    from . import detect, store, tools_rpgmaker_decrypt
    path = args.path or ""
    gid = args.gid or ""
    if gid and not path:
        game = store.load_games().get(gid) or {}
        path = game.get("path", "")
    if not path:
        _jprint({"ok": False, "message": "Game path is empty.", "logs": []})
        return 1
    det = detect.detect_summary(path)
    root = det.get("root") or (path if os.path.isdir(path) else os.path.dirname(path))
    res = tools_rpgmaker_decrypt.decrypt_folders(
        root,
        folders=args.folder or None,
        images_only=args.images_only,
        output_subdir=args.output_dir,
        overwrite=args.overwrite,
        ignore_fake_header=args.ignore_header,
        custom_key=args.key,
    )
    _jprint(res)
    return 0 if res.get("ok") else 1


def _strays(args):
    from . import process, store
    game = store.load_games().get(args.gid)
    if not game:
        _jprint({"pids": []})
        return 0
    pids = process.find_strays(process.stray_token(game))
    _jprint({"pids": pids})
    return 0


def _kill_strays(args):
    from . import process, store
    game = store.load_games().get(args.gid)
    if not game:
        _jprint({"killed": False})
        return 0
    killed = process.kill_strays(process.stray_token(game))
    _jprint({"killed": killed})
    return 0


def _stop_session(args):
    from . import process, store
    game = store.load_games().get(args.gid)
    res = {"ok": True, "error": ""}
    if game:
        res = process.stop_session(game.get("path", ""), runner=game.get("runner", "proton"),
                                   gid=args.gid)
    _jprint({"stopped": bool(res.get("ok")), "ok": bool(res.get("ok")),
             "error": res.get("error", "")})
    return 0 if res.get("ok") else 1


_NET_SUBCOMMANDS = frozenset({
    "catalog-search",
    "catalog-lookup",
    "catalog-fetch-cover",
    "catalog-check-updates",
    "catalog-auto-enrich",
    "provider-auth-test",
    "f95-downloads",
    "update-install",
})


def _read_secret_stdin() -> str:
    cap = getattr(_TLS, "stdin_data", None)
    if cap is not None:
        return str(cap)
    # Inside the persistent NDJSON worker, never consume the control pipe.
    if getattr(_TLS, "capture", None) is not None:
        return ""
    return sys.stdin.read()


def _catalog_set(args):
    from . import library, store
    raw_val = args.value
    if args.field in ("tags", "sources"):
        try:
            val = json.loads(raw_val)
        except ValueError as exc:
            return _fail(f"invalid JSON for catalog.{args.field}: {exc}")
    elif args.field == "rating":
        val = raw_val
    else:
        val = raw_val
    reason = library.validate_catalog_field(args.field, val)
    if reason:
        return _fail(reason)
    result = {}

    def _apply(games):
        if args.gid not in games:
            result["error"] = f"unknown game id '{args.gid}'"
            return
        cand = dict(games[args.gid])
        cat = dict(cand.get("catalog") if isinstance(cand.get("catalog"), dict) else library.default_catalog())
        cat[args.field] = val
        cand["catalog"] = library.normalize_catalog(cat)
        err = library.validate_entry(cand, games=None, gid=args.gid)
        if err:
            result["error"] = err
            return
        games[args.gid] = cand

    store.mutate_games(_apply)
    if result.get("error"):
        return _fail(result["error"])
    _jprint({"ok": True})
    return 0


def _catalog_archive(args):
    from . import library, store
    from datetime import datetime, timezone
    archived = "1" if args.state == "on" else "0"
    result = {}

    def _apply(games):
        if args.gid not in games:
            result["error"] = f"unknown game id '{args.gid}'"
            return
        cand = dict(games[args.gid])
        cat = dict(cand.get("catalog") if isinstance(cand.get("catalog"), dict) else library.default_catalog())
        cat["archived"] = archived
        if not cat.get("added_at"):
            cat["added_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        cand["catalog"] = library.normalize_catalog(cat)
        if args.clear_path and archived == "1":
            cand["path"] = ""
        err = library.validate_entry(cand, games=games, gid=args.gid)
        if err:
            result["error"] = err
            return
        games[args.gid] = cand

    store.mutate_games(_apply)
    if result.get("error"):
        return _fail(result["error"])
    _jprint({"ok": True, "archived": archived})
    return 0


def _catalog_detect_local(args):
    from . import catalog_local, store
    path = args.path or ""
    runner = args.runner or ""
    name = args.name or ""
    if args.gid:
        game = store.load_games().get(args.gid) or {}
        path = path or game.get("path", "")
        runner = runner or game.get("runner", "")
        name = name or game.get("name", "")
    _jprint(catalog_local.detect_local_metadata(path=path, runner=runner, name=name))
    return 0


def _catalog_promote_cover(args):
    from . import icons
    try:
        dst = icons.promote_cover_as_icon(args.cover, args.gid)
    except ValueError as exc:
        return _fail(str(exc))
    _jprint({"ok": True, "gid": args.gid, "icon": dst})
    return 0


def _provider_list(_args):
    from . import providers
    _jprint({"providers": providers.list_providers()})
    return 0


def _catalog_search(args):
    from . import providers
    pids = [p.strip() for p in (args.providers or "").split(",") if p.strip()] or None
    _jprint(providers.search_providers(args.query, provider_ids=pids, limit=args.limit))
    return 0


def _catalog_lookup(args):
    from . import providers
    _jprint(providers.lookup_ref(args.ref, provider_id=args.provider or ""))
    return 0


def _catalog_fetch_cover(args):
    from .providers import base, covers
    try:
        local_path = covers.download_cover(args.url)
    except base.ProviderError as exc:
        return _fail(str(exc))
    _jprint({"ok": True, "cover": local_path})
    return 0


def _catalog_check_updates(args):
    from . import library, store
    from .providers import base, dlsite, f95zone, ryuugames
    from datetime import datetime, timezone
    import time
    games = store.load_games()
    target_gids = [args.gid] if args.gid else list(games.keys())
    f95_gid_to_tid: dict[str, str] = {}
    ryuu_targets: list[tuple[str, dict]] = []
    dlsite_targets: list[tuple[str, dict]] = []

    for gid in target_gids:
        game = games.get(gid)
        if not isinstance(game, dict):
            continue
        cat = game.get("catalog") if isinstance(game.get("catalog"), dict) else {}
        for src in (cat.get("sources") or []):
            if not isinstance(src, dict):
                continue
            prov_name = str(src.get("provider") or "").lower()
            if prov_name == "f95zone" and gid not in f95_gid_to_tid:
                tid = f95zone.parse_thread_id(src.get("id") or src.get("url") or "")
                if tid:
                    f95_gid_to_tid[gid] = tid
            elif prov_name == "ryuugames" and src.get("url") and ryuugames.parse_ryuugames_slug(src.get("url")):
                if not any(g == gid for g, _ in ryuu_targets):
                    ryuu_targets.append((gid, src))
            elif prov_name == "dlsite" and (src.get("id") or src.get("url")):
                if not any(g == gid for g, _ in dlsite_targets):
                    dlsite_targets.append((gid, src))

    total_checked = len(f95_gid_to_tid) + len(ryuu_targets) + len(dlsite_targets)
    if total_checked == 0:
        _jprint({"ok": True, "checked": 0, "updated": [], "versions": {}, "errors": {}})
        return 0

    errors: dict[str, str] = {}
    f95_versions: dict[str, str] = {}
    if f95_gid_to_tid:
        f95_prov = f95zone.F95zoneProvider()
        try:
            f95_versions = f95_prov.check_updates(list(f95_gid_to_tid.values()))
        except base.ProviderError as exc:
            errors["f95zone"] = str(exc)

    ryuu_results: dict[str, dict] = {}
    if ryuu_targets:
        ryuu_prov = ryuugames.RyuugamesProvider()
        for idx, (gid, src) in enumerate(ryuu_targets):
            if idx > 0:
                time.sleep(0.35)
            try:
                res = ryuu_prov.check_update(src)
                if res:
                    ryuu_results[gid] = res
            except base.ProviderError as exc:
                errors["ryuugames"] = str(exc)

    dlsite_results: dict[str, dict] = {}
    if dlsite_targets:
        dl_prov = dlsite.DlsiteProvider()
        for idx, (gid, src) in enumerate(dlsite_targets):
            if idx > 0:
                time.sleep(0.35)
            try:
                res = dl_prov.check_update(src)
                if res:
                    dlsite_results[gid] = res
            except base.ProviderError as exc:
                errors["dlsite"] = str(exc)

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    updated = []
    updated_gids: set[str] = set()

    def _apply(items):
        # 1. F95zone batch results
        for gid, tid in f95_gid_to_tid.items():
            if gid not in items:
                continue
            cand = dict(items[gid])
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
                    updated.append({"gid": gid, "provider": "f95zone", "thread_id": tid, "latest_version": ver})
                    updated_gids.add(gid)
            cand["catalog"] = library.normalize_catalog(cat)
            items[gid] = cand

        # 2. Ryuugames per-source results
        for gid, res in ryuu_results.items():
            if gid not in items:
                continue
            cand = dict(items[gid])
            cat = dict(cand.get("catalog") if isinstance(cand.get("catalog"), dict) else library.default_catalog())
            srcs = [dict(s) if isinstance(s, dict) else s for s in (cat.get("sources") or [])]
            has_f95 = gid in f95_gid_to_tid and bool(f95_versions.get(f95_gid_to_tid[gid]))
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
                if gid not in updated_gids and (
                    library.versions_differ(cat.get("installed_version", ""), ver, cat.get("ignored_version", ""))
                    or (ver != prev_lat and not cat.get("installed_version"))
                ):
                    updated.append({"gid": gid, "provider": "ryuugames", "latest_version": ver})
                    updated_gids.add(gid)
            cand["catalog"] = library.normalize_catalog(cat)
            items[gid] = cand

        # 3. DLsite per-source ISO date comparison (NEVER write ISO date into latest_version)
        for gid, res in dlsite_results.items():
            if gid not in items:
                continue
            cand = dict(items[gid])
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
                            if gid not in updated_gids and ign != f"{library.DLSITE_IGNORE_PREFIX}{new_date.lower()}" and ign_dl != new_date:
                                updated.append({"gid": gid, "provider": "dlsite", "updated_date": new_date})
                                updated_gids.add(gid)
                        else:
                            extra["last_seen_update_date"] = seen
                        s["extra"] = extra
            cat["sources"] = srcs
            cand["catalog"] = library.normalize_catalog(cat)
            items[gid] = cand

    store.mutate_games(_apply)
    if errors and not f95_versions and not ryuu_results and not dlsite_results:
        first_err = next(iter(errors.values()))
        _jprint({"ok": False, "error": first_err, "checked": total_checked, "updated": [], "errors": errors})
        return 1
    _jprint({
        "ok": True,
        "checked": total_checked,
        "updated": updated,
        "versions": {gid: f95_versions.get(tid, "") for gid, tid in f95_gid_to_tid.items()},
        "errors": errors,
        "last_checked_at": now_iso,
    })
    return 0


def _catalog_auto_enrich(args):
    from . import catalog_enrich
    order = [p.strip() for p in (args.providers or "").split(",") if p.strip()] or None
    gids = list(args.gid) if args.gid else None
    res = catalog_enrich.enrich_games(
        gids=gids,
        only_missing=bool(args.only_missing),
        provider_order=order,
        update_name=not bool(args.no_rename),
        update_icon=not bool(args.no_icon),
        dry_run=bool(args.dry_run),
    )
    _jprint(res)
    return 0


def _catalog_repair_f95(_args):
    from . import catalog_enrich
    _jprint(catalog_enrich.repair_f95_catalog_entries())
    return 0


def _provider_auth_status(_args):
    from .providers import auth
    _jprint(auth.provider_auth_status())
    return 0


def _provider_auth_set(args):
    from .providers import auth
    if not args.from_stdin:
        return _fail("Pass --from-stdin to avoid exposing session cookies in argv.")
    raw = _read_secret_stdin()
    try:
        res = auth.set_provider_cookie(args.provider, raw)
    except ValueError as exc:
        return _fail(str(exc))
    _jprint(res)
    return 0


def _provider_auth_clear(args):
    from .providers import auth
    try:
        res = auth.clear_provider_cookie(args.provider)
    except ValueError as exc:
        return _fail(str(exc))
    _jprint(res)
    return 0


def _provider_auth_test(args):
    from .providers import base, f95zone
    if args.provider != "f95zone":
        return _fail(f"Auth test is not supported for '{args.provider}'.")
    prov = f95zone.F95zoneProvider()
    try:
        res = prov.test_connection()
    except base.ProviderError as exc:
        return _fail(str(exc))
    _jprint(res)
    return 0


def _prefix_info(args):
    from . import prefix, store
    games = store.load_games()
    game = games.get(args.gid)
    if not isinstance(game, dict):
        return _fail(f"unknown game id '{args.gid}'")
    _jprint(prefix.inspect_prefix(args.gid, game))
    return 0


def _prefix_cmd(args):
    from . import prefix, store
    games = store.load_games()
    game = games.get(args.gid)
    if not isinstance(game, dict):
        return _fail(f"unknown game id '{args.gid}'")
    res = prefix.build_prefix_tool_cmd(args.gid, game, args.tool, verbs=args.verb)
    _jprint(res)
    return 0 if res.get("ok") else 1


def _prefix_reset(args):
    from . import prefix, store
    games = store.load_games()
    game = games.get(args.gid)
    if not isinstance(game, dict):
        return _fail(f"unknown game id '{args.gid}'")
    res = prefix.reset_prefix(args.gid, game, games=games)
    _jprint(res)
    return 0 if res.get("ok") else 1


def _saves_inspect(args):
    from . import saves, store
    games = store.load_games()
    game = games.get(args.gid)
    if not isinstance(game, dict):
        return _fail(f"unknown game id '{args.gid}'")
    det = saves.detect_all_saves(args.gid, game)
    det["snapshots"] = saves.list_snapshots(args.gid)
    _jprint(det)
    return 0


def _saves_snapshot(args):
    from . import saves, store
    games = store.load_games()
    game = games.get(args.gid)
    if not isinstance(game, dict):
        return _fail(f"unknown game id '{args.gid}'")
    res = saves.create_snapshot(args.gid, game, label=args.label or "")
    _jprint(res)
    return 0 if res.get("ok") else 1


def _saves_list(args):
    from . import saves
    _jprint({"ok": True, "snapshots": saves.list_snapshots(args.gid)})
    return 0


def _saves_restore(args):
    from . import saves, store
    games = store.load_games()
    game = games.get(args.gid)
    if not isinstance(game, dict):
        return _fail(f"unknown game id '{args.gid}'")
    res = saves.restore_snapshot(args.gid, game, args.id)
    _jprint(res)
    return 0 if res.get("ok") else 1


def _saves_delete(args):
    from . import saves
    res = saves.delete_snapshot(args.gid, args.id)
    _jprint(res)
    return 0 if res.get("ok") else 1


def _library_export(args):
    from . import portable
    res = portable.export_library(args.output, include_covers=bool(args.include_covers), fmt=args.format)
    _jprint(res)
    return 0 if res.get("ok") else 1


def _library_import(args):
    from . import portable
    res = portable.import_library(args.input, mode=args.mode, dry_run=bool(args.dry_run))
    _jprint(res)
    return 0 if res.get("ok") else 1


def _desktop_entry_create(args):
    from . import desktop_entry, store
    game = store.load_games().get(args.gid)
    if not isinstance(game, dict):
        return _fail(f"unknown game id '{args.gid}'")
    res = desktop_entry.create_desktop_entry(args.gid, game)
    _jprint(res)
    return 0 if res.get("ok") else 1


def _desktop_entry_remove(args):
    from . import desktop_entry
    res = desktop_entry.remove_desktop_entry(args.gid)
    _jprint(res)
    return 0 if res.get("ok") else 1


def _desktop_entry_status(args):
    from . import desktop_entry
    _jprint(desktop_entry.desktop_entry_status(args.gid))
    return 0


def _f95_downloads(args):
    from . import f95_downloads
    res = f95_downloads.fetch_f95_thread_downloads(args.ref, force=bool(getattr(args, "force", False)))
    _jprint(res)
    return 0 if res.get("ok") else 1


def _cascade_downloads(args):
    from . import downloader
    res = downloader.list_cascade_downloads(downloads_dir=args.downloads_dir or "")
    _jprint(res)
    return 0


def _update_preview(args):
    from . import updater
    res = updater.update_preview(args.gid)
    _jprint(res)
    return 0 if res.get("ok") else 1


def _update_install(args):
    from . import updater
    import signal
    import threading
    stream = bool(getattr(args, "stream", False))
    cancel_evt = threading.Event()

    def _on_term(_sig, _frame):
        cancel_evt.set()

    prev_term = None
    prev_int = None
    install_signals = stream and threading.current_thread() is threading.main_thread()
    if install_signals:
        prev_term = signal.signal(signal.SIGTERM, _on_term)
        prev_int = signal.signal(signal.SIGINT, _on_term)

    def _emit_cb(payload: dict) -> None:
        if stream:
            print(json.dumps(payload, ensure_ascii=False), flush=True)

    try:
        res = updater.install_game_update(
            args.gid,
            install_dir=args.install_dir or "",
            url=args.url or "",
            archive_path=args.archive or "",
            new_version=args.version or "",
            password=args.password or "",
            migrate_saves=not bool(args.no_migrate_saves),
            remove_old=not bool(args.keep_old),
            delete_archive=bool(args.delete_archive),
            download_backend=args.backend or "auto",
            progress_cb=_emit_cb if stream else None,
            cancel_event=cancel_evt,
        )
    finally:
        if install_signals:
            if prev_term is not None:
                signal.signal(signal.SIGTERM, prev_term)
            if prev_int is not None:
                signal.signal(signal.SIGINT, prev_int)

    if stream:
        if not res.get("ok"):
            print(json.dumps(res, ensure_ascii=False), flush=True)
    else:
        _jprint(res)
    return 0 if res.get("ok") else 1


def _worker(_args):
    """Persistent NDJSON RPC worker for the Qt GUI (eliminates per-call Python startup).

    Local RPCs and external network provider calls use separate thread pools so
    slow HTTP requests never stall local game detection, previews, or tools.
    """
    parser = build_parser()
    out_lock = threading.Lock()
    # Duplicate fd 1 for the NDJSON protocol and redirect fd 1 / sys.stdout to
    # stderr so accidental print() calls or child-process output can never
    # corrupt protocol frames.
    rpc_fd = os.dup(1)
    rpc_out = os.fdopen(rpc_fd, "w", encoding="utf-8")
    os.dup2(2, 1)
    orig_stdout = sys.stdout
    sys.stdout = sys.stderr

    def _emit(payload: dict) -> None:
        line = json.dumps(payload, ensure_ascii=False) + "\n"
        with out_lock:
            rpc_out.write(line)
            rpc_out.flush()

    def _handle(req_id, argv: list[str], stdin_data: str | None = None) -> None:
        _TLS.capture = []
        _TLS.stdin_data = stdin_data
        try:
            try:
                parsed = parser.parse_args(argv)
            except SystemExit as exc:
                _emit({"id": req_id, "ok": False, "data": {}, "error": f"invalid args (exit {exc.code})"})
                return
            rc = parsed.fn(parsed)
            data = _TLS.capture[-1] if _TLS.capture else {}
            if not isinstance(data, dict):
                data = {}
            err = ""
            if rc != 0:
                err = str(data.get("error") or data.get("message") or "") or "command failed"
            _emit({"id": req_id, "ok": (rc == 0), "data": data, "error": err})
        except Exception as exc:
            _emit({"id": req_id, "ok": False, "data": {}, "error": str(exc)})
        finally:
            _TLS.capture = None
            _TLS.stdin_data = None

    import concurrent.futures
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as local_pool, \
             concurrent.futures.ThreadPoolExecutor(max_workers=3) as net_pool, \
             concurrent.futures.ThreadPoolExecutor(max_workers=2) as icon_pool:
            futures: set[concurrent.futures.Future] = set()
            for raw_line in sys.stdin:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    req = json.loads(line)
                except ValueError:
                    continue
                req_id = req.get("id")
                argv = req.get("args")
                if not isinstance(argv, list):
                    _emit({"id": req_id, "ok": False, "data": {}, "error": "missing args"})
                    continue
                str_argv = [str(a) for a in argv]
                stdin_data = req.get("stdin")
                if stdin_data is not None:
                    stdin_data = str(stdin_data)
                cmd = str_argv[0] if str_argv else ""
                if cmd == "icon":
                    pool = icon_pool
                elif cmd in _NET_SUBCOMMANDS:
                    pool = net_pool
                else:
                    pool = local_pool
                fut = pool.submit(_handle, req_id, str_argv, stdin_data)
                futures.add(fut)
                futures = {f for f in futures if not f.done()}
            concurrent.futures.wait(futures)
    finally:
        sys.stdout = orig_stdout
        try:
            rpc_out.close()
        except OSError:
            pass
    return 0


def _size(value):
    parts = value.lower().split("x")
    if len(parts) != 2 or not all(p.isdigit() and int(p) > 0 for p in parts):
        raise argparse.ArgumentTypeError(f"expected WxH, got {value!r}")
    return value


def build_parser():
    ap = argparse.ArgumentParser(prog="python3 -m core")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("launch")
    p.add_argument("gid")
    p.set_defaults(fn=_launch)

    p = sub.add_parser("command")
    p.add_argument("gid")
    p.add_argument("--mode", choices=("normal", "unfiltered"), default="normal")
    p.add_argument("--sync-plugins", action="store_true")
    p.set_defaults(fn=_command)

    p = sub.add_parser("add")
    p.add_argument("--name", required=True)
    p.add_argument("--runner", required=True)
    p.add_argument("--path", default="")
    p.add_argument("--catalog-only", action="store_true")
    p.add_argument("--variant", default="L")
    p.add_argument("--gpu", default="auto (discrete GPU preferred)")
    p.add_argument("--fps", default="off")
    p.add_argument("--hud", default="0")
    p.add_argument("--prefix-mode", default="shared")
    p.add_argument("--lang", default="")
    p.add_argument("--upscale", choices=("0", "1"), default="0")
    p.add_argument("--shaders", choices=("0", "1"), default="1")
    p.set_defaults(fn=_add)

    p = sub.add_parser("set")
    p.add_argument("gid")
    p.add_argument("field")
    p.add_argument("value")
    p.set_defaults(fn=_set)

    p = sub.add_parser("remove")
    p.add_argument("gid")
    p.set_defaults(fn=_remove)

    p = sub.add_parser("list")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=_list)

    p = sub.add_parser("detect")
    p.add_argument("path")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=_detect)

    p = sub.add_parser("scan-folder")
    p.add_argument("path")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=_scan_folder)

    p = sub.add_parser("match-upgrade")
    p.add_argument("path")
    p.add_argument("--runner", default="")
    p.add_argument("--name", default="")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=_match_upgrade)

    p = sub.add_parser("apply-upgrade")
    p.add_argument("gid")
    p.add_argument("--path", required=True)
    p.add_argument("--runner", default="")
    p.add_argument("--version", default="")
    p.add_argument("--migrate-saves", action=argparse.BooleanOptionalAction, default=True)
    p.add_argument("--remove-old", action=argparse.BooleanOptionalAction, default=False)
    p.add_argument("--merge-remove-gid", default="")
    p.add_argument("--protected-dir", action="append", default=[])
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=_apply_upgrade)

    p = sub.add_parser("trash-folder")
    p.add_argument("old_folder")
    p.add_argument("--new-folder", default="")
    p.add_argument("--migrate-saves-to", default="")
    p.add_argument("--old-runner", default="")
    p.add_argument("--new-runner", default="")
    p.add_argument("--gid", default="game")
    p.add_argument("--skip-gid", action="append", default=[])
    p.add_argument("--protected-dir", action="append", default=[])
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=_trash_folder)

    p = sub.add_parser("reconcile")
    p.add_argument("path")
    p.add_argument("runner")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=_reconcile)

    p = sub.add_parser("variants")
    p.set_defaults(fn=_variants)

    p = sub.add_parser("metadata")
    p.set_defaults(fn=_metadata)

    p = sub.add_parser("gpus")
    p.add_argument("--json", action="store_true")
    p.add_argument("--refresh", action="store_true")
    p.set_defaults(fn=_gpus)

    p = sub.add_parser("protons")
    p.set_defaults(fn=_protons)

    p = sub.add_parser("icon")
    p.add_argument("gid")
    p.set_defaults(fn=_icon)

    p = sub.add_parser("locale-check")
    p.add_argument("locale")
    p.set_defaults(fn=_locale_check)

    p = sub.add_parser("upscale-show")
    p.add_argument("--gid", required=True)
    p.set_defaults(fn=_upscale_show)

    p = sub.add_parser("upscale-render")
    p.add_argument("--gid", required=True)
    p.set_defaults(fn=_upscale_render)

    p = sub.add_parser("upscale-note")
    p.add_argument("--gid", required=True)
    p.add_argument("--input", type=_size)
    p.add_argument("--cnn", type=_size)
    p.add_argument("--out", type=_size)
    p.add_argument("--render", type=_size)
    p.add_argument("--output", type=_size)
    p.set_defaults(fn=_upscale_note)

    p = sub.add_parser("tools-status")
    p.add_argument("--gid", default="")
    p.add_argument("--path", default="")
    p.set_defaults(fn=_tools_status)

    p = sub.add_parser("tools-toggle")
    p.add_argument("--gid", default="")
    p.add_argument("--path", default="")
    p.add_argument("--tool", required=True)
    p.add_argument("--state", choices=("on", "off"), required=True)
    p.set_defaults(fn=_tools_toggle)

    p = sub.add_parser("rpgmaker-fix-pkg")
    p.add_argument("--gid", default="")
    p.add_argument("--path", default="")
    p.set_defaults(fn=_rpgmaker_fix_pkg)

    p = sub.add_parser("rpgmaker-ensure-package")
    p.add_argument("--path", default="")
    p.set_defaults(fn=_rpgmaker_ensure_package)

    p = sub.add_parser("rpgmaker-layout")
    p.add_argument("path")
    p.set_defaults(fn=_rpgmaker_layout)

    p = sub.add_parser("rpgmaker-decrypt")
    p.add_argument("--gid", default="")
    p.add_argument("--path", default="")
    p.add_argument("--folder", action="append", default=[])
    p.add_argument("--images-only", action="store_true")
    p.add_argument("--output-dir", default="migaki_decrypted")
    p.add_argument("--overwrite", action="store_true")
    p.add_argument("--ignore-header", action="store_true")
    p.add_argument("--key", default="")
    p.set_defaults(fn=_rpgmaker_decrypt)

    p = sub.add_parser("unren-action")
    p.add_argument("--gid", default="")
    p.add_argument("--path", default="")
    p.add_argument(
        "--action",
        choices=("extract", "decompile", "extract_decompile", "tweaks_on", "tweaks_off", "full"),
        required=True,
    )
    p.add_argument("--overwrite", action="store_true")
    p.add_argument("--try-harder", action="store_true")
    p.set_defaults(fn=_unren_action)

    p = sub.add_parser("strays")
    p.add_argument("gid")
    p.set_defaults(fn=_strays)

    p = sub.add_parser("kill-strays")
    p.add_argument("gid")
    p.set_defaults(fn=_kill_strays)

    p = sub.add_parser("stop-session")
    p.add_argument("gid")
    p.set_defaults(fn=_stop_session)

    p = sub.add_parser("catalog-set")
    p.add_argument("gid")
    p.add_argument("field")
    p.add_argument("value")
    p.set_defaults(fn=_catalog_set)

    p = sub.add_parser("catalog-archive")
    p.add_argument("gid")
    p.add_argument("state", choices=("on", "off"))
    p.add_argument("--clear-path", action="store_true")
    p.set_defaults(fn=_catalog_archive)

    p = sub.add_parser("catalog-detect-local")
    p.add_argument("--gid", default="")
    p.add_argument("--path", default="")
    p.add_argument("--runner", default="")
    p.add_argument("--name", default="")
    p.set_defaults(fn=_catalog_detect_local)

    p = sub.add_parser("catalog-promote-cover")
    p.add_argument("gid")
    p.add_argument("cover")
    p.set_defaults(fn=_catalog_promote_cover)

    p = sub.add_parser("provider-list")
    p.set_defaults(fn=_provider_list)

    p = sub.add_parser("catalog-search")
    p.add_argument("query")
    p.add_argument("--providers", default="")
    p.add_argument("--limit", type=int, default=8)
    p.set_defaults(fn=_catalog_search)

    p = sub.add_parser("catalog-lookup")
    p.add_argument("ref")
    p.add_argument("--provider", default="")
    p.set_defaults(fn=_catalog_lookup)

    p = sub.add_parser("catalog-fetch-cover")
    p.add_argument("url")
    p.set_defaults(fn=_catalog_fetch_cover)

    p = sub.add_parser("catalog-check-updates")
    p.add_argument("--gid", default="")
    p.set_defaults(fn=_catalog_check_updates)

    p = sub.add_parser("catalog-auto-enrich")
    p.add_argument("--gid", action="append", default=[])
    p.add_argument("--only-missing", action="store_true")
    p.add_argument("--providers", default="")
    p.add_argument("--no-rename", action="store_true")
    p.add_argument("--no-icon", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(fn=_catalog_auto_enrich)

    p = sub.add_parser("catalog-repair-f95")
    p.set_defaults(fn=_catalog_repair_f95)

    p = sub.add_parser("provider-auth-status")
    p.set_defaults(fn=_provider_auth_status)

    p = sub.add_parser("provider-auth-set")
    p.add_argument("provider")
    p.add_argument("--from-stdin", action="store_true")
    p.set_defaults(fn=_provider_auth_set)

    p = sub.add_parser("provider-auth-clear")
    p.add_argument("provider")
    p.set_defaults(fn=_provider_auth_clear)

    p = sub.add_parser("provider-auth-test")
    p.add_argument("provider")
    p.set_defaults(fn=_provider_auth_test)

    p = sub.add_parser("f95-downloads")
    p.add_argument("ref")
    p.add_argument("--force", action="store_true")
    p.set_defaults(fn=_f95_downloads)

    p = sub.add_parser("cascade-downloads")
    p.add_argument("--downloads-dir", default="")
    p.set_defaults(fn=_cascade_downloads)

    p = sub.add_parser("update-preview")
    p.add_argument("--gid", required=True)
    p.set_defaults(fn=_update_preview)

    p = sub.add_parser("update-install")
    p.add_argument("--gid", required=True)
    p.add_argument("--url", default="")
    p.add_argument("--archive", default="")
    p.add_argument("--install-dir", default="")
    p.add_argument("--version", default="")
    p.add_argument("--password", default="")
    p.add_argument("--no-migrate-saves", action="store_true")
    p.add_argument("--keep-old", action="store_true")
    p.add_argument("--delete-archive", action="store_true")
    p.add_argument("--backend", choices=("auto", "builtin", "cascade"), default="auto")
    p.add_argument("--stream", action="store_true")
    p.set_defaults(fn=_update_install)

    p = sub.add_parser("prefix-info")
    p.add_argument("--gid", required=True)
    p.set_defaults(fn=_prefix_info)

    p = sub.add_parser("prefix-cmd")
    p.add_argument("--gid", required=True)
    p.add_argument("--tool", choices=("winecfg", "winetricks"), required=True)
    p.add_argument("--verb", action="append", default=[])
    p.set_defaults(fn=_prefix_cmd)

    p = sub.add_parser("prefix-reset")
    p.add_argument("--gid", required=True)
    p.set_defaults(fn=_prefix_reset)

    p = sub.add_parser("saves-inspect")
    p.add_argument("--gid", required=True)
    p.set_defaults(fn=_saves_inspect)

    p = sub.add_parser("saves-snapshot")
    p.add_argument("--gid", required=True)
    p.add_argument("--label", default="")
    p.set_defaults(fn=_saves_snapshot)

    p = sub.add_parser("saves-list")
    p.add_argument("--gid", required=True)
    p.set_defaults(fn=_saves_list)

    p = sub.add_parser("saves-restore")
    p.add_argument("--gid", required=True)
    p.add_argument("--id", required=True)
    p.set_defaults(fn=_saves_restore)

    p = sub.add_parser("saves-delete")
    p.add_argument("--gid", required=True)
    p.add_argument("--id", required=True)
    p.set_defaults(fn=_saves_delete)

    p = sub.add_parser("library-export")
    p.add_argument("--output", required=True)
    p.add_argument("--format", choices=("zip", "csv", "auto"), default="zip")
    p.add_argument("--include-covers", action="store_true")
    p.set_defaults(fn=_library_export)

    p = sub.add_parser("library-import")
    p.add_argument("--input", required=True)
    p.add_argument("--mode", choices=("merge", "replace"), default="merge")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(fn=_library_import)

    p = sub.add_parser("desktop-entry-create")
    p.add_argument("--gid", required=True)
    p.set_defaults(fn=_desktop_entry_create)

    p = sub.add_parser("desktop-entry-remove")
    p.add_argument("--gid", required=True)
    p.set_defaults(fn=_desktop_entry_remove)

    p = sub.add_parser("desktop-entry-status")
    p.add_argument("--gid", required=True)
    p.set_defaults(fn=_desktop_entry_status)

    p = sub.add_parser("worker")
    p.set_defaults(fn=_worker)

    return ap


def main():
    args = build_parser().parse_args()
    try:
        return args.fn(args)
    except Exception as exc:
        _store = sys.modules.get("core.store")
        if isinstance(exc, ValueError) or (_store is not None and isinstance(exc, _store.StoreError)):
            print(f"error: {exc}", file=sys.stderr)
            return 1
        raise


if __name__ == "__main__":
    sys.exit(main())

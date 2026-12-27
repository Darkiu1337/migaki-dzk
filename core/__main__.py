"""core CLI — unified JSON & shell interface shared by the Qt GUI, bash TUI, and runners.

Subcommands:
  launch, command, add, set, tset, remove,
  detect, reconcile, variants, gpus, protons, icon, locale-check,
  upscale-show, upscale-render, upscale-note,
  tools-status, tools-toggle, rpgmaker-fix-pkg,
  bridge-check, strays, kill-strays, stop-session, spawn-textbox, threads-watch
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import sys
import threading
import time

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
    from . import commands, store, system
    game = store.load_games().get(args.gid)
    if not game:
        print(f"error: unknown game id '{args.gid}'", file=sys.stderr)
        return 1
    path = game.get("path", "")
    if not os.path.exists(path):
        print(f"error: path no longer exists: {path}", file=sys.stderr)
        return 1
    _sync_rpgmaker_plugins(path, args.gid)
    if commands.filter_disabled(game):
        commands.disable_filter_env(os.environ)
    tr = game.get("translate") or {}
    runner = game.get("runner", "proton")
    if runner in ("proton", "rpgmaker") and tr.get("enabled") == "1":
        auto_hook = system.translate_engine(path) in ("tyrano", "rpgmaker")
        hook_saved = auto_hook or bool(
            (tr.get("hook_code") or "").strip() or (tr.get("thread") or "").strip()
        )
        setup = not hook_saved
        if setup:
            print(
                f"no hook recorded for '{args.gid}': launching SETUP "
                "(pick the story thread in the in-app picker)"
            )
        argv = commands.build_translate_command(game, args.gid, setup=setup)
    else:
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
    if args.mode == "unfiltered":
        argv = commands.build_unfiltered_command(game, args.gid)
        disable_vk = True
    elif args.mode in ("translate", "translate-setup"):
        argv = commands.build_translate_command(game, args.gid, setup=(args.mode == "translate-setup"))
        disable_vk = commands.filter_disabled(game)
    else:
        argv = commands.build_command(game, args.gid)
        disable_vk = commands.filter_disabled(game)
    mode_label = commands.run_mode(game, args.gid, unfiltered=(args.mode == "unfiltered"))
    if args.mode == "translate":
        mode_label = "translation (shaders off)" if disable_vk else "filtered + translation"
    elif args.mode == "translate-setup":
        mode_label = "setup (pick the text hook)"
    _jprint({
        "argv": argv,
        "disable_vkbasalt": disable_vk,
        "mode": mode_label,
        "command": ("DISABLE_VKBASALT=1 " if disable_vk else "") + " ".join(argv),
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
        "translate": {
            "enabled": args.tr_enabled,
            "hook_code": args.tr_hook,
            "hook_mode": "unknown",
        },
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
        reason = library.validate_entry(candidate, games=games, gid=args.gid)
        if reason:
            result["error"] = reason
            return
        games[args.gid] = candidate

    store.mutate_games(_apply)
    if result.get("error"):
        return _fail(result["error"])
    return 0


def _tset(args):
    from . import library, store
    reason = library.validate_translate_field(args.field, args.value)
    if reason:
        return _fail(reason)
    value = library.normalize_field(args.field, args.value)
    result = {}

    def _apply(games):
        if args.gid not in games:
            result["error"] = f"unknown game id '{args.gid}'"
            return
        tr = games[args.gid].setdefault("translate", {})
        if not isinstance(tr, dict):
            result["error"] = "translate field is not an object."
            return
        tr[args.field] = value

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


def _reconcile(args):
    from . import detect
    res = detect.reconcile(args.path, args.runner)
    if args.json:
        _jprint(res)
    else:
        print(f"{res['runner']}|{res['target']}|{res['severity']}|{res['message']}")
    return 0


def _variants(args):
    from . import system, upscale
    _jprint({
        "variants": system.variant_catalog(),
        "upscale_filters": [
            {"value": v, "label": lbl, "family": upscale.FILTER_FAMILIES.get(v, "other")}
            for v, lbl in upscale.FILTERS
        ],
    })
    return 0


def _gpus(args):
    from . import system
    fp = system.gpu_fingerprint()
    if not args.refresh:
        cached, stale = system.gpu_cache(fingerprint=fp)
        if cached and not stale:
            gpus = cached
        else:
            details = system.list_gpu_details()
            gpus = ["auto (discrete GPU preferred)"] + [g["name"] for g in details]
            if len(gpus) > 1:
                system.save_gpu_cache(gpus, fp, details=details)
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
        updated_plugins = tools_rpgmaker.sync_installed_plugins(root, game_id=gid)
        rpg = tools_rpgmaker.status(root, game_id=gid)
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


def _bridge_check(args):
    from . import process
    _jprint({"up": process.translate_bridge_ok()})
    return 0


def _strays(args):
    from . import process, store
    game = store.load_games().get(args.gid)
    if not game:
        _jprint({"pids": [], "bridge_up": False, "wedged": []})
        return 0
    pids = process.find_strays(process.stray_token(game))
    wedged = process.translate_wedge_pids(game.get("path", "")) if args.translate else []
    bridge_up = process.translate_bridge_ok() if args.translate else False
    _jprint({"pids": pids, "bridge_up": bridge_up, "wedged": wedged})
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
    process.close_translator_browser()
    process.kill_orphan_browsers()
    _jprint({"stopped": bool(res.get("ok")), "ok": bool(res.get("ok")),
             "error": res.get("error", "")})
    return 0 if res.get("ok") else 1


def _spawn_textbox(args):
    from . import process
    proc, msg = process.spawn_textbox(args.gid or None)
    _jprint({"started": proc is not None, "pid": proc.pid if proc else 0, "message": msg})
    return 0


def _threads_watch(args):
    """Stream NDJSON snapshots of live Textractor/hook threads from ws://127.0.0.1:6677."""
    from . import paths, store
    game = store.load_games().get(args.gid, {})
    cur = ((game.get("translate") or {}).get("thread") or "").strip()
    sys.path.insert(0, paths.TRANSLATE_DIR)
    try:
        sys.path.insert(0, paths.TRANSLATE_DIR)
        from hook_client import clean_ja, parse_thread
        from ws_bridge import authenticated_ws_url
        import websocket
    except Exception as exc:
        _jprint({"error": f"Translation dependencies missing: {exc}"})
        return 1

    buckets: dict[tuple, dict] = {}
    last_emit = 0.0
    last_sig = None

    def emit(force=False):
        nonlocal last_emit, last_sig
        if not buckets:
            return
        sig = tuple(sorted((k, v["n"], v["last"]) for k, v in buckets.items()))
        now = time.time()
        if sig == last_sig or (not force and now - last_emit < 0.6):
            return
        last_sig, last_emit = sig, now
        out = [
            {
                "num": num,
                "name": name,
                "addr": addr,
                "n": b["n"],
                "last": b["last"],
                "current": cur in (name, str(num)),
            }
            for (num, name, addr), b in sorted(buckets.items())
        ]
        print(json.dumps({"threads": out}, ensure_ascii=False), flush=True)

    try:
        while True:
            try:
                ws = websocket.create_connection(
                    authenticated_ws_url("ws://127.0.0.1:6677"), timeout=10,
                    suppress_origin=True)
            except Exception as exc:
                print(json.dumps({"error": str(exc)}), flush=True)
                time.sleep(2.0)
                continue
            ws.settimeout(1.0)
            try:
                while True:
                    try:
                        msg = ws.recv()
                    except websocket.WebSocketTimeoutException:
                        emit()
                        continue
                    except Exception:
                        break
                    meta, text = parse_thread(msg)
                    if meta is None:
                        continue
                    ja = clean_ja(text)
                    if not ja:
                        continue
                    key = (meta["number"], meta["name"], meta["addr"])
                    b = buckets.setdefault(key, {"n": 0, "last": ""})
                    b["n"] += 1
                    b["last"] = ja[-120:]
                    emit(force=(last_sig is None))
            finally:
                try:
                    ws.close()
                except Exception:
                    pass
    except KeyboardInterrupt:
        return 0
    return 0


_NET_SUBCOMMANDS = frozenset({
    "catalog-search",
    "catalog-lookup",
    "catalog-fetch-cover",
    "catalog-check-updates",
    "catalog-auto-enrich",
    "provider-auth-test",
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
        err = library.validate_entry(cand, games=games, gid=args.gid)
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
    from .providers import base, f95zone
    from datetime import datetime, timezone
    games = store.load_games()
    target_gids = [args.gid] if args.gid else list(games.keys())
    gid_to_tid: dict[str, str] = {}
    for gid in target_gids:
        game = games.get(gid)
        if not isinstance(game, dict):
            continue
        cat = game.get("catalog") if isinstance(game.get("catalog"), dict) else {}
        for src in (cat.get("sources") or []):
            if isinstance(src, dict) and src.get("provider") == "f95zone":
                tid = f95zone.parse_thread_id(src.get("id") or src.get("url") or "")
                if tid:
                    gid_to_tid[gid] = tid
                    break
    if not gid_to_tid:
        _jprint({"ok": True, "checked": 0, "updated": [], "versions": {}})
        return 0
    prov = f95zone.F95zoneProvider()
    try:
        versions = prov.check_updates(list(gid_to_tid.values()))
    except base.ProviderError as exc:
        return _fail(str(exc))

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    updated = []

    def _apply(items):
        for gid, tid in gid_to_tid.items():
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
            ver = versions.get(tid, "")
            if ver:
                prev_lat = str(cat.get("latest_version") or "")
                cat["latest_version"] = ver
                for idx in matched_indices:
                    srcs[idx]["version"] = ver
                    srcs[idx]["synced_at"] = now_iso
                cat["sources"] = srcs
                if library.versions_differ(cat.get("installed_version", ""), ver, cat.get("ignored_version", "")) or (ver != prev_lat and not cat.get("installed_version")):
                    updated.append({"gid": gid, "thread_id": tid, "latest_version": ver})
            cand["catalog"] = library.normalize_catalog(cat)
            items[gid] = cand

    store.mutate_games(_apply)
    _jprint({
        "ok": True,
        "checked": len(gid_to_tid),
        "updated": updated,
        "versions": {gid: versions.get(tid, "") for gid, tid in gid_to_tid.items()},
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


def _worker(_args):
    """Persistent NDJSON RPC worker for the Qt GUI (eliminates per-call Python startup).

    Local RPCs and external network provider calls use separate thread pools so
    slow HTTP requests never stall local game detection, previews, or tools.
    """
    parser = build_parser()
    out_lock = threading.Lock()

    def _emit(payload: dict) -> None:
        line = json.dumps(payload, ensure_ascii=False) + "\n"
        with out_lock:
            sys.stdout.write(line)
            sys.stdout.flush()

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

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as local_pool, \
         concurrent.futures.ThreadPoolExecutor(max_workers=3) as net_pool:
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
            pool = net_pool if (str_argv and str_argv[0] in _NET_SUBCOMMANDS) else local_pool
            fut = pool.submit(_handle, req_id, str_argv, stdin_data)
            futures.add(fut)
            futures = {f for f in futures if not f.done()}
        concurrent.futures.wait(futures)
    return 0


def _translate_status(args):
    from . import translate_settings
    data = translate_settings.status(args.gid)
    _jprint(data)
    return 0


def _translate_config_get(args):
    from . import translate_settings
    _jprint({"config": translate_settings.get_config()})
    return 0


def _translate_config_set(args):
    from . import store, translate_settings
    try:
        cfg = translate_settings.set_config(args.key, args.value)
    except (ValueError, store.StoreError) as exc:
        return _fail(str(exc))
    _jprint({"ok": True, "config": cfg})
    return 0


def _glossary_get(args):
    from . import translate_settings
    _jprint(translate_settings.get_glossary(args.gid))
    return 0


def _glossary_set(args):
    from . import translate_settings
    try:
        raw = json.loads(args.json)
    except ValueError as exc:
        return _fail(f"invalid entries JSON: {exc}")
    try:
        res = translate_settings.save_glossary(
            args.gid, raw,
            expected_revision=getattr(args, "expected", None),
            check_session=True)
    except ValueError as exc:
        return _fail(str(exc))
    _jprint(res)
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
    p.add_argument("--mode", choices=("normal", "unfiltered", "translate", "translate-setup"), default="normal")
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
    p.add_argument("--tr-enabled", default="0")
    p.add_argument("--tr-hook", default="")
    p.add_argument("--upscale", choices=("0", "1"), default="0")
    p.add_argument("--shaders", choices=("0", "1"), default="1")
    p.set_defaults(fn=_add)

    for name, fn in (("set", _set), ("tset", _tset)):
        p = sub.add_parser(name)
        p.add_argument("gid")
        p.add_argument("field")
        p.add_argument("value")
        p.set_defaults(fn=fn)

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

    p = sub.add_parser("reconcile")
    p.add_argument("path")
    p.add_argument("runner")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=_reconcile)

    p = sub.add_parser("variants")
    p.set_defaults(fn=_variants)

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

    p = sub.add_parser("bridge-check")
    p.set_defaults(fn=_bridge_check)

    p = sub.add_parser("strays")
    p.add_argument("gid")
    p.add_argument("--translate", action="store_true")
    p.set_defaults(fn=_strays)

    p = sub.add_parser("kill-strays")
    p.add_argument("gid")
    p.set_defaults(fn=_kill_strays)

    p = sub.add_parser("stop-session")
    p.add_argument("gid")
    p.set_defaults(fn=_stop_session)

    p = sub.add_parser("spawn-textbox")
    p.add_argument("--gid", default="")
    p.set_defaults(fn=_spawn_textbox)

    p = sub.add_parser("threads-watch")
    p.add_argument("gid")
    p.set_defaults(fn=_threads_watch)

    p = sub.add_parser("translate-status")
    p.add_argument("gid")
    p.set_defaults(fn=_translate_status)

    p = sub.add_parser("translate-config-get")
    p.set_defaults(fn=_translate_config_get)

    p = sub.add_parser("translate-config-set")
    p.add_argument("--key", required=True)
    p.add_argument("--value", required=True)
    p.set_defaults(fn=_translate_config_set)

    p = sub.add_parser("glossary-get")
    p.add_argument("--gid", required=True)
    p.set_defaults(fn=_glossary_get)

    p = sub.add_parser("glossary-set")
    p.add_argument("--gid", required=True)
    p.add_argument("--json", required=True)
    p.set_defaults(fn=_glossary_set)
    p.add_argument("--expected", default=None)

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

    p = sub.add_parser("worker")
    p.set_defaults(fn=_worker)

    return ap


def main():
    from . import store
    args = build_parser().parse_args()
    try:
        return args.fn(args)
    except (store.StoreError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

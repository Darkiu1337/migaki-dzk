# Migaki — Ren'Py Live Textbox Editor
# Drop-in, non-intrusive textbox & typography customizer with live in-game preview.
# Press Shift+T or F8 anytime in-game to open or close the editor over the active scene.
# Installed and managed automatically by Migaki.

init 1100 python in anishade_tb:
    import os
    import sys
    import store

    try:
        import builtins as _bi
    except ImportError:
        import __builtin__ as _bi
    _RAW_LIST = _bi.list
    _RAW_DICT = _bi.dict

    def _rp_mod(name):
        return sys.modules.get(name)

    try:
        _STR_TYPES = (basestring,)
    except NameError:
        _STR_TYPES = (str,)

    SCREEN_NAME = "anishade_textbox_editor"
    LAUNCHER_SCREEN_NAME = "anishade_tb_launcher"

    DEFAULTS = {
        "enabled": True,
        "font": "",
        "size_offset": 0,
        "text_color": "",
        "text_alpha": 100,
        "bold": "default",
        "italic": "default",
        "line_spacing": -999,
        "kerning": -999.0,
        "text_align": "default",
        "outline_size": -1,
        "outline_color": "#000000",
        "outline_alpha": 95,
        "shadow_mode": "default",
        "shadow_x": 2,
        "shadow_y": 2,
        "shadow_color": "#000000",
        "shadow_alpha": 75,
        "shadow_soft": True,
        "box_mode": "default",
        "box_alpha": 100,
        "box_color": "#0d1018",
        "box_tint": False,
        "box_yoffset": 0,
        "text_xoffset": 0,
        "text_yoffset": 0,
        "namebox_mode": "follow",
        "namebox_alpha": 100,
        "name_follow_font": True,
        "name_follow_outline": True,
        "name_size_offset": 0,
        "hotkey": "shift_t_f8",
        "dock": "right",
        "show_corner_btn": False,
    }

    HOTKEY_CHOICES = [
        ("shift_t_f8", "Shift+T / F8", ["shift_K_t", "K_F8"]),
        ("f8", "F8", ["K_F8"]),
        ("f9", "F9", ["K_F9"]),
        ("alt_t", "Alt+T", ["alt_K_t"]),
        ("ctrl_t", "Ctrl+T", ["ctrl_K_t"]),
    ]

    TEXT_COLOR_PRESETS = [
        ("", "Default"),
        ("#ffffff", "White"),
        ("#fff6e5", "Cream"),
        ("#f2efe9", "Ivory"),
        ("#dce6f5", "Cool"),
        ("#ffe8b0", "Warm"),
        ("#e0f7ea", "Mint"),
        ("#ffdce8", "Rose"),
        ("#1c1f26", "Dark"),
    ]

    OUTLINE_COLOR_PRESETS = [
        ("#000000", "Black"),
        ("#141720", "Charcoal"),
        ("#0b1830", "Navy"),
        ("#29170d", "Sepia"),
        ("#2a0e24", "Plum"),
        ("#ffffff", "White"),
    ]

    BOX_COLOR_PRESETS = [
        ("#0d1018", "Obsidian"),
        ("#000000", "Black"),
        ("#131a2b", "Navy"),
        ("#1d1613", "Espresso"),
        ("#1b1224", "Plum"),
        ("#111f1b", "Pine"),
        ("#f2f4f8", "Light"),
    ]

    PRESETS = [
        (
            "default",
            "Game Default",
            "Restore every textbox and text property to the game's original look.",
            {},
        ),
        (
            "readable",
            "High Readability",
            "Crisp white text, 2px dark outline + soft shadow, 78% clean dark box.",
            {
                "text_color": "#ffffff",
                "text_alpha": 100,
                "outline_size": 2,
                "outline_color": "#000000",
                "outline_alpha": 95,
                "shadow_mode": "on",
                "shadow_x": 2,
                "shadow_y": 2,
                "shadow_color": "#000000",
                "shadow_alpha": 70,
                "shadow_soft": True,
                "box_mode": "solid",
                "box_color": "#0d1018",
                "box_alpha": 78,
                "namebox_mode": "follow",
            },
        ),
        (
            "floating",
            "Minimal / No Box",
            "0% box background with strong 3px outline + drop shadow to admire full CGs.",
            {
                "text_color": "#ffffff",
                "text_alpha": 100,
                "outline_size": 3,
                "outline_color": "#000000",
                "outline_alpha": 100,
                "shadow_mode": "on",
                "shadow_x": 2,
                "shadow_y": 3,
                "shadow_color": "#000000",
                "shadow_alpha": 85,
                "shadow_soft": True,
                "box_mode": "hidden",
                "box_alpha": 0,
                "namebox_mode": "hidden",
            },
        ),
        (
            "cinema",
            "Warm Cinema",
            "Soft cream text, subtle drop shadow, translucent 60% original box.",
            {
                "text_color": "#fff6e5",
                "text_alpha": 100,
                "outline_size": 1,
                "outline_color": "#141720",
                "outline_alpha": 85,
                "shadow_mode": "on",
                "shadow_x": 2,
                "shadow_y": 2,
                "shadow_color": "#000000",
                "shadow_alpha": 75,
                "shadow_soft": True,
                "box_mode": "default",
                "box_alpha": 60,
                "line_spacing": 4,
            },
        ),
        (
            "accessible",
            "Large & Clear",
            "+6px text size, bold, 2px outline, generous spacing, 88% dark box.",
            {
                "size_offset": 6,
                "bold": "on",
                "text_color": "#ffffff",
                "text_alpha": 100,
                "line_spacing": 6,
                "outline_size": 2,
                "outline_color": "#000000",
                "outline_alpha": 100,
                "shadow_mode": "on",
                "shadow_x": 2,
                "shadow_y": 2,
                "shadow_color": "#000000",
                "shadow_alpha": 75,
                "shadow_soft": False,
                "box_mode": "solid",
                "box_color": "#0d1018",
                "box_alpha": 88,
            },
        ),
    ]

    _SYSTEM_FONT_CANDIDATES = [
        ("segoeui.ttf", "Segoe UI"),
        ("segoeuib.ttf", "Segoe UI Bold"),
        ("arial.ttf", "Arial"),
        ("verdana.ttf", "Verdana"),
        ("tahoma.ttf", "Tahoma"),
        ("calibri.ttf", "Calibri"),
        ("trebuc.ttf", "Trebuchet MS"),
        ("georgia.ttf", "Georgia"),
        ("times.ttf", "Times New Roman"),
        ("consola.ttf", "Consolas"),
        ("cambria.ttc", "Cambria"),
        ("meiryo.ttc", "Meiryo"),
        ("YuGothM.ttc", "Yu Gothic Medium"),
        ("yugothm.ttc", "Yu Gothic Medium"),
        ("msgothic.ttc", "MS Gothic"),
        ("comic.ttf", "Comic Sans MS"),
    ]

    _EXISTING_PERSISTENT_HINTS = (
        "textbox_opacity",
        "textbox_alpha",
        "text_box_opacity",
        "dialogue_opacity",
        "dialog_opacity",
        "window_opacity",
        "window_alpha",
        "box_opacity",
        "box_alpha",
        "textbox_transparency",
        "font_size",
        "text_size",
        "dialogue_font",
        "custom_font",
        "text_outline",
        "font_outline",
        "text_shadow",
        "textbox_color",
    )

    _snapshots = {}
    _snapshots_ready = False
    _settings_rev = 0
    _available_fonts = [("", "Game Default", "default")]
    _ui_font = "DejaVuSans.ttf"
    _initialized = False
    _existing_game_keys = []
    _keymap_obj = None

    # Transient editor UI state (never serialized into save games)
    active_tab = "text"
    comparing_original = False
    minimized = False
    show_sample = False
    pending_open = False
    status_note = ""

    def _pkey(name):
        return "_anishade_tb_" + name

    def get_opt(name):
        val = getattr(store.persistent, _pkey(name), None)
        if val is None:
            return DEFAULTS[name]
        return val

    def set_opt(name, value, apply_now=True):
        setattr(store.persistent, _pkey(name), value)
        if name == "hotkey":
            _install_hotkey()
        if apply_now:
            apply_styles()
        renpy.restart_interaction()

    def _style_exists(name):
        try:
            if hasattr(store.style, "exists"):
                return bool(store.style.exists(name))
            rs = _rp_mod("renpy.style")
            if rs is not None and hasattr(rs, "styles"):
                return name in rs.styles
            return False
        except Exception:
            return False

    def has_style(name):
        return _style_exists(name)

    def _clamp(val, lo, hi):
        if val < lo:
            return lo
        if val > hi:
            return hi
        return val

    def _hex_rgb(col):
        if not col or not isinstance(col, _STR_TYPES):
            return "#ffffff"
        s = col.strip()
        if s.startswith("#"):
            s = s[1:]
        if len(s) == 3:
            s = s[0] * 2 + s[1] * 2 + s[2] * 2
        elif len(s) == 4:
            s = s[0] * 2 + s[1] * 2 + s[2] * 2
        elif len(s) >= 6:
            s = s[:6]
        else:
            return "#ffffff"
        return "#" + s.lower()

    def _rgba_hex(rgb_hex, alpha_pct):
        base = _hex_rgb(rgb_hex)
        a = int(round(_clamp(float(alpha_pct), 0.0, 100.0) * 255.0 / 100.0))
        return "%s%02x" % (base, a)

    def _color_to_rgb_hex(col):
        if col is None:
            return "#ffffff"
        try:
            color_cls = getattr(store, "Color", None)
            if color_cls is not None:
                c = color_cls(col)
                return _hex_rgb(c.hexcode)
        except Exception:
            pass
        if isinstance(col, _STR_TYPES):
            return _hex_rgb(col)
        if isinstance(col, (tuple, _RAW_LIST)) and len(col) >= 3:
            try:
                return "#%02x%02x%02x" % (int(col[0]), int(col[1]), int(col[2]))
            except Exception:
                return "#ffffff"
        return "#ffffff"

    def _snapshot_style(name):
        if not _style_exists(name):
            return None
        try:
            st = getattr(store.style, name)
        except Exception:
            return None
        props_copy = None
        try:
            raw_props = getattr(st, "properties", None)
            if isinstance(raw_props, (_RAW_LIST, tuple)):
                props_copy = [_RAW_DICT(d) for d in raw_props]
        except Exception:
            props_copy = None

        resolved = {}
        for attr in (
            "font",
            "size",
            "color",
            "bold",
            "italic",
            "line_spacing",
            "kerning",
            "text_align",
            "outlines",
            "drop_shadow",
            "drop_shadow_color",
            "background",
            "xoffset",
            "yoffset",
        ):
            try:
                resolved[attr] = getattr(st, attr)
            except Exception:
                resolved[attr] = None

        return {
            "name": name,
            "properties": props_copy,
            "resolved": resolved,
        }

    def _unbuild_style_safe(st):
        try:
            rs = _rp_mod("renpy.style")
            unbuild = getattr(rs, "unbuild_style", None)
            if callable(unbuild):
                unbuild(st)
        except Exception:
            pass

    def _restore_style_props(st, props_copy, resolved=None):
        restored = False
        if props_copy is not None:
            try:
                if hasattr(st, "clear") and hasattr(st, "add_properties"):
                    st.clear()
                    for d in props_copy:
                        st.add_properties(dict(d))
                    restored = True
                else:
                    st.properties[:] = [dict(d) for d in props_copy]
                    restored = True
            except Exception:
                restored = False
        if (not restored) and resolved:
            for attr, val in resolved.items():
                try:
                    setattr(st, attr, val)
                except Exception:
                    pass
        _unbuild_style_safe(st)
        return st

    def _restore_style(snap):
        if not snap:
            return None
        name = snap["name"]
        if not _style_exists(name):
            return None
        st = getattr(store.style, name)
        return _restore_style_props(st, snap["properties"], snap["resolved"])

    def _discover_fonts():
        fonts = [("", "Game Default", "default")]
        seen = set()

        def _add(path, label, group):
            low = path.lower()
            if low in seen:
                return
            seen.add(low)
            fonts.append((path, label, group))

        # 1. Fonts bundled inside the game (game/ and .rpa archives)
        try:
            all_files = sorted(renpy.list_files())
        except Exception:
            all_files = []
        for fn in all_files:
            low = fn.lower()
            if not (low.endswith(".ttf") or low.endswith(".otf") or low.endswith(".ttc")):
                continue
            if low.startswith("renpy/"):
                continue
            base = os.path.basename(fn)
            label = os.path.splitext(base)[0].replace("_", " ").replace("-", " ")
            _add(fn, label, "game")

        # 2. Ren'Py built-in fonts
        for builtin_fn, builtin_label in (
            ("DejaVuSans.ttf", "DejaVu Sans (Built-in)"),
            ("DejaVuSerif.ttf", "DejaVu Serif (Built-in)"),
            ("DejaVuSans-Bold.ttf", "DejaVu Sans Bold (Built-in)"),
            ("DejaVuSansMono.ttf", "DejaVu Sans Mono (Built-in)"),
            ("OpenDyslexic-Regular.otf", "OpenDyslexic (Built-in)"),
            ("OpenDyslexic3-Regular.ttf", "OpenDyslexic 3 (Built-in)"),
        ):
            try:
                if renpy.loadable(builtin_fn):
                    _add(builtin_fn, builtin_label, "builtin")
            except Exception:
                pass

        # 3. Verified OS system fonts (appended to the END of config.searchpath so
        #    game files are never shadowed).
        sys_dirs = []
        windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot")
        if windir:
            sys_dirs.append(os.path.join(windir, "Fonts"))
        sys_dirs.extend([
            "C:\\Windows\\Fonts",
            "/usr/share/fonts/truetype/dejavu",
            "/usr/share/fonts/truetype/liberation",
            "/System/Library/Fonts",
            "/Library/Fonts",
        ])
        valid_dir = None
        for d in sys_dirs:
            try:
                if d and os.path.isdir(d):
                    valid_dir = d
                    break
            except Exception:
                pass

        if valid_dir:
            try:
                if valid_dir not in store.config.searchpath:
                    store.config.searchpath.append(valid_dir)
                added_labels = set()
                for fname, label in _SYSTEM_FONT_CANDIDATES:
                    if label in added_labels:
                        continue
                    full = os.path.join(valid_dir, fname)
                    if not os.path.isfile(full):
                        continue
                    try:
                        loader = _rp_mod("renpy.loader")
                        fh = loader.load(fname) if loader is not None else renpy.file(fname)
                        fh.close()
                        _add(fname, label + " (System)", "system")
                        added_labels.add(label)
                    except Exception:
                        pass
            except Exception:
                pass

        return fonts

    def _detect_ui_font():
        for candidate in ("DejaVuSans.ttf", "DejaVuSerif.ttf"):
            try:
                if renpy.loadable(candidate):
                    return candidate
            except Exception:
                pass
        try:
            fallback = getattr(store.style.default, "font", None)
            if fallback:
                return fallback
        except Exception:
            pass
        return "DejaVuSans.ttf"

    def _detect_runtime_existing_settings():
        found = []
        try:
            for key in sorted(dir(store.persistent)):
                if key.startswith("_"):
                    continue
                low = key.lower()
                for hint in _EXISTING_PERSISTENT_HINTS:
                    if hint in low:
                        found.append(key)
                        break
        except Exception:
            pass
        return found[:5]

    def _build_outlines():
        outline_size = int(get_opt("outline_size"))
        shadow_mode = str(get_opt("shadow_mode"))
        if outline_size < 0 and shadow_mode == "default":
            return None

        out = []
        eff_outline = outline_size if outline_size >= 0 else 0

        if shadow_mode == "on":
            sx = int(get_opt("shadow_x"))
            sy = int(get_opt("shadow_y"))
            s_col = str(get_opt("shadow_color"))
            s_alpha = int(get_opt("shadow_alpha"))
            soft = bool(get_opt("shadow_soft"))
            if soft:
                soft_alpha = max(10, int(round(s_alpha * 0.45)))
                dx = sx + (1 if sx >= 0 else -1)
                dy = sy + (1 if sy >= 0 else -1)
                out.append((max(1, eff_outline + 1), _rgba_hex(s_col, soft_alpha), dx, dy))
            out.append((eff_outline, _rgba_hex(s_col, s_alpha), sx, sy))

        if eff_outline > 0:
            o_col = str(get_opt("outline_color"))
            o_alpha = int(get_opt("outline_alpha"))
            out.append((eff_outline, _rgba_hex(o_col, o_alpha), 0, 0))

        return out

    def _make_background(orig_bg, mode, alpha_pct, color_hex, use_tint):
        alpha_f = _clamp(float(alpha_pct), 0.0, 100.0) / 100.0

        if mode == "hidden":
            return None

        if mode == "solid":
            if alpha_pct <= 0:
                return None
            return store.Solid(_rgba_hex(color_hex, alpha_pct))

        # mode == "default": preserve the game's original textbox displayable
        if orig_bg is None:
            return None
        if alpha_pct >= 100 and not use_tint:
            return orig_bg
        if alpha_pct <= 0:
            return None

        try:
            easy = _rp_mod("renpy.easy")
            disp = easy.displayable(orig_bg) if easy is not None else renpy.displayable(orig_bg)
            kwargs = {"alpha": alpha_f}
            if use_tint:
                tint_cls = getattr(store, "TintMatrix", None)
                if tint_cls is not None:
                    kwargs["matrixcolor"] = tint_cls(_hex_rgb(color_hex))
            return store.Transform(disp, **kwargs)
        except Exception:
            return orig_bg

    def _apply_text_style(st, snap, is_speaker=False):
        if st is None or snap is None:
            return

        orig = snap["resolved"]

        # Font
        font_val = str(get_opt("font") or "")
        if font_val and ((not is_speaker) or bool(get_opt("name_follow_font"))):
            try:
                st.font = font_val
            except Exception:
                pass

        # Size offset
        delta = int(get_opt("name_size_offset")) if is_speaker else int(get_opt("size_offset"))
        if delta != 0:
            base_size = orig.get("size")
            if isinstance(base_size, (int, float)) and base_size > 0:
                new_size = int(_clamp(base_size + delta, 10, 96))
                try:
                    st.size = new_size
                except Exception:
                    pass

        # Dialogue-only typography properties
        if not is_speaker:
            text_color = str(get_opt("text_color") or "")
            text_alpha = int(get_opt("text_alpha"))
            if text_color:
                try:
                    st.color = _rgba_hex(text_color, text_alpha)
                except Exception:
                    pass
            elif text_alpha < 100:
                try:
                    base_rgb = _color_to_rgb_hex(orig.get("color"))
                    st.color = _rgba_hex(base_rgb, text_alpha)
                except Exception:
                    pass

            bold_mode = str(get_opt("bold"))
            if bold_mode == "on":
                st.bold = True
            elif bold_mode == "off":
                st.bold = False

            italic_mode = str(get_opt("italic"))
            if italic_mode == "on":
                st.italic = True
            elif italic_mode == "off":
                st.italic = False

            ls = int(get_opt("line_spacing"))
            if ls != -999:
                st.line_spacing = ls

            kern = float(get_opt("kerning"))
            if kern > -900.0:
                st.kerning = round(kern, 2)

            align = str(get_opt("text_align"))
            if align == "left":
                st.text_align = 0.0
            elif align == "center":
                st.text_align = 0.5
            elif align == "right":
                st.text_align = 1.0

            tx = int(get_opt("text_xoffset"))
            ty = int(get_opt("text_yoffset"))
            if tx != 0:
                base_x = orig.get("xoffset") or 0
                st.xoffset = int(base_x) + tx
            if ty != 0:
                base_y = orig.get("yoffset") or 0
                st.yoffset = int(base_y) + ty

        # Outlines & Drop Shadow
        if (not is_speaker) or bool(get_opt("name_follow_outline")):
            outlines = _build_outlines()
            if outlines is not None:
                try:
                    st.drop_shadow = None
                except Exception:
                    pass
                try:
                    st.outlines = outlines
                except Exception:
                    pass

    def _apply_window_style(st, snap, is_namebox=False):
        if st is None or snap is None:
            return
        orig = snap["resolved"]
        orig_bg = orig.get("background")

        box_mode = str(get_opt("box_mode"))
        box_alpha = int(get_opt("box_alpha"))
        box_color = str(get_opt("box_color"))
        box_tint = bool(get_opt("box_tint"))

        if is_namebox:
            nb_mode = str(get_opt("namebox_mode"))
            if nb_mode == "hidden":
                st.background = None
            elif nb_mode == "custom":
                nb_alpha = int(get_opt("namebox_alpha"))
                st.background = _make_background(orig_bg, box_mode, nb_alpha, box_color, box_tint)
            elif nb_mode == "follow":
                st.background = _make_background(orig_bg, box_mode, box_alpha, box_color, box_tint)
            return

        st.background = _make_background(orig_bg, box_mode, box_alpha, box_color, box_tint)

        by = int(get_opt("box_yoffset"))
        if by != 0:
            base_y = orig.get("yoffset") or 0
            st.yoffset = int(base_y) + by

    def _is_any_override_active():
        for k, default_val in DEFAULTS.items():
            if k in ("enabled", "hotkey", "dock", "show_corner_btn"):
                continue
            cur = get_opt(k)
            if cur != default_val:
                return True
        return False

    def _overrides_enabled():
        return bool(get_opt("enabled")) and (not comparing_original) and _is_any_override_active()

    def _snapshot_widget_style(w):
        st = getattr(w, "style", None)
        if st is None:
            return None, None
        if not hasattr(w, "_anishade_tb_orig_props"):
            try:
                raw_props = getattr(st, "properties", None)
                orig_props = [_RAW_DICT(d) for d in raw_props] if isinstance(raw_props, (_RAW_LIST, tuple)) else None
            except Exception:
                orig_props = None
            resolved = {}
            for attr in ("background", "font", "size", "color", "xoffset", "yoffset"):
                try:
                    resolved[attr] = getattr(st, attr)
                except Exception:
                    resolved[attr] = None
            try:
                w._anishade_tb_orig_props = orig_props
                w._anishade_tb_orig_resolved = resolved
            except Exception:
                return orig_props, resolved
        return w._anishade_tb_orig_props, w._anishade_tb_orig_resolved

    def _patch_live_screen(scr):
        """Patch live say/nvl screen widgets so inline screen properties (such as
        ``window: background 'gui/textbox.png'`` or ``text what outlines [...]``)
        respond live alongside global styles.
        """
        if not _initialized or scr is None:
            return
        sname = getattr(scr, "screen_name", None)
        if not sname:
            return
        first = sname[0] if isinstance(sname, (tuple, _RAW_LIST)) else str(sname)
        if first not in ("say", "nvl", "multiple_say"):
            return
        widgets = getattr(scr, "widgets", None)
        if not isinstance(widgets, _RAW_DICT) or not widgets:
            return

        active = _overrides_enabled()
        cur_rev = _settings_rev

        for wid, is_window, is_sub in (
            ("window", True, False),
            ("namebox", True, True),
            ("what", False, False),
            ("who", False, True),
        ):
            w = widgets.get(wid)
            if w is None or not hasattr(w, "style"):
                continue
            was_active = getattr(w, "_anishade_tb_applied_active", False)
            if not active and not was_active:
                continue
            if active and was_active and getattr(w, "_anishade_tb_applied_rev", -1) == cur_rev:
                continue
            orig_props, orig_resolved = _snapshot_widget_style(w)
            # Only restore if we previously snapshotted / patched this widget
            if orig_props is not None:
                _restore_style_props(w.style, orig_props, orig_resolved)
            if active and orig_resolved is not None:
                snap = {"resolved": orig_resolved}
                if is_window:
                    _apply_window_style(w.style, snap, is_namebox=is_sub)
                else:
                    _apply_text_style(w.style, snap, is_speaker=is_sub)
                _unbuild_style_safe(w.style)
            try:
                w._anishade_tb_applied_active = active
                w._anishade_tb_applied_rev = cur_rev
            except Exception:
                pass
            if not is_window:
                try:
                    if hasattr(w, "kill_layout"):
                        w.kill_layout()
                    w.dirty = True
                except Exception:
                    pass
            try:
                rr = _rp_mod("renpy.display.render")
                if rr is not None:
                    rr.redraw(w, 0)
            except Exception:
                pass

    def _install_screen_hook():
        try:
            sc_mod = _rp_mod("renpy.display.screen")
            cls = getattr(sc_mod, "ScreenDisplayable", None)
            if cls is None or getattr(cls, "_anishade_tb_hooked", False):
                return
            orig_update = cls.update

            def _wrapped_update(self, *args, **kwargs):
                rv = orig_update(self, *args, **kwargs)
                try:
                    _patch_live_screen(self)
                except Exception:
                    pass
                return rv

            cls.update = _wrapped_update
            cls._anishade_tb_hooked = True
        except Exception:
            pass

    _TRACKED_STYLES = (
        "window",
        "say_window",
        "nvl_window",
        "namebox",
        "say_dialogue",
        "say_thought",
        "nvl_dialogue",
        "nvl_thought",
        "say_label",
        "namebox_label",
        "nvl_label",
    )

    def _styles_ready():
        try:
            g = _rp_mod("renpy.game")
            if g is not None and hasattr(g, "after_init") and (not g.after_init):
                return False
        except Exception:
            pass
        # Also verify that Ren'Py's translation/style blocks have populated core styles
        # (in Ren'Py 7/8, `style window:` in screens.rpy executes during init_translation(),
        # AFTER all `init` blocks finish).
        try:
            if _style_exists("window"):
                win_props = getattr(store.style.window, "properties", None)
                if isinstance(win_props, (_RAW_LIST, tuple)) and len(win_props) > 0:
                    return True
            if _style_exists("say_dialogue"):
                dlg_props = getattr(store.style.say_dialogue, "properties", None)
                if isinstance(dlg_props, (_RAW_LIST, tuple)) and len(dlg_props) > 0:
                    return True
        except Exception:
            pass
        return False

    def _ensure_snapshots(force=False):
        global _snapshots_ready
        if _snapshots_ready and (not force):
            return True
        if not _styles_ready():
            return False
        _snapshots.clear()
        try:
            store.style.rebuild()
        except Exception:
            pass
        for style_name in _TRACKED_STYLES:
            snap = _snapshot_style(style_name)
            if snap is not None:
                _snapshots[style_name] = snap
        _snapshots_ready = bool(_snapshots)
        return _snapshots_ready

    def _on_language_changed():
        global _snapshots_ready
        _snapshots.clear()
        _snapshots_ready = False
        apply_styles()

    def apply_styles():
        global _settings_rev
        if not _initialized:
            return
        _settings_rev += 1

        # Lazily capture original styles AFTER Ren'Py's init_translation() has
        # populated screens.rpy style blocks (window yalign/ysize, say_dialogue xpos/ypos).
        if _ensure_snapshots():
            # Step 1: Losslessly restore all snapshotted styles to the game's original definitions.
            restored = {}
            for name, snap in _snapshots.items():
                restored[name] = _restore_style(snap)

            # Step 2: Apply user overrides only when enabled and not comparing original.
            if _overrides_enabled():
                for name in ("say_dialogue", "say_thought", "nvl_dialogue", "nvl_thought"):
                    if name in restored:
                        _apply_text_style(restored[name], _snapshots[name], is_speaker=False)

                for name in ("say_label", "namebox_label", "nvl_label"):
                    if name in restored:
                        _apply_text_style(restored[name], _snapshots[name], is_speaker=True)

                # Apply textbox background/offset to say_window (if defined) and window (and nvl_window).
                win_targets = []
                if "say_window" in restored:
                    win_targets.append("say_window")
                if "window" in restored:
                    win_targets.append("window")
                if "nvl_window" in restored:
                    win_targets.append("nvl_window")
                for name in win_targets:
                    _apply_window_style(restored[name], _snapshots[name], is_namebox=False)

                if "namebox" in restored:
                    _apply_window_style(restored["namebox"], _snapshots["namebox"], is_namebox=True)

            try:
                store.style.rebuild()
            except Exception:
                pass

        # Step 3: Also patch any currently active say/nvl screen widgets immediately
        # so inline screen overrides (like background "gui/textbox.png") update live!
        rr = _rp_mod("renpy.display.render")
        for scr_name in ("say", "nvl"):
            try:
                scr = renpy.get_screen(scr_name)
                if scr is not None:
                    _patch_live_screen(scr)
                    if rr is not None:
                        rr.redraw(scr, 0)
            except Exception:
                pass

    def apply_preset(preset_key):
        for key, label, _desc, values in PRESETS:
            if key == preset_key:
                for k, default_val in DEFAULTS.items():
                    if k in ("hotkey", "dock", "show_corner_btn"):
                        continue
                    setattr(store.persistent, _pkey(k), default_val)
                for k, v in values.items():
                    setattr(store.persistent, _pkey(k), v)
                setattr(store.persistent, _pkey("enabled"), True)
                global comparing_original, status_note
                comparing_original = False
                status_note = "Preset applied: " + label
                apply_styles()
                renpy.restart_interaction()
                return

    def reset_all():
        apply_preset("default")

    def toggle_compare():
        global comparing_original
        comparing_original = not comparing_original
        apply_styles()
        renpy.restart_interaction()

    def toggle_minimized():
        global minimized
        minimized = not minimized
        renpy.restart_interaction()

    def toggle_sample():
        global show_sample
        show_sample = not show_sample
        renpy.restart_interaction()

    def toggle_dock():
        cur = str(get_opt("dock"))
        set_opt("dock", "left" if cur == "right" else "right", apply_now=False)

    def set_tab(tab_name):
        global active_tab
        active_tab = tab_name
        renpy.restart_interaction()

    def step_opt(name, delta, lo, hi, as_float=False):
        cur = get_opt(name)
        if name == "line_spacing" and cur == -999:
            cur = 0
        elif name == "kerning" and cur <= -900.0:
            cur = 0.0
        elif name == "outline_size" and cur < 0:
            cur = 0
        if as_float:
            new_val = round(_clamp(float(cur) + float(delta), float(lo), float(hi)), 2)
        else:
            new_val = int(_clamp(int(cur) + int(delta), int(lo), int(hi)))
        set_opt(name, new_val)

    def current_hotkey_label():
        hk = str(get_opt("hotkey"))
        for key, label, _keys in HOTKEY_CHOICES:
            if key == hk:
                return label
        return "Shift+T / F8"

    def current_font_label():
        cur = str(get_opt("font") or "")
        for path, label, _grp in _available_fonts:
            if path == cur:
                return label
        return cur or "Game Default"

    def supports_tint():
        return getattr(store, "TintMatrix", None) is not None

    def get_fonts():
        return _available_fonts

    def get_ui_font():
        return _ui_font

    def get_existing_game_keys():
        return _existing_game_keys

    def _install_hotkey():
        global _keymap_obj
        hk = str(get_opt("hotkey"))
        keys = ["shift_K_t", "K_F8"]
        for key, _label, binding in HOTKEY_CHOICES:
            if key == hk:
                keys = list(binding)
                break
        store.config.keymap["anishade_textbox_toggle"] = keys

        # Ren'Py's built-in profile_once binds K_F8 by default and swallows it before
        # user keymaps run. Unbind K_F8 from profile_once when our hotkey uses F8.
        if "K_F8" in keys:
            try:
                prof = store.config.keymap.get("profile_once")
                if prof and "K_F8" in prof:
                    prof.remove("K_F8")
            except Exception:
                pass

        # Insert our underlay Keymap at index 0 so it runs BEFORE Ren'Py's _default_keymap.
        try:
            if _keymap_obj is None:
                _keymap_obj = renpy.Keymap(anishade_textbox_toggle=toggle_editor)
            if _keymap_obj in store.config.underlay:
                store.config.underlay.remove(_keymap_obj)
            store.config.underlay.insert(0, _keymap_obj)
        except Exception:
            pass

        try:
            renpy.clear_keymap_cache()
        except Exception:
            pass

    def in_menu_screen():
        try:
            for name in ("preferences", "navigation", "main_menu"):
                if renpy.get_screen(name) is not None:
                    return True
        except Exception:
            pass
        return False

    def is_in_game_menu():
        try:
            if getattr(store, "main_menu", False):
                return False
            ctx = renpy.context()
            return bool(getattr(ctx, "_menu", False))
        except Exception:
            return False

    def request_open_after_menu():
        global pending_open
        pending_open = True

    def consume_pending_open():
        global pending_open
        if pending_open and (not is_in_game_menu()):
            pending_open = False
            open_editor()

    def open_editor():
        global comparing_original, minimized, show_sample, status_note, pending_open
        comparing_original = False
        minimized = False
        pending_open = False
        status_note = ""
        # If the game isn't currently displaying a dialogue box, auto-show a live
        # sample textbox using the game's real styles over the current scene!
        try:
            show_sample = renpy.get_screen("say") is None
        except Exception:
            show_sample = True
        apply_styles()
        renpy.show_screen(SCREEN_NAME)
        renpy.restart_interaction()

    def close_editor():
        global comparing_original
        if comparing_original:
            comparing_original = False
            apply_styles()
        if renpy.get_screen(SCREEN_NAME):
            renpy.hide_screen(SCREEN_NAME)
        renpy.restart_interaction()

    def toggle_editor():
        if renpy.get_screen(SCREEN_NAME):
            close_editor()
        elif is_in_game_menu():
            request_open_after_menu()
            try:
                renpy.run(store.Return())
            except Exception:
                open_editor()
        else:
            open_editor()

    def ui_scale():
        try:
            w = float(store.config.screen_width)
            h = float(store.config.screen_height)
            s = min(w / 1920.0, h / 1080.0)
            return _clamp(s, 0.52, 1.85)
        except Exception:
            return 0.75

    def sc(px):
        return max(1, int(round(float(px) * ui_scale())))

    def col_w(total_w, cols, gap):
        return max(16, int((int(total_w) - int(gap) * (int(cols) - 1)) // int(cols)))

    class _AniShadeBarValue(store.BarValue):
        def __init__(self, opt_name, min_val, max_val, step=1, as_float=False, sentinel=None):
            self.opt_name = opt_name
            self.min_val = min_val
            self.max_val = max_val
            self.step = step
            self.as_float = as_float
            self.sentinel = sentinel

        def _changed(self, raw_value):
            if self.as_float:
                val = round(float(self.min_val) + float(raw_value), 2)
            else:
                val = int(round(float(self.min_val) + float(raw_value)))
            val = _clamp(val, self.min_val, self.max_val)
            set_opt(self.opt_name, val, apply_now=True)

        def get_adjustment(self):
            cur = get_opt(self.opt_name)
            if self.sentinel is not None and cur == self.sentinel:
                cur = 0.0 if self.as_float else 0
            cur = _clamp(cur, self.min_val, self.max_val)
            span = float(self.max_val - self.min_val) if self.as_float else int(self.max_val - self.min_val)
            pos = float(cur - self.min_val) if self.as_float else int(cur - self.min_val)
            return store.ui.adjustment(
                range=span,
                value=pos,
                changed=self._changed,
                step=self.step,
            )

        def get_style(self):
            return ("anishade_tb_bar", "vbar")

    def bar_value(opt_name, min_val, max_val, step=1, as_float=False, sentinel=None):
        return _AniShadeBarValue(opt_name, min_val, max_val, step=step, as_float=as_float, sentinel=sentinel)

    def init_plugin():
        global _initialized, _available_fonts, _ui_font, _existing_game_keys
        if _initialized:
            return
        _ui_font = _detect_ui_font()
        _available_fonts = _discover_fonts()
        _existing_game_keys = _detect_runtime_existing_settings()

        # NOTE: Do NOT snapshot or modify named styles (window, say_dialogue, etc.)
        # during init! In Ren'Py 7/8, `style window:` blocks in screens.rpy execute
        # later inside init_translation(). Snapshotting happens lazily after init.
        _initialized = True
        _install_screen_hook()
        _install_hotkey()

        # Register the lightweight launcher screen so the hotkey works everywhere
        # and a clean "Textbox Editor" button appears inside Preferences / Pause Menu
        # without adding any clutter during gameplay.
        try:
            if hasattr(store.config, "always_shown_screens"):
                if LAUNCHER_SCREEN_NAME not in store.config.always_shown_screens:
                    store.config.always_shown_screens.append(LAUNCHER_SCREEN_NAME)
            elif hasattr(store.config, "overlay_screens"):
                if LAUNCHER_SCREEN_NAME not in store.config.overlay_screens:
                    store.config.overlay_screens.append(LAUNCHER_SCREEN_NAME)
        except Exception:
            pass

        # Ensure styles stay synced after loading saves, starting a game, or changing language.
        try:
            if apply_styles not in store.config.after_load_callbacks:
                store.config.after_load_callbacks.append(apply_styles)
        except Exception:
            pass
        try:
            if apply_styles not in store.config.start_callbacks:
                store.config.start_callbacks.append(apply_styles)
        except Exception:
            pass
        try:
            cbs = getattr(store.config, "change_language_callbacks", None)
            if cbs is not None and _on_language_changed not in cbs:
                cbs.append(_on_language_changed)
        except Exception:
            pass

    init_plugin()


# Isolated editor styles inheriting from `empty` so game themes never break the UI
# and textbox edits never distort the editor itself.
init 1101:
    style anishade_tb_panel is empty:
        background Solid("#0f131ee6")

    style anishade_tb_header is empty:
        background Solid("#171d2df2")

    style anishade_tb_card is empty:
        background Solid("#161c2bcc")

    style anishade_tb_text is empty:
        font anishade_tb.get_ui_font()
        color "#e6ecf7"
        size anishade_tb.sc(19)

    style anishade_tb_muted is empty:
        font anishade_tb.get_ui_font()
        color "#9aa6c2"
        size anishade_tb.sc(16)

    style anishade_tb_btn is empty:
        background Solid("#1f273b")
        hover_background Solid("#2e3a59")
        selected_background Solid("#4263eb")
        insensitive_background Solid("#151a26")
        xpadding anishade_tb.sc(12)
        ypadding anishade_tb.sc(6)

    style anishade_tb_btn_text is empty:
        font anishade_tb.get_ui_font()
        color "#dce3f2"
        hover_color "#ffffff"
        selected_color "#ffffff"
        insensitive_color "#68738c"
        size anishade_tb.sc(16)
        xalign 0.5
        yalign 0.5

    style anishade_tb_tab is empty:
        background Solid("#171d2d")
        hover_background Solid("#26304a")
        selected_background Solid("#4263eb")
        xpadding anishade_tb.sc(10)
        ypadding anishade_tb.sc(8)

    style anishade_tb_tab_text is empty:
        font anishade_tb.get_ui_font()
        color "#a9b5d1"
        hover_color "#ffffff"
        selected_color "#ffffff"
        size anishade_tb.sc(16)
        xalign 0.5
        yalign 0.5

    style anishade_tb_bar is empty:
        left_bar Solid("#5c7cfa")
        right_bar Solid("#252d40")
        thumb None
        ysize anishade_tb.sc(14)


screen anishade_textbox_editor():
    modal True
    zorder 950

    key "K_ESCAPE" action Function(anishade_tb.close_editor)
    key "game_menu" action Function(anishade_tb.close_editor)
    key "anishade_textbox_toggle" action Function(anishade_tb.close_editor)

    $ _sc = anishade_tb.sc
    $ _cw = anishade_tb.col_w
    $ _dock = anishade_tb.get_opt("dock")
    $ _panel_xalign = 0.985 if _dock == "right" else 0.015
    $ _panel_w = min(max(_sc(540), int(config.screen_width * 0.30)), int(config.screen_width * 0.88))
    $ _pad_x = _sc(14)
    $ _inner_w = _panel_w - _pad_x * 2
    $ _vp_h = min(max(_sc(340), int(config.screen_height * 0.48)), int(config.screen_height * 0.56))
    $ _content_w = _panel_w - _sc(36)
    $ _card_pad = _sc(10)
    $ _card_w = _content_w - _card_pad * 2
    $ _sm_btn = _sc(34)
    $ _rst_btn = _sc(48)
    $ _gap = _sc(6)
    $ _bar_w_4 = max(_sc(80), _card_w - (_sm_btn * 2) - _rst_btn - (_gap * 3))
    $ _bar_w_3 = max(_sc(80), _card_w - (_sm_btn * 2) - (_gap * 2))
    $ _tab = anishade_tb.active_tab
    $ _enabled = bool(anishade_tb.get_opt("enabled"))
    $ _comparing = bool(anishade_tb.comparing_original)
    $ _existing = anishade_tb.get_existing_game_keys()

    # Live sample textbox at the bottom when the game has no active say screen
    # (or when the user toggles Sample on) — uses the exact active game styles!
    if anishade_tb.show_sample:
        $ _win_style = "say_window" if anishade_tb.has_style("say_window") else "window"
        $ _lbl_style = "say_label" if anishade_tb.has_style("say_label") else "default"
        $ _dlg_style = "say_dialogue" if anishade_tb.has_style("say_dialogue") else "default"
        window:
            style _win_style
            if anishade_tb.has_style("namebox"):
                window:
                    style "namebox"
                    text "Preview Speaker" style _lbl_style
            text "This is a live preview over the current scene. Adjust font, shadow, outline, and box opacity to see instant results." style _dlg_style

    if anishade_tb.minimized:
        frame:
            style "anishade_tb_header"
            xalign _panel_xalign
            yalign 0.025
            xpadding _sc(12)
            ypadding _sc(8)
            hbox:
                spacing _sc(8)
                text "Textbox Editor" style "anishade_tb_text" size _sc(16) yalign 0.5
                textbutton ("Original" if _comparing else "Compare"):
                    style "anishade_tb_btn"
                    text_style "anishade_tb_btn_text"
                    selected _comparing
                    action Function(anishade_tb.toggle_compare)
                textbutton "Expand":
                    style "anishade_tb_btn"
                    text_style "anishade_tb_btn_text"
                    action Function(anishade_tb.toggle_minimized)
                textbutton "X":
                    style "anishade_tb_btn"
                    text_style "anishade_tb_btn_text"
                    action Function(anishade_tb.close_editor)
    else:
        frame:
            style "anishade_tb_panel"
            xalign _panel_xalign
            yalign 0.025
            xsize _panel_w
            padding (0, 0)

            vbox:
                xsize _panel_w
                spacing 0

                # Top bar: title + live inspection toolbar on its own clean row
                frame:
                    style "anishade_tb_header"
                    xsize _panel_w
                    xpadding _pad_x
                    ypadding _sc(10)
                    vbox:
                        xsize _inner_w
                        spacing _sc(8)
                        fixed:
                            xsize _inner_w
                            ysize _sc(24)
                            text "Migaki Textbox Editor" style "anishade_tb_text" size _sc(18) xalign 0.0 yalign 0.5
                            text anishade_tb.current_hotkey_label() style "anishade_tb_muted" size _sc(13) xalign 1.0 yalign 0.5
                        $ _tb_w = _cw(_inner_w, 5, _sc(5))
                        hbox:
                            xsize _inner_w
                            spacing _sc(5)
                            textbutton ("Dock L" if _dock == "right" else "Dock R"):
                                style "anishade_tb_btn"
                                text_style "anishade_tb_btn_text"
                                xsize _tb_w
                                ysize _sc(30)
                                action Function(anishade_tb.toggle_dock)
                            textbutton "Peek":
                                style "anishade_tb_btn"
                                text_style "anishade_tb_btn_text"
                                xsize _tb_w
                                ysize _sc(30)
                                action Function(anishade_tb.toggle_minimized)
                            textbutton "Sample":
                                style "anishade_tb_btn"
                                text_style "anishade_tb_btn_text"
                                xsize _tb_w
                                ysize _sc(30)
                                selected anishade_tb.show_sample
                                action Function(anishade_tb.toggle_sample)
                            textbutton ("Orig" if _comparing else "Compare"):
                                style "anishade_tb_btn"
                                text_style "anishade_tb_btn_text"
                                xsize _tb_w
                                ysize _sc(30)
                                selected _comparing
                                action Function(anishade_tb.toggle_compare)
                            textbutton "Close":
                                style "anishade_tb_btn"
                                text_style "anishade_tb_btn_text"
                                xsize _tb_w
                                ysize _sc(30)
                                action Function(anishade_tb.close_editor)

                # Optional notice if the game itself appears to store built-in textbox settings
                if _existing:
                    frame:
                        style "anishade_tb_card"
                        xsize _panel_w
                        xpadding _pad_x
                        ypadding _sc(6)
                        text ("Note: game persistent keys detected (" + ", ".join(_existing) + ").") style "anishade_tb_muted" color "#ffd166" size _sc(13)

                # Tab bar (4 equal columns)
                frame:
                    style "anishade_tb_header"
                    xsize _panel_w
                    xpadding _pad_x
                    ypadding _sc(6)
                    $ _tab_w = _cw(_inner_w, 4, _sc(4))
                    hbox:
                        xsize _inner_w
                        spacing _sc(4)
                        for _tk, _tl in (("text", "Text"), ("shadow", "Shadow"), ("box", "Box"), ("presets", "Presets")):
                            textbutton _tl:
                                style "anishade_tb_tab"
                                text_style "anishade_tb_tab_text"
                                xsize _tab_w
                                ysize _sc(34)
                                selected (_tab == _tk)
                                action Function(anishade_tb.set_tab, _tk)

                # Scrollable tab body
                viewport:
                    id "anishade_tb_vp"
                    xsize _panel_w
                    ysize _vp_h
                    scrollbars "vertical"
                    mousewheel True
                    draggable True
                    vscrollbar_base_bar Solid("#161b28")
                    vscrollbar_thumb Solid("#4b597a")
                    vscrollbar_hover_thumb Solid("#6c8cff")
                    vscrollbar_xsize _sc(8)

                    vbox:
                        xpos _pad_x
                        xsize _content_w
                        spacing _sc(10)

                        null height _sc(4)

                        # ====================================================
                        # TAB 1: TEXT & FONT
                        # ====================================================
                        if _tab == "text":
                            # Font picker
                            frame:
                                style "anishade_tb_card"
                                xsize _content_w
                                padding (_card_pad, _sc(8))
                                vbox:
                                    xsize _card_w
                                    spacing _sc(6)
                                    fixed:
                                        xsize _card_w
                                        ysize _sc(22)
                                        text "Font Family" style "anishade_tb_text" size _sc(15) xalign 0.0 yalign 0.5
                                        text anishade_tb.current_font_label() style "anishade_tb_muted" size _sc(13) xalign 1.0 yalign 0.5
                                    $ _cur_font = anishade_tb.get_opt("font")
                                    viewport:
                                        xsize _card_w
                                        ysize _sc(132)
                                        scrollbars "vertical"
                                        mousewheel True
                                        draggable True
                                        vscrollbar_base_bar Solid("#161b28")
                                        vscrollbar_thumb Solid("#4b597a")
                                        vscrollbar_hover_thumb Solid("#6c8cff")
                                        vscrollbar_xsize _sc(8)
                                        vbox:
                                            xsize (_card_w - _sc(14))
                                            spacing _sc(4)
                                            for _fpath, _flabel, _fgrp in anishade_tb.get_fonts():
                                                textbutton _flabel:
                                                    style "anishade_tb_btn"
                                                    text_style "anishade_tb_btn_text"
                                                    xsize (_card_w - _sc(14))
                                                    ysize _sc(30)
                                                    text_xalign 0.0
                                                    selected (_cur_font == _fpath)
                                                    action Function(anishade_tb.set_opt, "font", _fpath)

                            # Font size offset
                            $ _sz = int(anishade_tb.get_opt("size_offset"))
                            frame:
                                style "anishade_tb_card"
                                xsize _content_w
                                padding (_card_pad, _sc(8))
                                vbox:
                                    xsize _card_w
                                    spacing _sc(6)
                                    fixed:
                                        xsize _card_w
                                        ysize _sc(22)
                                        text "Font Size Offset" style "anishade_tb_text" size _sc(15) xalign 0.0 yalign 0.5
                                        text ("Default" if _sz == 0 else ("%+d px" % _sz)) style "anishade_tb_muted" size _sc(14) xalign 1.0 yalign 0.5
                                    hbox:
                                        xsize _card_w
                                        spacing _gap
                                        textbutton "-":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "size_offset", -1, -12, 24)
                                        bar:
                                            style "anishade_tb_bar"
                                            value anishade_tb.bar_value("size_offset", -12, 24, 1)
                                            xsize _bar_w_4
                                            ysize _sc(16)
                                            yalign 0.5
                                        textbutton "+":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "size_offset", 1, -12, 24)
                                        textbutton "0":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _rst_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.set_opt, "size_offset", 0)

                            # Text color & opacity
                            $ _tcol = anishade_tb.get_opt("text_color")
                            $ _talpha = int(anishade_tb.get_opt("text_alpha"))
                            $ _sw_w = _cw(_card_w, 3, _sc(5))
                            frame:
                                style "anishade_tb_card"
                                xsize _content_w
                                padding (_card_pad, _sc(8))
                                vbox:
                                    xsize _card_w
                                    spacing _sc(6)
                                    fixed:
                                        xsize _card_w
                                        ysize _sc(22)
                                        text "Text Color" style "anishade_tb_text" size _sc(15) xalign 0.0 yalign 0.5
                                        text (_tcol if _tcol else "Game Default") style "anishade_tb_muted" size _sc(13) xalign 1.0 yalign 0.5
                                    hbox:
                                        xsize _card_w
                                        box_wrap True
                                        spacing _sc(5)
                                        box_wrap_spacing _sc(5)
                                        for _hex, _cname in anishade_tb.TEXT_COLOR_PRESETS:
                                            textbutton _cname:
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _sw_w
                                                ysize _sc(28)
                                                selected (_tcol == _hex)
                                                action Function(anishade_tb.set_opt, "text_color", _hex)

                                    fixed:
                                        xsize _card_w
                                        ysize _sc(22)
                                        text "Text Opacity" style "anishade_tb_muted" size _sc(14) xalign 0.0 yalign 0.5
                                        text ("%d%%" % _talpha) style "anishade_tb_muted" size _sc(14) xalign 1.0 yalign 0.5
                                    hbox:
                                        xsize _card_w
                                        spacing _gap
                                        textbutton "-":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "text_alpha", -5, 30, 100)
                                        bar:
                                            style "anishade_tb_bar"
                                            value anishade_tb.bar_value("text_alpha", 30, 100, 1)
                                            xsize _bar_w_3
                                            ysize _sc(16)
                                            yalign 0.5
                                        textbutton "+":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "text_alpha", 5, 30, 100)

                            # Bold / Italic / Alignment
                            $ _bold = anishade_tb.get_opt("bold")
                            $ _italic = anishade_tb.get_opt("italic")
                            $ _align = anishade_tb.get_opt("text_align")
                            $ _lbl_w = _sc(64)
                            $ _seg3_w = _cw(_card_w - _lbl_w - _sc(6), 3, _sc(4))
                            $ _seg4_w = _cw(_card_w - _lbl_w - _sc(6), 4, _sc(4))
                            frame:
                                style "anishade_tb_card"
                                xsize _content_w
                                padding (_card_pad, _sc(8))
                                vbox:
                                    xsize _card_w
                                    spacing _sc(6)
                                    hbox:
                                        xsize _card_w
                                        spacing _sc(4)
                                        text "Bold" style "anishade_tb_muted" size _sc(14) xsize _lbl_w yalign 0.5
                                        for _mk, _ml in (("default", "Default"), ("on", "On"), ("off", "Off")):
                                            textbutton _ml:
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _seg3_w
                                                ysize _sc(28)
                                                selected (_bold == _mk)
                                                action Function(anishade_tb.set_opt, "bold", _mk)
                                    hbox:
                                        xsize _card_w
                                        spacing _sc(4)
                                        text "Italic" style "anishade_tb_muted" size _sc(14) xsize _lbl_w yalign 0.5
                                        for _mk, _ml in (("default", "Default"), ("on", "On"), ("off", "Off")):
                                            textbutton _ml:
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _seg3_w
                                                ysize _sc(28)
                                                selected (_italic == _mk)
                                                action Function(anishade_tb.set_opt, "italic", _mk)
                                    hbox:
                                        xsize _card_w
                                        spacing _sc(4)
                                        text "Align" style "anishade_tb_muted" size _sc(14) xsize _lbl_w yalign 0.5
                                        for _ak, _al in (("default", "Def"), ("left", "Left"), ("center", "Mid"), ("right", "Right")):
                                            textbutton _al:
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _seg4_w
                                                ysize _sc(28)
                                                selected (_align == _ak)
                                                action Function(anishade_tb.set_opt, "text_align", _ak)

                            # Line spacing & Kerning
                            $ _ls = int(anishade_tb.get_opt("line_spacing"))
                            $ _kern = float(anishade_tb.get_opt("kerning"))
                            frame:
                                style "anishade_tb_card"
                                xsize _content_w
                                padding (_card_pad, _sc(8))
                                vbox:
                                    xsize _card_w
                                    spacing _sc(6)
                                    fixed:
                                        xsize _card_w
                                        ysize _sc(22)
                                        text "Line Spacing" style "anishade_tb_muted" size _sc(14) xalign 0.0 yalign 0.5
                                        text ("Default" if _ls == -999 else ("%+d px" % _ls)) style "anishade_tb_muted" size _sc(14) xalign 1.0 yalign 0.5
                                    hbox:
                                        xsize _card_w
                                        spacing _gap
                                        textbutton "-":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "line_spacing", -1, -6, 24)
                                        bar:
                                            style "anishade_tb_bar"
                                            value anishade_tb.bar_value("line_spacing", -6, 24, 1, False, -999)
                                            xsize _bar_w_4
                                            ysize _sc(16)
                                            yalign 0.5
                                        textbutton "+":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "line_spacing", 1, -6, 24)
                                        textbutton "Def":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _rst_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.set_opt, "line_spacing", -999)

                                    fixed:
                                        xsize _card_w
                                        ysize _sc(22)
                                        text "Letter Spacing" style "anishade_tb_muted" size _sc(14) xalign 0.0 yalign 0.5
                                        text ("Default" if _kern <= -900.0 else ("%+.1f px" % _kern)) style "anishade_tb_muted" size _sc(14) xalign 1.0 yalign 0.5
                                    hbox:
                                        xsize _card_w
                                        spacing _gap
                                        textbutton "-":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "kerning", -0.5, -2.0, 6.0, True)
                                        bar:
                                            style "anishade_tb_bar"
                                            value anishade_tb.bar_value("kerning", -2.0, 6.0, 0.5, True, -999.0)
                                            xsize _bar_w_4
                                            ysize _sc(16)
                                            yalign 0.5
                                        textbutton "+":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "kerning", 0.5, -2.0, 6.0, True)
                                        textbutton "Def":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _rst_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.set_opt, "kerning", -999.0)

                        # ====================================================
                        # TAB 2: OUTLINE & DROP SHADOW
                        # ====================================================
                        elif _tab == "shadow":
                            $ _osize = int(anishade_tb.get_opt("outline_size"))
                            $ _ocol = anishade_tb.get_opt("outline_color")
                            $ _oalpha = int(anishade_tb.get_opt("outline_alpha"))
                            $ _sw_w = _cw(_card_w, 3, _sc(5))
                            frame:
                                style "anishade_tb_card"
                                xsize _content_w
                                padding (_card_pad, _sc(8))
                                vbox:
                                    xsize _card_w
                                    spacing _sc(6)
                                    fixed:
                                        xsize _card_w
                                        ysize _sc(22)
                                        text "Text Outline" style "anishade_tb_text" size _sc(15) xalign 0.0 yalign 0.5
                                        text ("Game Default" if _osize < 0 else ("Off" if _osize == 0 else ("%d px" % _osize))) style "anishade_tb_muted" size _sc(14) xalign 1.0 yalign 0.5
                                    hbox:
                                        xsize _card_w
                                        spacing _gap
                                        textbutton "-":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "outline_size", -1, 0, 8)
                                        bar:
                                            style "anishade_tb_bar"
                                            value anishade_tb.bar_value("outline_size", 0, 8, 1, False, -1)
                                            xsize _bar_w_4
                                            ysize _sc(16)
                                            yalign 0.5
                                        textbutton "+":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "outline_size", 1, 0, 8)
                                        textbutton "Def":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _rst_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.set_opt, "outline_size", -1)

                                    hbox:
                                        xsize _card_w
                                        box_wrap True
                                        spacing _sc(5)
                                        box_wrap_spacing _sc(5)
                                        for _hex, _cname in anishade_tb.OUTLINE_COLOR_PRESETS:
                                            textbutton _cname:
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _sw_w
                                                ysize _sc(28)
                                                selected (_ocol == _hex)
                                                action Function(anishade_tb.set_opt, "outline_color", _hex)

                                    fixed:
                                        xsize _card_w
                                        ysize _sc(22)
                                        text "Outline Opacity" style "anishade_tb_muted" size _sc(14) xalign 0.0 yalign 0.5
                                        text ("%d%%" % _oalpha) style "anishade_tb_muted" size _sc(14) xalign 1.0 yalign 0.5
                                    hbox:
                                        xsize _card_w
                                        spacing _gap
                                        textbutton "-":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "outline_alpha", -5, 10, 100)
                                        bar:
                                            style "anishade_tb_bar"
                                            value anishade_tb.bar_value("outline_alpha", 10, 100, 1)
                                            xsize _bar_w_3
                                            ysize _sc(16)
                                            yalign 0.5
                                        textbutton "+":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "outline_alpha", 5, 10, 100)

                            # Drop shadow controls
                            $ _smode = anishade_tb.get_opt("shadow_mode")
                            $ _sx = int(anishade_tb.get_opt("shadow_x"))
                            $ _sy = int(anishade_tb.get_opt("shadow_y"))
                            $ _scol = anishade_tb.get_opt("shadow_color")
                            $ _salpha = int(anishade_tb.get_opt("shadow_alpha"))
                            $ _ssoft = bool(anishade_tb.get_opt("shadow_soft"))
                            $ _m3_w = _cw(_card_w, 3, _sc(5))
                            frame:
                                style "anishade_tb_card"
                                xsize _content_w
                                padding (_card_pad, _sc(8))
                                vbox:
                                    xsize _card_w
                                    spacing _sc(6)
                                    text "Drop Shadow" style "anishade_tb_text" size _sc(15)
                                    hbox:
                                        xsize _card_w
                                        spacing _sc(5)
                                        for _mk, _ml in (("default", "Default"), ("off", "Off"), ("on", "On")):
                                            textbutton _ml:
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _m3_w
                                                ysize _sc(28)
                                                selected (_smode == _mk)
                                                action Function(anishade_tb.set_opt, "shadow_mode", _mk)

                                    if _smode == "on":
                                        fixed:
                                            xsize _card_w
                                            ysize _sc(22)
                                            text "Shadow Offset X" style "anishade_tb_muted" size _sc(14) xalign 0.0 yalign 0.5
                                            text ("%+d px" % _sx) style "anishade_tb_muted" size _sc(14) xalign 1.0 yalign 0.5
                                        hbox:
                                            xsize _card_w
                                            spacing _gap
                                            textbutton "-":
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _sm_btn
                                                ysize _sc(28)
                                                action Function(anishade_tb.step_opt, "shadow_x", -1, -8, 10)
                                            bar:
                                                style "anishade_tb_bar"
                                                value anishade_tb.bar_value("shadow_x", -8, 10, 1)
                                                xsize _bar_w_3
                                                ysize _sc(16)
                                                yalign 0.5
                                            textbutton "+":
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _sm_btn
                                                ysize _sc(28)
                                                action Function(anishade_tb.step_opt, "shadow_x", 1, -8, 10)

                                        fixed:
                                            xsize _card_w
                                            ysize _sc(22)
                                            text "Shadow Offset Y" style "anishade_tb_muted" size _sc(14) xalign 0.0 yalign 0.5
                                            text ("%+d px" % _sy) style "anishade_tb_muted" size _sc(14) xalign 1.0 yalign 0.5
                                        hbox:
                                            xsize _card_w
                                            spacing _gap
                                            textbutton "-":
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _sm_btn
                                                ysize _sc(28)
                                                action Function(anishade_tb.step_opt, "shadow_y", -1, -8, 10)
                                            bar:
                                                style "anishade_tb_bar"
                                                value anishade_tb.bar_value("shadow_y", -8, 10, 1)
                                                xsize _bar_w_3
                                                ysize _sc(16)
                                                yalign 0.5
                                            textbutton "+":
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _sm_btn
                                                ysize _sc(28)
                                                action Function(anishade_tb.step_opt, "shadow_y", 1, -8, 10)

                                        fixed:
                                            xsize _card_w
                                            ysize _sc(22)
                                            text "Shadow Opacity" style "anishade_tb_muted" size _sc(14) xalign 0.0 yalign 0.5
                                            text ("%d%%" % _salpha) style "anishade_tb_muted" size _sc(14) xalign 1.0 yalign 0.5
                                        hbox:
                                            xsize _card_w
                                            spacing _gap
                                            textbutton "-":
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _sm_btn
                                                ysize _sc(28)
                                                action Function(anishade_tb.step_opt, "shadow_alpha", -5, 10, 100)
                                            bar:
                                                style "anishade_tb_bar"
                                                value anishade_tb.bar_value("shadow_alpha", 10, 100, 1)
                                                xsize _bar_w_3
                                                ysize _sc(16)
                                                yalign 0.5
                                            textbutton "+":
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _sm_btn
                                                ysize _sc(28)
                                                action Function(anishade_tb.step_opt, "shadow_alpha", 5, 10, 100)

                                        hbox:
                                            xsize _card_w
                                            box_wrap True
                                            spacing _sc(5)
                                            box_wrap_spacing _sc(5)
                                            for _hex, _cname in anishade_tb.OUTLINE_COLOR_PRESETS:
                                                textbutton _cname:
                                                    style "anishade_tb_btn"
                                                    text_style "anishade_tb_btn_text"
                                                    xsize _sw_w
                                                    ysize _sc(28)
                                                    selected (_scol == _hex)
                                                    action Function(anishade_tb.set_opt, "shadow_color", _hex)

                                        textbutton ("Soft Shadow: ON" if _ssoft else "Soft Shadow: OFF"):
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _card_w
                                            ysize _sc(30)
                                            selected _ssoft
                                            action Function(anishade_tb.set_opt, "shadow_soft", not _ssoft)

                        # ====================================================
                        # TAB 3: TEXTBOX & NAMEBOX
                        # ====================================================
                        elif _tab == "box":
                            $ _bmode = anishade_tb.get_opt("box_mode")
                            $ _balpha = int(anishade_tb.get_opt("box_alpha"))
                            $ _bcol = anishade_tb.get_opt("box_color")
                            $ _btint = bool(anishade_tb.get_opt("box_tint"))
                            $ _m3_w = _cw(_card_w, 3, _sc(5))
                            frame:
                                style "anishade_tb_card"
                                xsize _content_w
                                padding (_card_pad, _sc(8))
                                vbox:
                                    xsize _card_w
                                    spacing _sc(6)
                                    text "Textbox Background" style "anishade_tb_text" size _sc(15)
                                    hbox:
                                        xsize _card_w
                                        spacing _sc(5)
                                        for _mk, _ml in (("default", "Game Art"), ("solid", "Clean Solid"), ("hidden", "No Box")):
                                            textbutton _ml:
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _m3_w
                                                ysize _sc(28)
                                                selected (_bmode == _mk)
                                                action Function(anishade_tb.set_opt, "box_mode", _mk)

                                    if _bmode != "hidden":
                                        fixed:
                                            xsize _card_w
                                            ysize _sc(22)
                                            text "Box Opacity" style "anishade_tb_muted" size _sc(14) xalign 0.0 yalign 0.5
                                            text ("%d%%" % _balpha) style "anishade_tb_muted" size _sc(14) xalign 1.0 yalign 0.5
                                        hbox:
                                            xsize _card_w
                                            spacing _gap
                                            textbutton "-":
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _sm_btn
                                                ysize _sc(28)
                                                action Function(anishade_tb.step_opt, "box_alpha", -5, 0, 100)
                                            bar:
                                                style "anishade_tb_bar"
                                                value anishade_tb.bar_value("box_alpha", 0, 100, 1)
                                                xsize _bar_w_3
                                                ysize _sc(16)
                                                yalign 0.5
                                            textbutton "+":
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _sm_btn
                                                ysize _sc(28)
                                                action Function(anishade_tb.step_opt, "box_alpha", 5, 0, 100)

                                        if _bmode == "default" and anishade_tb.supports_tint():
                                            textbutton ("Tint Original Box: ON" if _btint else "Tint Original Box: OFF"):
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _card_w
                                                ysize _sc(30)
                                                selected _btint
                                                action Function(anishade_tb.set_opt, "box_tint", not _btint)

                                        if _bmode == "solid" or (_bmode == "default" and _btint and anishade_tb.supports_tint()):
                                            hbox:
                                                xsize _card_w
                                                box_wrap True
                                                spacing _sc(5)
                                                box_wrap_spacing _sc(5)
                                                for _hex, _cname in anishade_tb.BOX_COLOR_PRESETS:
                                                    textbutton _cname:
                                                        style "anishade_tb_btn"
                                                        text_style "anishade_tb_btn_text"
                                                        xsize _m3_w
                                                        ysize _sc(28)
                                                        selected (_bcol == _hex)
                                                        action Function(anishade_tb.set_opt, "box_color", _hex)

                            # Position offsets
                            $ _by = int(anishade_tb.get_opt("box_yoffset"))
                            $ _tx = int(anishade_tb.get_opt("text_xoffset"))
                            $ _ty = int(anishade_tb.get_opt("text_yoffset"))
                            frame:
                                style "anishade_tb_card"
                                xsize _content_w
                                padding (_card_pad, _sc(8))
                                vbox:
                                    xsize _card_w
                                    spacing _sc(6)
                                    text "Position & Inset" style "anishade_tb_text" size _sc(15)
                                    fixed:
                                        xsize _card_w
                                        ysize _sc(22)
                                        text "Box Vertical Shift" style "anishade_tb_muted" size _sc(14) xalign 0.0 yalign 0.5
                                        text ("%+d px" % _by) style "anishade_tb_muted" size _sc(14) xalign 1.0 yalign 0.5
                                    hbox:
                                        xsize _card_w
                                        spacing _gap
                                        textbutton "-":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "box_yoffset", -10, -200, 120)
                                        bar:
                                            style "anishade_tb_bar"
                                            value anishade_tb.bar_value("box_yoffset", -200, 120, 2)
                                            xsize _bar_w_4
                                            ysize _sc(16)
                                            yalign 0.5
                                        textbutton "+":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "box_yoffset", 10, -200, 120)
                                        textbutton "0":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _rst_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.set_opt, "box_yoffset", 0)

                                    fixed:
                                        xsize _card_w
                                        ysize _sc(22)
                                        text "Text Vertical Shift" style "anishade_tb_muted" size _sc(14) xalign 0.0 yalign 0.5
                                        text ("%+d px" % _ty) style "anishade_tb_muted" size _sc(14) xalign 1.0 yalign 0.5
                                    hbox:
                                        xsize _card_w
                                        spacing _gap
                                        textbutton "-":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "text_yoffset", -2, -60, 60)
                                        bar:
                                            style "anishade_tb_bar"
                                            value anishade_tb.bar_value("text_yoffset", -60, 60, 1)
                                            xsize _bar_w_4
                                            ysize _sc(16)
                                            yalign 0.5
                                        textbutton "+":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "text_yoffset", 2, -60, 60)
                                        textbutton "0":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _rst_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.set_opt, "text_yoffset", 0)

                                    fixed:
                                        xsize _card_w
                                        ysize _sc(22)
                                        text "Text Horizontal Shift" style "anishade_tb_muted" size _sc(14) xalign 0.0 yalign 0.5
                                        text ("%+d px" % _tx) style "anishade_tb_muted" size _sc(14) xalign 1.0 yalign 0.5
                                    hbox:
                                        xsize _card_w
                                        spacing _gap
                                        textbutton "-":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "text_xoffset", -4, -120, 120)
                                        bar:
                                            style "anishade_tb_bar"
                                            value anishade_tb.bar_value("text_xoffset", -120, 120, 2)
                                            xsize _bar_w_4
                                            ysize _sc(16)
                                            yalign 0.5
                                        textbutton "+":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "text_xoffset", 4, -120, 120)
                                        textbutton "0":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _rst_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.set_opt, "text_xoffset", 0)

                            # Namebox / Speaker settings
                            $ _nbmode = anishade_tb.get_opt("namebox_mode")
                            $ _nbalpha = int(anishade_tb.get_opt("namebox_alpha"))
                            $ _nfont = bool(anishade_tb.get_opt("name_follow_font"))
                            $ _nout = bool(anishade_tb.get_opt("name_follow_outline"))
                            $ _nsz = int(anishade_tb.get_opt("name_size_offset"))
                            $ _m2_w = _cw(_card_w, 2, _sc(6))
                            frame:
                                style "anishade_tb_card"
                                xsize _content_w
                                padding (_card_pad, _sc(8))
                                vbox:
                                    xsize _card_w
                                    spacing _sc(6)
                                    text "Speaker Name & Namebox" style "anishade_tb_text" size _sc(15)
                                    hbox:
                                        xsize _card_w
                                        spacing _sc(5)
                                        for _mk, _ml in (("follow", "Follow Box"), ("custom", "Custom"), ("hidden", "No Box")):
                                            textbutton _ml:
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _m3_w
                                                ysize _sc(28)
                                                selected (_nbmode == _mk)
                                                action Function(anishade_tb.set_opt, "namebox_mode", _mk)

                                    if _nbmode == "custom":
                                        fixed:
                                            xsize _card_w
                                            ysize _sc(22)
                                            text "Namebox Opacity" style "anishade_tb_muted" size _sc(14) xalign 0.0 yalign 0.5
                                            text ("%d%%" % _nbalpha) style "anishade_tb_muted" size _sc(14) xalign 1.0 yalign 0.5
                                        bar:
                                            style "anishade_tb_bar"
                                            value anishade_tb.bar_value("namebox_alpha", 0, 100, 1)
                                            xsize _card_w
                                            ysize _sc(16)

                                    fixed:
                                        xsize _card_w
                                        ysize _sc(22)
                                        text "Speaker Size Offset" style "anishade_tb_muted" size _sc(14) xalign 0.0 yalign 0.5
                                        text ("Default" if _nsz == 0 else ("%+d px" % _nsz)) style "anishade_tb_muted" size _sc(14) xalign 1.0 yalign 0.5
                                    hbox:
                                        xsize _card_w
                                        spacing _gap
                                        textbutton "-":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "name_size_offset", -1, -8, 16)
                                        bar:
                                            style "anishade_tb_bar"
                                            value anishade_tb.bar_value("name_size_offset", -8, 16, 1)
                                            xsize _bar_w_3
                                            ysize _sc(16)
                                            yalign 0.5
                                        textbutton "+":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "name_size_offset", 1, -8, 16)

                                    hbox:
                                        xsize _card_w
                                        spacing _sc(6)
                                        textbutton ("Sync Font: ON" if _nfont else "Sync Font: OFF"):
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _m2_w
                                            ysize _sc(28)
                                            selected _nfont
                                            action Function(anishade_tb.set_opt, "name_follow_font", not _nfont)
                                        textbutton ("Sync Outline: ON" if _nout else "Sync Outline: OFF"):
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _m2_w
                                            ysize _sc(28)
                                            selected _nout
                                            action Function(anishade_tb.set_opt, "name_follow_outline", not _nout)

                        # ====================================================
                        # TAB 4: PRESETS & HOTKEY
                        # ====================================================
                        else:
                            frame:
                                style "anishade_tb_card"
                                xsize _content_w
                                padding (_card_pad, _sc(8))
                                vbox:
                                    xsize _card_w
                                    spacing _sc(6)
                                    text "Quick Presets" style "anishade_tb_text" size _sc(15)
                                    for _pkey, _plabel, _pdesc, _pvals in anishade_tb.PRESETS:
                                        textbutton _plabel:
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _card_w
                                            ysize _sc(30)
                                            text_xalign 0.0
                                            action Function(anishade_tb.apply_preset, _pkey)
                                        text _pdesc style "anishade_tb_muted" size _sc(13) xsize _card_w

                            $ _hk_w = _cw(_card_w, 3, _sc(5))
                            frame:
                                style "anishade_tb_card"
                                xsize _content_w
                                padding (_card_pad, _sc(8))
                                vbox:
                                    xsize _card_w
                                    spacing _sc(6)
                                    text "Editor Hotkey" style "anishade_tb_text" size _sc(15)
                                    $ _cur_hk = anishade_tb.get_opt("hotkey")
                                    hbox:
                                        xsize _card_w
                                        box_wrap True
                                        spacing _sc(5)
                                        box_wrap_spacing _sc(5)
                                        for _hk_key, _hk_label, _hk_bind in anishade_tb.HOTKEY_CHOICES:
                                            textbutton _hk_label:
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _hk_w
                                                ysize _sc(28)
                                                selected (_cur_hk == _hk_key)
                                                action Function(anishade_tb.set_opt, "hotkey", _hk_key, False)
                                    $ _corner_btn = bool(anishade_tb.get_opt("show_corner_btn"))
                                    textbutton ("Gameplay Corner Button: ON" if _corner_btn else "Gameplay Corner Button: OFF"):
                                        style "anishade_tb_btn"
                                        text_style "anishade_tb_btn_text"
                                        xsize _card_w
                                        ysize _sc(30)
                                        selected _corner_btn
                                        action Function(anishade_tb.set_opt, "show_corner_btn", not _corner_btn, False)

                        null height _sc(6)

                # Bottom bar: master enable toggle, reset, close
                frame:
                    style "anishade_tb_header"
                    xsize _panel_w
                    xpadding _pad_x
                    ypadding _sc(9)
                    $ _ft_w = _cw(_inner_w, 3, _sc(6))
                    hbox:
                        xsize _inner_w
                        spacing _sc(6)
                        textbutton ("Overrides: ON" if _enabled else "Overrides: OFF"):
                            style "anishade_tb_btn"
                            text_style "anishade_tb_btn_text"
                            xsize _ft_w
                            ysize _sc(32)
                            selected _enabled
                            action Function(anishade_tb.set_opt, "enabled", not _enabled)
                        textbutton "Reset All":
                            style "anishade_tb_btn"
                            text_style "anishade_tb_btn_text"
                            xsize _ft_w
                            ysize _sc(32)
                            action Function(anishade_tb.reset_all)
                        textbutton "Done":
                            style "anishade_tb_btn"
                            text_style "anishade_tb_btn_text"
                            xsize _ft_w
                            ysize _sc(32)
                            action Function(anishade_tb.close_editor)


# Lightweight always-shown launcher:
# - Keeps the hotkey active across gameplay, Preferences, Pause Menu, and Main Menu.
# - Shows a sleek "Textbox Editor" button ONLY inside Preferences / Game Menu / Main Menu
#   (completely invisible during gameplay unless the user opts in to the corner button).
# - When clicked from in-game Preferences/Pause Menu, closes the menu so the floating
#   editor opens directly over the live game CG and dialogue textbox!
screen anishade_tb_launcher():
    zorder 900

    key "anishade_textbox_toggle" action Function(anishade_tb.toggle_editor)

    if anishade_tb.pending_open and not anishade_tb.is_in_game_menu():
        timer 0.01 action Function(anishade_tb.consume_pending_open)

    if not renpy.get_screen("anishade_textbox_editor"):
        $ _sc = anishade_tb.sc
        if anishade_tb.in_menu_screen():
            frame:
                style "anishade_tb_header"
                xalign 0.985
                yalign 0.025
                padding (_sc(4), _sc(4))
                if anishade_tb.is_in_game_menu():
                    textbutton ("Textbox Editor (" + anishade_tb.current_hotkey_label() + ")"):
                        style "anishade_tb_btn"
                        text_style "anishade_tb_btn_text"
                        action [Function(anishade_tb.request_open_after_menu), Return()]
                else:
                    textbutton ("Textbox Editor (" + anishade_tb.current_hotkey_label() + ")"):
                        style "anishade_tb_btn"
                        text_style "anishade_tb_btn_text"
                        action Function(anishade_tb.open_editor)
        elif anishade_tb.get_opt("show_corner_btn"):
            textbutton "Aa":
                style "anishade_tb_btn"
                text_style "anishade_tb_btn_text"
                xalign 0.99
                yalign 0.015
                action Function(anishade_tb.open_editor)

"""RPG Maker MV/MZ tooling for Migaki.

Linux-native port of AniShade's RPG Maker plugin manager and NW.js
``package.json`` compatibility fixer.  Everything here is pure Python: there
are no Win32 calls, no ``i18n`` lookups and no network access.

The module provides three managed ES5 plugins (``Migaki_HideTextbox``,
``Migaki_NoAltSkip`` and ``Migaki_SaveSlots100``), a JS-aware ``plugins.js``
scanner/patcher, safe backups + SHA-256 manifests, and a set of high-level
JSON-serialisable helpers used by the GUI and CLI.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import stat
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from . import paths, store as _store
from .library import slugify

# ---------------------------------------------------------------------------
# Plugin metadata
# ---------------------------------------------------------------------------

HIDE_TEXTBOX = "hide_textbox"
NO_ALT_SKIP = "no_alt_skip"
SAVE_SLOTS_100 = "save_slots_100"
LIVE_EDITOR = "live_editor"

PLUGIN_NAME = "Migaki_HideTextbox"
PLUGIN_DESCRIPTION = "Migaki: Hide/show the message textbox with the H key."

NO_ALT_SKIP_NAME = "Migaki_NoAltSkip"
NO_ALT_SKIP_DESCRIPTION = "Migaki: Prevent Alt / Alt+Tab / Alt+Enter from skipping message text."

SAVE_SLOTS_100_NAME = "Migaki_SaveSlots100"
SAVE_SLOTS_100_DESCRIPTION = "Migaki: Expand the save menu to 100 manual save slots."

LIVE_EDITOR_NAME = "Migaki_LiveEditor"
LIVE_EDITOR_DESCRIPTION = "Migaki: Real-time Live Editor & Trainer (ws://127.0.0.1:6678 + F7 overlay)."
LIVE_EDITOR_SOURCE_PATH = Path(__file__).resolve().parent / "rpgmaker_live_editor.js"
LIVE_EDITOR_SOURCE = (
    LIVE_EDITOR_SOURCE_PATH.read_text(encoding="utf-8")
    if LIVE_EDITOR_SOURCE_PATH.is_file()
    else ""
)

# Plugin names that AniShade used before the port.  We recognise them so a
# game already modded by AniShade keeps working and can be migrated cleanly.
LEGACY_PLUGIN_NAMES: dict[str, str] = {
    HIDE_TEXTBOX: "AniShade_HideTextbox",
    NO_ALT_SKIP: "AniShade_NoAltSkip",
    SAVE_SLOTS_100: "AniShade_SaveSlots100",
}
ALL_LEGACY_NAMES: tuple[str, ...] = tuple(LEGACY_PLUGIN_NAMES.values())

#: Pure ES5 JavaScript so it works on every RPG Maker MV (including NW.js
#: 0.12) and RPG Maker MZ build without transpilation.
PLUGIN_SOURCE = r"""/*:
 * @target MZ
 * @plugindesc [Migaki] Hide/show the message textbox with the H key.
 * @author Migaki
 * @help
 * Press the H key while a message textbox is open to hide it.
 * Press H again to show the textbox and resume reading.
 *
 * Compatible with RPG Maker MV and RPG Maker MZ.
 * Installed and managed automatically by Migaki.
 */

(function() {
    "use strict";

    if (window.__MigakiHideTextboxLoaded) {
        return;
    }
    window.__MigakiHideTextboxLoaded = true;

    var togglePending = false;
    var hiddenCount = 0;

    function isHideKey(event) {
        if (!event || event.repeat || event.ctrlKey || event.altKey || event.metaKey) {
            return false;
        }
        var target = event.target;
        if (target && target.tagName) {
            var tag = target.tagName.toUpperCase();
            if (tag === "INPUT" || tag === "TEXTAREA" || target.isContentEditable) {
                return false;
            }
        }
        if (typeof event.key === "string" && event.key.toLowerCase() === "h") {
            return true;
        }
        if (event.keyCode === 72 || event.which === 72) {
            return true;
        }
        if (event.code === "KeyH" && (event.key === "Process" || event.key === "Unidentified")) {
            return true;
        }
        return false;
    }

    function getActiveMessageWindow() {
        var scene = typeof SceneManager !== "undefined" ? SceneManager._scene : null;
        if (!scene) {
            return null;
        }
        if (scene._messageWindow) {
            return scene._messageWindow;
        }
        var layer = scene._windowLayer;
        if (layer && Array.isArray(layer.children)) {
            for (var i = 0; i < layer.children.length; i++) {
                if (typeof Window_Message !== "undefined" && layer.children[i] instanceof Window_Message) {
                    return layer.children[i];
                }
            }
        }
        return null;
    }

    function collectRelatedWindows(msgWin) {
        var result = [];
        function add(obj) {
            if (obj && obj !== msgWin && result.indexOf(obj) === -1) {
                result.push(obj);
            }
        }

        if (typeof msgWin.subWindows === "function") {
            var subs = msgWin.subWindows();
            if (Array.isArray(subs)) {
                for (var i = 0; i < subs.length; i++) {
                    add(subs[i]);
                }
            }
        }

        var winProps = [
            "_nameBoxWindow",
            "_nameWindow",
            "_goldWindow",
            "_choiceWindow",
            "_choiceListWindow",
            "_numberWindow",
            "_numberInputWindow",
            "_itemWindow",
            "_eventItemWindow",
            "_galvMsgBg",
            "_msgBackground",
            "_messageBackground"
        ];
        for (var j = 0; j < winProps.length; j++) {
            add(msgWin[winProps[j]]);
        }

        var scene = typeof SceneManager !== "undefined" ? SceneManager._scene : null;
        if (scene) {
            var sceneProps = [
                "_nameBoxWindow",
                "_nameWindow",
                "_choiceListWindow",
                "_numberInputWindow",
                "_eventItemWindow",
                "_goldWindow",
                "_galvMsgBg",
                "_msgBackground",
                "_messageBackground"
            ];
            for (var k = 0; k < sceneProps.length; k++) {
                add(scene[sceneProps[k]]);
            }
        }

        return result;
    }

    function isWindowOpen(win) {
        if (!win || !win.visible) {
            return false;
        }
        if (typeof win.isClosing === "function" && win.isClosing()) {
            return false;
        }
        if (typeof win.isClosed === "function") {
            return !win.isClosed();
        }
        if (typeof win.openness === "number") {
            return win.openness > 0;
        }
        return true;
    }

    function canHideMessage(msgWin) {
        if (!msgWin) {
            return false;
        }
        if (isWindowOpen(msgWin)) {
            return true;
        }
        var related = collectRelatedWindows(msgWin);
        for (var i = 0; i < related.length; i++) {
            if (isWindowOpen(related[i])) {
                return true;
            }
        }
        return false;
    }

    function hideTextbox(msgWin) {
        var saved = [];
        saved.push({
            obj: msgWin,
            visible: msgWin.visible,
            hasActive: "active" in msgWin,
            active: msgWin.active
        });
        msgWin.visible = false;

        var related = collectRelatedWindows(msgWin);
        for (var i = 0; i < related.length; i++) {
            var win = related[i];
            saved.push({
                obj: win,
                visible: win.visible,
                hasActive: "active" in win,
                active: win.active
            });
            win.visible = false;
            if ("active" in win) {
                win.active = false;
            }
        }

        msgWin._migakiHidden = true;
        msgWin._migakiSaved = saved;
        hiddenCount++;
    }

    function enforceHidden(msgWin) {
        if (!msgWin || !msgWin._migakiHidden) {
            return;
        }
        msgWin.visible = false;
        var saved = msgWin._migakiSaved;
        if (saved) {
            for (var i = 0; i < saved.length; i++) {
                var entry = saved[i];
                if (entry.obj) {
                    entry.obj.visible = false;
                    if (entry.hasActive && entry.obj !== msgWin) {
                        entry.obj.active = false;
                    }
                }
            }
        }
    }

    function showTextbox(msgWin) {
        if (!msgWin || !msgWin._migakiHidden) {
            return;
        }
        msgWin._migakiHidden = false;
        if (hiddenCount > 0) {
            hiddenCount--;
        }
        var saved = msgWin._migakiSaved || [];
        msgWin._migakiSaved = null;
        for (var i = 0; i < saved.length; i++) {
            var entry = saved[i];
            if (entry.obj) {
                entry.obj.visible = entry.visible;
                if (entry.hasActive && entry.obj !== msgWin) {
                    entry.obj.active = entry.active;
                }
            }
        }
    }

    document.addEventListener("keydown", function(event) {
        if (!isHideKey(event)) {
            return;
        }
        var msgWin = getActiveMessageWindow();
        if (!msgWin) {
            return;
        }
        if (msgWin._migakiHidden || canHideMessage(msgWin)) {
            togglePending = true;
            if (typeof event.preventDefault === "function") {
                event.preventDefault();
            }
        }
    }, true);

    if (typeof Window_Message !== "undefined") {
        var _Window_Message_update = Window_Message.prototype.update;
        Window_Message.prototype.update = function() {
            if (this._migakiHidden) {
                if (togglePending) {
                    togglePending = false;
                    showTextbox(this);
                    return;
                }
                if (
                    typeof $gameMessage !== "undefined" &&
                    $gameMessage &&
                    !$gameMessage.isBusy() &&
                    typeof this.isClosed === "function" &&
                    this.isClosed()
                ) {
                    showTextbox(this);
                    _Window_Message_update.call(this);
                    return;
                }
                enforceHidden(this);
                return;
            }

            if (togglePending) {
                togglePending = false;
                if (canHideMessage(this)) {
                    hideTextbox(this);
                    return;
                }
            }

            _Window_Message_update.call(this);
        };

        if (typeof Window_Message.prototype.isTriggered === "function") {
            var _Window_Message_isTriggered = Window_Message.prototype.isTriggered;
            Window_Message.prototype.isTriggered = function() {
                if (this._migakiHidden) {
                    return false;
                }
                return _Window_Message_isTriggered.call(this);
            };
        }

        if (typeof Window_Message.prototype.terminateMessage === "function") {
            var _Window_Message_terminateMessage = Window_Message.prototype.terminateMessage;
            Window_Message.prototype.terminateMessage = function() {
                if (this._migakiHidden) {
                    showTextbox(this);
                }
                _Window_Message_terminateMessage.call(this);
            };
        }
    }

    if (typeof Scene_Base !== "undefined") {
        var _Scene_Base_update = Scene_Base.prototype.update;
        Scene_Base.prototype.update = function() {
            _Scene_Base_update.call(this);
            if (!hiddenCount && !togglePending) {
                return;
            }
            var msgWin = getActiveMessageWindow();
            if (msgWin && msgWin._migakiHidden) {
                enforceHidden(msgWin);
            }
            togglePending = false;
        };
    }
})();
"""

#: Pure ES5 plugin that unbinds Alt from RPG Maker's Input system so Alt /
#: Alt+Tab / Alt+Enter never skip dialogue text (while keeping Ctrl
#: text-skipping intact).
NO_ALT_SKIP_SOURCE = r"""/*:
 * @target MZ
 * @plugindesc [Migaki] Prevent the Alt key (and Alt+Tab / Alt+Enter) from skipping dialogue text.
 * @author Migaki
 * @help
 * In RPG Maker MV and MZ, the Alt key (keyCode 18) is mapped to "control"
 * alongside Ctrl, which causes Alt+Tab and Alt+Enter to skip dialogue text.
 * This plugin unbinds Alt from RPG Maker's Input system and clears stuck
 * keys on window blur while keeping Ctrl text-skipping working normally.
 *
 * Compatible with RPG Maker MV and RPG Maker MZ.
 * Installed and managed automatically by Migaki.
 */

(function() {
    "use strict";

    if (window.__MigakiNoAltSkipLoaded) {
        return;
    }
    window.__MigakiNoAltSkipLoaded = true;

    var altHeld = false;
    var ctrlHeld = false;

    function isAltEvent(event) {
        if (!event) {
            return false;
        }
        return (
            event.keyCode === 18 ||
            event.which === 18 ||
            event.key === "Alt" ||
            event.code === "AltLeft" ||
            event.code === "AltRight"
        );
    }

    function isCtrlEvent(event) {
        if (!event) {
            return false;
        }
        return (
            event.keyCode === 17 ||
            event.which === 17 ||
            event.key === "Control" ||
            event.code === "ControlLeft" ||
            event.code === "ControlRight"
        );
    }

    function unbindAltKeyMapper() {
        if (typeof Input !== "undefined" && Input && Input.keyMapper) {
            if (18 in Input.keyMapper) {
                delete Input.keyMapper[18];
            }
            if ("18" in Input.keyMapper) {
                delete Input.keyMapper["18"];
            }
        }
    }

    function resetModifierState() {
        altHeld = false;
        ctrlHeld = false;
        if (typeof Input !== "undefined" && Input && typeof Input.clear === "function") {
            Input.clear();
        }
    }

    unbindAltKeyMapper();

    window.addEventListener("keydown", function(event) {
        if (isAltEvent(event) || (event && event.altKey)) {
            altHeld = true;
        } else if (event && !event.altKey) {
            altHeld = false;
        }
        if (isCtrlEvent(event) || (event && event.ctrlKey)) {
            ctrlHeld = true;
        } else if (event && !event.ctrlKey) {
            ctrlHeld = false;
        }
    }, true);

    window.addEventListener("keyup", function(event) {
        if (isAltEvent(event)) {
            altHeld = false;
        }
        if (isCtrlEvent(event)) {
            ctrlHeld = false;
        }
    }, true);

    window.addEventListener("blur", resetModifierState);
    if (typeof document !== "undefined" && document.addEventListener) {
        document.addEventListener("visibilitychange", function() {
            if (document.hidden) {
                resetModifierState();
            }
        });
    }

    if (typeof Input !== "undefined" && Input) {
        if (typeof Input._onKeyDown === "function") {
            var _Input_onKeyDown = Input._onKeyDown;
            Input._onKeyDown = function(event) {
                if (isAltEvent(event) || (event && event.altKey)) {
                    return;
                }
                _Input_onKeyDown.call(this, event);
            };
        }

        if (typeof Input._onKeyUp === "function") {
            var _Input_onKeyUp = Input._onKeyUp;
            Input._onKeyUp = function(event) {
                if (isAltEvent(event)) {
                    return;
                }
                _Input_onKeyUp.call(this, event);
            };
        }

        var blockedDuringAlt = ["control", "skip", "ok", "tab"];
        function shouldBlockAction(keyName) {
            if (!altHeld || ctrlHeld) {
                return false;
            }
            return blockedDuringAlt.indexOf(keyName) !== -1;
        }

        ["isPressed", "isTriggered", "isRepeated", "isLongPressed"].forEach(function(fnName) {
            if (typeof Input[fnName] === "function") {
                var original = Input[fnName];
                Input[fnName] = function(keyName) {
                    if (shouldBlockAction(keyName)) {
                        return false;
                    }
                    return original.call(this, keyName);
                };
            }
        });
    }

    if (typeof Scene_Boot !== "undefined" && Scene_Boot.prototype && typeof Scene_Boot.prototype.start === "function") {
        var _Scene_Boot_start = Scene_Boot.prototype.start;
        Scene_Boot.prototype.start = function() {
            unbindAltKeyMapper();
            _Scene_Boot_start.call(this);
        };
    }

    if (typeof Window_Message !== "undefined" && Window_Message.prototype) {
        if (typeof Window_Message.prototype.isTriggered === "function") {
            var _Window_Message_isTriggered = Window_Message.prototype.isTriggered;
            Window_Message.prototype.isTriggered = function() {
                if (altHeld && !ctrlHeld) {
                    return false;
                }
                return _Window_Message_isTriggered.call(this);
            };
        }
        if (typeof Window_Message.prototype.updateShowFast === "function") {
            var _Window_Message_updateShowFast = Window_Message.prototype.updateShowFast;
            Window_Message.prototype.updateShowFast = function() {
                if (altHeld && !ctrlHeld) {
                    return;
                }
                _Window_Message_updateShowFast.call(this);
            };
        }
    }
})();
"""

#: Pure ES5 plugin that expands RPG Maker MV and MZ save screens to 100 manual
#: save slots (101 total on MZ so Autosave slot 0 + manual slots 1..100 fit).
SAVE_SLOTS_100_SOURCE = r"""/*:
 * @target MZ
 * @plugindesc [Migaki] Expand save slots to 100 manual slots (MV and MZ).
 * @author Migaki
 * @help
 * Expands the maximum number of save slots to 100 manual slots
 * (100 in RPG Maker MV; Autosave + 100 manual slots in RPG Maker MZ).
 * Never shrinks the limit if the game already allows more than 100 slots.
 *
 * Compatible with RPG Maker MV and RPG Maker MZ.
 * Installed and managed automatically by Migaki.
 */

(function() {
    "use strict";

    if (window.__MigakiSaveSlots100Loaded) {
        return;
    }
    window.__MigakiSaveSlots100Loaded = true;

    var MANUAL_SLOTS = 100;

    function isMzEngine() {
        if (typeof Utils !== "undefined" && Utils && Utils.RPGMAKER_NAME === "MZ") {
            return true;
        }
        if (
            typeof Window_SavefileList !== "undefined" &&
            Window_SavefileList.prototype &&
            typeof Window_SavefileList.prototype.indexToSavefileId === "function"
        ) {
            return true;
        }
        return false;
    }

    var targetMaxFiles = isMzEngine() ? MANUAL_SLOTS + 1 : MANUAL_SLOTS;

    if (typeof DataManager !== "undefined" && DataManager) {
        var _DataManager_maxSavefiles = DataManager.maxSavefiles;
        DataManager.maxSavefiles = function() {
            var base = typeof _DataManager_maxSavefiles === "function"
                ? Number(_DataManager_maxSavefiles.call(this)) || 0
                : 0;
            return Math.max(base, targetMaxFiles);
        };
    }

    if (typeof Window_SavefileList !== "undefined" && Window_SavefileList.prototype) {
        var _Window_SavefileList_maxItems = Window_SavefileList.prototype.maxItems;
        Window_SavefileList.prototype.maxItems = function() {
            var base = typeof _Window_SavefileList_maxItems === "function"
                ? Number(_Window_SavefileList_maxItems.call(this)) || 0
                : 0;
            var minimum = isMzEngine()
                ? (this._autosave ? MANUAL_SLOTS + 1 : MANUAL_SLOTS)
                : MANUAL_SLOTS;
            return Math.max(base, minimum);
        };
    }

    // Defensive guard for RPG Maker MZ: legacy MV save-slot plugins (such as
    // CustomizeMaxSaveFile.js) set `DataManager._globalInfo = null` inside
    // `saveGlobalInfo`, which crashes MZ after saving when anything calls
    // `DataManager.isAnySavefileExists()` (`this._globalInfo.some(...)`).
    if (isMzEngine() && typeof DataManager !== "undefined" && DataManager) {
        if (typeof DataManager.saveGlobalInfo === "function") {
            var _DataManager_saveGlobalInfo = DataManager.saveGlobalInfo;
            DataManager.saveGlobalInfo = function() {
                var prevInfo = Array.isArray(this._globalInfo) ? this._globalInfo : null;
                var result = _DataManager_saveGlobalInfo.apply(this, arguments);
                if (prevInfo && !Array.isArray(this._globalInfo)) {
                    this._globalInfo = prevInfo;
                }
                return result;
            };
        }
        if (typeof DataManager.isAnySavefileExists === "function") {
            var _DataManager_isAnySavefileExists = DataManager.isAnySavefileExists;
            DataManager.isAnySavefileExists = function() {
                if (!Array.isArray(this._globalInfo)) {
                    return false;
                }
                return _DataManager_isAnySavefileExists.apply(this, arguments);
            };
        }
    }
})();
"""


@dataclass(frozen=True)
class PluginSpec:
    key: str
    name: str
    description: str
    source: str

    @property
    def filename(self) -> str:
        return f"{self.name}.js"


PLUGINS: dict[str, PluginSpec] = {
    HIDE_TEXTBOX: PluginSpec(
        key=HIDE_TEXTBOX,
        name=PLUGIN_NAME,
        description=PLUGIN_DESCRIPTION,
        source=PLUGIN_SOURCE,
    ),
    NO_ALT_SKIP: PluginSpec(
        key=NO_ALT_SKIP,
        name=NO_ALT_SKIP_NAME,
        description=NO_ALT_SKIP_DESCRIPTION,
        source=NO_ALT_SKIP_SOURCE,
    ),
    SAVE_SLOTS_100: PluginSpec(
        key=SAVE_SLOTS_100,
        name=SAVE_SLOTS_100_NAME,
        description=SAVE_SLOTS_100_DESCRIPTION,
        source=SAVE_SLOTS_100_SOURCE,
    ),
    LIVE_EDITOR: PluginSpec(
        key=LIVE_EDITOR,
        name=LIVE_EDITOR_NAME,
        description=LIVE_EDITOR_DESCRIPTION,
        source=LIVE_EDITOR_SOURCE,
    ),
}
ALL_MANAGED_NAMES: tuple[str, ...] = tuple(spec.name for spec in PLUGINS.values())

#: Engine keys understood by the original AniShade plugin registry.
SUPPORTED_ENGINES = ("rpgmaker_mv",)

PLUGIN_LABELS: dict[str, str] = {
    HIDE_TEXTBOX: "Hide message textbox (H)",
    NO_ALT_SKIP: "Stop Alt from skipping dialogue",
    SAVE_SLOTS_100: "100 manual save slots",
    LIVE_EDITOR: "Live Editor & Trainer (F7)",
}


# ---------------------------------------------------------------------------
# Small filesystem helpers
# ---------------------------------------------------------------------------

def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _atomic_write(path: str | Path, data: bytes) -> None:
    """Write ``data`` atomically using a temp file in the same directory."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=target.name + ".", suffix=".migaki.tmp", dir=str(target.parent)
    )
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp_name, target)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _rel(path: str | Path, base: str | Path) -> str:
    try:
        return Path(path).relative_to(Path(base)).as_posix()
    except ValueError:
        return str(path)


def _game_key(game_dir: str | Path, game_id: str = "") -> str:
    if game_id:
        return slugify(str(game_id))
    return slugify(Path(game_dir).name)


def _backups_root(backup_dir: str | Path | None = None) -> Path:
    return Path(backup_dir) if backup_dir else Path(paths.BACKUPS_DIR)


def _backup_file(
    source: str | Path,
    root: Path,
    slug: str,
    filename: str | None = None,
) -> str:
    """Copy ``source`` to ``root/<slug>/<filename>.bak`` once, returning its path."""
    src = Path(source)
    if not src.is_file():
        return ""
    dest_dir = root / slug
    dest = dest_dir / ((filename or src.name) + ".bak")
    if dest.is_file():
        return str(dest)
    dest_dir.mkdir(parents=True, exist_ok=True)
    _atomic_write(dest, src.read_bytes())
    return str(dest)


def _state_path(state_path: str | Path | None) -> Path:
    return Path(state_path) if state_path else Path(paths.TOOLS_STATE_JSON)


def _load_state(state_path: str | Path | None) -> dict:
    try:
        with open(_state_path(state_path), encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        pass
    return {}


def _save_state(state_path: str | Path | None, data: dict) -> None:
    path = _state_path(state_path)
    _store.save_json(str(path), data, backup=True)


def _mutate_state(state_path: str | Path | None, mutator) -> dict:
    path = str(_state_path(state_path))

    def _apply(data):
        _store.require_object(data, path)
        mutator(data)

    return _store.mutate_json(path, _apply, {}, backup=True)


def _state_game(state: dict, slug: str) -> dict:
    namespace = state.get("rpgmaker")
    if not isinstance(namespace, dict):
        namespace = state["rpgmaker"] = {}
    game = namespace.get(slug)
    if not isinstance(game, dict):
        game = namespace[slug] = {}
    return game


# ---------------------------------------------------------------------------
# plugins.js encoding handling
# ---------------------------------------------------------------------------

def _decode_plugins(raw: bytes) -> tuple[str, str, bool]:
    """Decode ``plugins.js`` preserving UTF-8 BOM / cp932 (Shift-JIS)."""
    has_bom = raw.startswith(b"\xef\xbb\xbf")
    try:
        return raw.decode("utf-8-sig"), "utf-8", has_bom
    except UnicodeDecodeError:
        return raw.decode("cp932"), "cp932", False


def _encode_plugins(text: str, encoding: str, has_bom: bool) -> bytes:
    prefix = b"\xef\xbb\xbf" if has_bom and encoding == "utf-8" else b""
    return prefix + text.encode(encoding)


def _read_plugins_text(path: str | Path) -> tuple[str, str, bool]:
    try:
        return _decode_plugins(Path(path).read_bytes())
    except UnicodeDecodeError:
        return Path(path).read_bytes().decode("utf-8", errors="ignore"), "utf-8", False


# ---------------------------------------------------------------------------
# plugins.js JS-aware scanner
# ---------------------------------------------------------------------------

def _is_ident(ch: str) -> bool:
    return ch.isalnum() or ch in ("_", "$")


def _skip_string(text: str, pos: int, limit: int) -> int:
    quote = text[pos]
    pos += 1
    while pos < limit:
        ch = text[pos]
        if ch == "\\":
            pos += 2
            continue
        if ch == quote:
            return pos + 1
        pos += 1
    return limit


def _skip_ws_and_comments(text: str, pos: int, limit: int) -> int:
    while pos < limit:
        ch = text[pos]
        if ch.isspace():
            pos += 1
        elif ch == "/" and pos + 1 < limit and text[pos + 1] == "/":
            newline = text.find("\n", pos + 2, limit)
            pos = limit if newline < 0 else newline + 1
        elif ch == "/" and pos + 1 < limit and text[pos + 1] == "*":
            end = text.find("*/", pos + 2, limit)
            pos = limit if end < 0 else end + 2
        else:
            break
    return pos


def _find_plugins_array(text: str) -> tuple[int, int] | None:
    """Return (open_bracket_idx, close_bracket_idx) for the ``$plugins = [...]`` array."""
    length = len(text)
    pos = 0
    open_idx = -1

    while pos < length:
        pos = _skip_ws_and_comments(text, pos, length)
        if pos >= length:
            break
        ch = text[pos]
        if ch in ('"', "'", "`"):
            pos = _skip_string(text, pos, length)
            continue
        if text.startswith("$plugins", pos):
            before_ok = pos == 0 or not _is_ident(text[pos - 1])
            after = pos + len("$plugins")
            after_ok = after >= length or not _is_ident(text[after])
            if before_ok and after_ok:
                scan = _skip_ws_and_comments(text, after, length)
                if scan < length and text[scan] == "=" and (scan + 1 >= length or text[scan + 1] != "="):
                    scan = _skip_ws_and_comments(text, scan + 1, length)
                    if scan < length and text[scan] == "[":
                        open_idx = scan
                        break
        pos += 1

    if open_idx < 0:
        return None

    depth = 0
    pos = open_idx
    while pos < length:
        ch = text[pos]
        if ch in ('"', "'", "`"):
            pos = _skip_string(text, pos, length)
            continue
        if ch == "/" and pos + 1 < length and text[pos + 1] in ("/", "*"):
            pos = _skip_ws_and_comments(text, pos, length)
            continue
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                return open_idx, pos
        pos += 1
    return None


def _scan_array_elements(text: str, open_idx: int, close_idx: int) -> list[tuple[int, int]]:
    """Return [(start, end), ...] for each top-level element inside ``$plugins``."""
    elements: list[tuple[int, int]] = []
    pos = open_idx + 1
    while pos < close_idx:
        pos = _skip_ws_and_comments(text, pos, close_idx)
        if pos >= close_idx:
            break
        if text[pos] == ",":
            pos += 1
            continue

        start = pos
        depth = 0
        last_non_ws = pos
        while pos < close_idx:
            ch = text[pos]
            if ch in ('"', "'", "`"):
                pos = _skip_string(text, pos, close_idx)
                last_non_ws = pos
                continue
            if ch == "/" and pos + 1 < close_idx and text[pos + 1] in ("/", "*"):
                pos = _skip_ws_and_comments(text, pos, close_idx)
                continue
            if ch in ("{", "[", "("):
                depth += 1
                pos += 1
                last_non_ws = pos
                continue
            if ch in ("}", "]", ")"):
                depth = max(0, depth - 1)
                pos += 1
                last_non_ws = pos
                continue
            if ch == "," and depth == 0:
                break
            if not ch.isspace():
                last_non_ws = pos + 1
            pos += 1

        if last_non_ws > start:
            elements.append((start, last_non_ws))
        if pos < close_idx and text[pos] == ",":
            pos += 1
    return elements


def _find_comma_between(text: str, start: int, end: int) -> int:
    """Return index of the first top-level comma in ``text[start:end]``, or -1."""
    pos = start
    while pos < end:
        pos = _skip_ws_and_comments(text, pos, end)
        if pos >= end:
            break
        if text[pos] == ",":
            return pos
        pos += 1
    return -1


_NAME_RE = re.compile(r'["\']?name["\']?\s*:\s*(["\'])((?:\\.|(?!\1).)*)\1')
_STATUS_RE = re.compile(r'["\']?status["\']?\s*:\s*(true|false)\b', re.I)


def _element_meta(element_text: str) -> tuple[str | None, bool]:
    try:
        parsed = json.loads(element_text)
        if isinstance(parsed, dict):
            name = parsed.get("name")
            return (str(name) if name is not None else None, bool(parsed.get("status", False)))
    except ValueError:
        pass
    name_match = _NAME_RE.search(element_text)
    if not name_match:
        return None, False
    status_match = _STATUS_RE.search(element_text)
    status = status_match.group(1).lower() == "true" if status_match else False
    return name_match.group(2), status


def _detect_newline(text: str) -> str:
    return "\r\n" if "\r\n" in text else "\n"


def _entry_json(name: str = PLUGIN_NAME, description: str = PLUGIN_DESCRIPTION) -> str:
    return json.dumps(
        {
            "name": name,
            "status": True,
            "description": description,
            "parameters": {},
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )


def _parse_plugins_status_map(text: str) -> dict[str, bool]:
    """Parse ``$plugins`` once into ``{name: enabled_bool}`` with a fast JSON path."""
    # Fast path: standard RPG Maker MV/MZ plugins.js stores a JSON array literal.
    m = re.match(
        r"^\s*(?://[^\n]*\n\s*|/\*[\s\S]*?\*/\s*)*(?:(?:var|let|const)\s+)?\$plugins\s*=\s*\[",
        text,
    )
    if m:
        bopen = m.end() - 1
        bclose = text.rfind("]")
        if bclose > bopen:
            try:
                parsed = json.loads(text[bopen:bclose + 1])
                if isinstance(parsed, list):
                    out: dict[str, bool] = {}
                    for item in parsed:
                        if isinstance(item, dict) and isinstance(item.get("name"), str):
                            name = item["name"]
                            out[name] = out.get(name, False) or bool(item.get("status"))
                    return out
            except (ValueError, TypeError):
                pass
    # Fallback: JS-aware scanner for comments, trailing commas, or extra brackets.
    span = _find_plugins_array(text)
    if span is None:
        return {}
    out = {}
    for start, end in _scan_array_elements(text, *span):
        entry_name, status = _element_meta(text[start:end])
        if entry_name:
            out[entry_name] = out.get(entry_name, False) or bool(status)
    return out


def has_plugin_entry(text: str, name: str = PLUGIN_NAME) -> bool:
    span = _find_plugins_array(text)
    if span is None:
        return False
    for start, end in _scan_array_elements(text, *span):
        entry_name, _ = _element_meta(text[start:end])
        if entry_name == name:
            return True
    return False


def is_plugin_enabled(text: str, name: str = PLUGIN_NAME) -> bool:
    span = _find_plugins_array(text)
    if span is None:
        return False
    for start, end in _scan_array_elements(text, *span):
        entry_name, status = _element_meta(text[start:end])
        if entry_name == name and status:
            return True
    return False


def register_plugin_in_text(
    text: str,
    name: str = PLUGIN_NAME,
    description: str = PLUGIN_DESCRIPTION,
) -> str:
    """Return ``plugins.js`` text with the plugin enabled (idempotent)."""
    span = _find_plugins_array(text)
    if span is None:
        raise ValueError("Could not find the $plugins array in plugins.js.")

    open_idx, close_idx = span
    elements = _scan_array_elements(text, open_idx, close_idx)
    entry = _entry_json(name, description)
    nl = _detect_newline(text)

    for start, end in elements:
        entry_name, _ = _element_meta(text[start:end])
        if entry_name == name:
            return text[:start] + entry + text[end:]

    if not elements:
        inner = text[open_idx + 1 : close_idx]
        if "\n" in inner or "\n" in text:
            return text[: open_idx + 1] + f"{nl}{entry}{nl}" + text[close_idx:]
        return text[: open_idx + 1] + entry + text[close_idx:]

    last_start, last_end = elements[-1]
    trailing_comma = _find_comma_between(text, last_end, close_idx)
    if trailing_comma >= 0:
        return text[: trailing_comma + 1] + f"{nl}{entry}" + text[trailing_comma + 1 :]
    return text[:last_end] + f",{nl}{entry}" + text[last_end:]


def unregister_plugin_in_text(text: str, name: str = PLUGIN_NAME) -> str:
    """Return ``plugins.js`` text with all entries matching ``name`` cleanly removed."""
    while True:
        span = _find_plugins_array(text)
        if span is None:
            return text
        open_idx, close_idx = span
        elements = _scan_array_elements(text, open_idx, close_idx)
        match_index = -1
        for idx, (start, end) in enumerate(elements):
            entry_name, _ = _element_meta(text[start:end])
            if entry_name == name:
                match_index = idx
                break
        if match_index < 0:
            return text

        start, end = elements[match_index]
        if len(elements) == 1:
            trailing_comma = _find_comma_between(text, end, close_idx)
            remove_end = trailing_comma + 1 if trailing_comma >= 0 else end
            before = text[open_idx + 1 : start]
            after = text[remove_end:close_idx]
            if not before.strip() and not after.strip():
                nl = _detect_newline(text)
                replacement = nl if ("\n" in before or "\n" in after) else ""
                text = text[: open_idx + 1] + replacement + text[close_idx:]
            else:
                text = text[:start] + text[remove_end:]
        elif match_index == len(elements) - 1:
            prev_end = elements[match_index - 1][1]
            comma = _find_comma_between(text, prev_end, start)
            remove_start = comma if comma >= 0 else start
            trailing_comma = _find_comma_between(text, end, close_idx)
            remove_end = trailing_comma + 1 if trailing_comma >= 0 else end
            text = text[:remove_start] + text[remove_end:]
        else:
            next_start = elements[match_index + 1][0]
            comma = _find_comma_between(text, end, next_start)
            if comma >= 0:
                between = text[comma + 1 : next_start]
                remove_end = next_start if not between.strip() else comma + 1
            else:
                remove_end = end
            text = text[:start] + text[remove_end:]


def disable_plugin_in_text(text: str, name: str) -> str:
    """Return ``plugins.js`` text with all enabled entries matching ``name`` disabled."""
    span = _find_plugins_array(text)
    if span is None:
        return text
    open_idx, close_idx = span
    elements = _scan_array_elements(text, open_idx, close_idx)
    if not elements:
        return text

    parts: list[str] = []
    cursor = 0
    for start, end in elements:
        element_text = text[start:end]
        entry_name, status = _element_meta(element_text)
        if entry_name == name and status:
            parts.append(text[cursor:start])
            try:
                parsed = json.loads(element_text)
                if isinstance(parsed, dict):
                    parsed["status"] = False
                    replaced = json.dumps(parsed, ensure_ascii=False, separators=(",", ":"))
                else:
                    replaced = _STATUS_RE.sub(
                        lambda m: m.group(0)[: -len(m.group(1))] + "false", element_text, count=1
                    )
            except ValueError:
                replaced = _STATUS_RE.sub(
                    lambda m: m.group(0)[: -len(m.group(1))] + "false", element_text, count=1
                )
            parts.append(replaced)
            cursor = end
    if cursor == 0:
        return text
    parts.append(text[cursor:])
    return "".join(parts)


_TARGET_MZ_RE = re.compile(r"@target\b[^\r\n]*\bMZ\b", re.I)
_SAVE_GLOBAL_INFO_OVERRIDE_RE = re.compile(r"\bDataManager\s*\.\s*saveGlobalInfo\s*=")
_GLOBAL_INFO_NULL_RE = re.compile(r"\b(?:this|DataManager)\s*\.\s*_globalInfo\s*=\s*null\b")
_MAX_SCAN_PLUGIN_BYTES = 2 * 1024 * 1024


def is_mz_js_dir(js_dir: str | Path) -> bool:
    """Return True when ``js_dir`` belongs to an RPG Maker MZ game."""
    js = Path(js_dir)
    return (js / "rmmz_managers.js").is_file() or (js / "rmmz_core.js").is_file()


def _is_incompatible_mv_global_info_plugin(plugin_file: str | Path) -> bool:
    """Detect legacy MV save plugins that null ``DataManager._globalInfo``."""
    path = Path(plugin_file)
    try:
        if not path.is_file() or path.stat().st_size > _MAX_SCAN_PLUGIN_BYTES:
            return False
        raw = path.read_bytes()
    except OSError:
        return False

    try:
        src = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        src = raw.decode("cp932", errors="ignore")

    if _TARGET_MZ_RE.search(src):
        return False
    return bool(_SAVE_GLOBAL_INFO_OVERRIDE_RE.search(src) and _GLOBAL_INFO_NULL_RE.search(src))


def disable_incompatible_mz_plugins(
    js_dir: str | Path,
    text: str,
) -> tuple[str, list[str]]:
    """Disable enabled MV-only plugins that null ``DataManager._globalInfo`` on MZ."""
    js = Path(js_dir)
    if not is_mz_js_dir(js):
        return text, []

    span = _find_plugins_array(text)
    if span is None:
        return text, []

    plugins_dir = js / "plugins"
    if not plugins_dir.is_dir():
        return text, []
    try:
        plugins_root = plugins_dir.resolve()
    except OSError:
        return text, []

    skip_names = set(ALL_MANAGED_NAMES) | set(ALL_LEGACY_NAMES)
    enabled_names: list[str] = []
    seen: set[str] = set()
    for start, end in _scan_array_elements(text, *span):
        entry_name, status = _element_meta(text[start:end])
        if not entry_name or not status or entry_name in skip_names or entry_name in seen:
            continue
        seen.add(entry_name)
        enabled_names.append(entry_name)

    disabled: list[str] = []
    for entry_name in enabled_names:
        try:
            candidate = (plugins_dir / f"{entry_name}.js").resolve()
        except OSError:
            continue
        if plugins_root not in candidate.parents:
            continue
        if _is_incompatible_mv_global_info_plugin(candidate):
            text = disable_plugin_in_text(text, entry_name)
            disabled.append(entry_name)

    return text, disabled


# ---------------------------------------------------------------------------
# Directory discovery
# ---------------------------------------------------------------------------

def _candidate_js_dirs(game_dir: str | Path) -> list[Path]:
    root = Path(game_dir)
    if root.is_file():
        root = root.parent
    candidates: list[Path] = []
    if root.name == "js":
        candidates.append(root)
    try:
        from . import detect as _detect
        wr = _detect.find_rpgmaker_web_root(root)
        if wr is not None:
            candidates.append(Path(wr[0]) / "js")
    except Exception:
        pass
    candidates.extend([
        root / "www" / "js",
        root / "js",
    ])
    package = root / "package.json"
    if package.is_file():
        try:
            data = json.loads(package.read_text(encoding="utf-8", errors="ignore"))
            main = str(data.get("main") or "").strip()
            if main:
                main_path = (root / main).resolve()
                resolved_root = root.resolve()
                if resolved_root in main_path.parents or main_path.parent == resolved_root:
                    candidates.append(main_path.parent / "js")
        except (OSError, ValueError, TypeError):
            pass

    unique: list[Path] = []
    seen: set[Path] = set()
    for candidate in candidates:
        try:
            key = candidate.resolve()
        except OSError:
            key = candidate
        if key not in seen:
            seen.add(key)
            unique.append(candidate)
    return unique


def find_js_dir(game_dir: str | Path) -> Path | None:
    """Locate the RPG Maker MV/MZ ``js/`` directory containing a valid ``plugins.js``."""
    for js_dir in _candidate_js_dirs(game_dir):
        plugins_js = js_dir / "plugins.js"
        if not plugins_js.is_file():
            continue
        try:
            text = plugins_js.read_text(encoding="utf-8-sig", errors="ignore")
        except OSError:
            continue
        if _find_plugins_array(text) is not None:
            return js_dir
    return None


def engine_variant(js_dir: str | Path) -> str:
    """Return ``"MZ"`` or ``"MV"`` for a discovered ``js/`` directory."""
    js = Path(js_dir)
    if (js / "rmmz_managers.js").is_file() or (js / "rmmz_core.js").is_file():
        return "MZ"
    return "MV"


# ---------------------------------------------------------------------------
# package.json compatibility fixer (ported from nwjs.py)
# ---------------------------------------------------------------------------

COMPAT_SHIM_FILE = "_migaki_nwjs_compat.js"
LEGACY_COMPAT_SHIM_FILE = "_anishade_nwjs_compat.js"

#: Preload shim injected via ``package.json`` ``inject_js_start``.  Polyfills
#: ``process.mainModule`` for older RPG Maker MV core scripts and legacy
#: plugins running on modern NW.js.
COMPAT_SHIM_SOURCE = """// Managed by Migaki: compatibility shim for RPG Maker MV/MZ on modern NW.js.
(function() {
    "use strict";
    try {
        if (typeof process !== "undefined" && !process.mainModule) {
            var path = require("path");
            var mainRel = "index.html";
            if (typeof nw !== "undefined" && nw.App && nw.App.manifest && nw.App.manifest.main) {
                mainRel = nw.App.manifest.main;
            }
            var exeDir = process.execPath ? path.dirname(process.execPath) : process.cwd();
            process.mainModule = { filename: path.resolve(exeDir, mainRel) };
        }
    } catch (_err) {
        // Ignore if Node context is unavailable.
    }
})();
"""

_OBSOLETE_JS_FLAGS = re.compile(r"^--harmony(?:[_-][a-z0-9_-]+)?$", re.I)
_INVALID_NAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_GENERIC_APP_NAMES = {
    "",
    "game",
    "game.exe",
    "nw",
    "nwjs",
    "nw.js",
    "nw.exe",
    "node-webkit",
    "application",
    "app",
    "main",
    "index",
    "www",
}


def _strip_trailing_commas(text: str) -> str:
    """Remove trailing commas before ``}`` or ``]`` outside JSON strings."""
    out: list[str] = []
    in_string = False
    escape = False
    i = 0
    length = len(text)
    while i < length:
        ch = text[i]
        if in_string:
            out.append(ch)
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue
        if ch == ",":
            j = i + 1
            while j < length and text[j] in " \t\r\n":
                j += 1
            if j < length and text[j] in "}]":
                i += 1
                continue
        out.append(ch)
        i += 1
    return "".join(out)


def _load_package_json(path: str | Path) -> tuple[dict, bool]:
    """Load package.json tolerating UTF-8 BOM and trailing commas."""
    raw = Path(path).read_bytes()
    had_bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig", errors="replace")
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            return data, had_bom
    except ValueError:
        pass
    cleaned = _strip_trailing_commas(text)
    try:
        data = json.loads(cleaned)
        if isinstance(data, dict):
            return data, True
    except ValueError as exc:
        raise ValueError(f"{Path(path).name} is not valid JSON: {exc}") from exc
    raise ValueError(f"{Path(path).name} must contain a JSON object.")


def _is_valid_package_name(name: object) -> bool:
    if not isinstance(name, str):
        return False
    stripped = name.strip()
    if not stripped or stripped.lower() in _GENERIC_APP_NAMES:
        return False
    if stripped in (".", "..") or stripped.startswith(".") or stripped.endswith("."):
        return False
    if ".." in stripped:
        return False
    if re.search(r'[<>:"\\|?*\x00-\x1f]', stripped):
        return False
    return True


def _generate_package_name(game_dir: str | Path, window_title: str = "") -> str:
    """Create a clean, deterministic, filesystem-safe NW.js ``package.json`` name."""
    root = Path(game_dir)
    candidates = [window_title, root.name]
    for candidate in candidates:
        text = (candidate or "").strip()
        if not text or text.lower() in _GENERIC_APP_NAMES:
            continue
        cleaned = _INVALID_NAME_CHARS.sub("_", text)
        cleaned = re.sub(r"\s+", "_", cleaned).strip("._ ")
        if cleaned and cleaned.lower() not in _GENERIC_APP_NAMES:
            return cleaned[:64]
    digest = hashlib.sha1(str(root.resolve()).encode("utf-8", "ignore")).hexdigest()[:8]
    return f"rpgmaker_{digest}"


def _fix_chromium_args(raw_value: object) -> tuple[str, list[str]]:
    fixes: list[str] = []
    if raw_value is None:
        args = ""
    elif isinstance(raw_value, list):
        args = " ".join(str(item).strip() for item in raw_value if str(item).strip())
        fixes.append("converted chromium-args from a list to a string")
    else:
        args = str(raw_value).strip()

    if "--autoplay-policy" not in args.lower():
        flag = "--autoplay-policy=no-user-gesture-required"
        args = f"{args} {flag}".strip() if args else flag
        fixes.append("added --autoplay-policy=no-user-gesture-required")
    return args, fixes


def _fix_js_flags(raw_value: object) -> tuple[str | None, list[str]]:
    fixes: list[str] = []
    if raw_value is None:
        return None, fixes
    if isinstance(raw_value, list):
        tokens = [str(item).strip() for item in raw_value if str(item).strip()]
    else:
        tokens = str(raw_value).split()

    kept: list[str] = []
    removed: list[str] = []
    for token in tokens:
        if _OBSOLETE_JS_FLAGS.match(token):
            removed.append(token)
        else:
            kept.append(token)

    if removed:
        fixes.append("removed obsolete V8 flag(s): " + ", ".join(removed))
    return (" ".join(kept) if kept else None), fixes


def fix_package_json_dict(
    data: dict,
    base_dir: str | Path,
    game_dir: str | Path,
    *,
    is_root: bool = True,
    forced_name: str = "",
) -> tuple[dict, list[str]]:
    """Repair common RPG Maker MV/MZ ``package.json`` issues for modern NW.js."""
    fixed = dict(data)
    base = Path(base_dir)
    root = Path(game_dir)
    fixes: list[str] = []

    window_obj = fixed.get("window")
    window_title = str(window_obj.get("title") or "").strip() if isinstance(window_obj, dict) else ""

    # 1. name (required by modern NW.js)
    current_name = fixed.get("name")
    if forced_name and not _is_valid_package_name(current_name):
        fixed["name"] = forced_name
        fixes.append(f"set package name to {forced_name}")
    elif not _is_valid_package_name(current_name):
        generated = forced_name or _generate_package_name(root, window_title)
        fixed["name"] = generated
        fixes.append(f"added missing package name ({generated})")

    # 2. main entry point
    main_val = str(fixed.get("main") or "").strip()
    if not main_val or not (base / main_val).is_file():
        candidates = ("www/index.html", "index.html") if is_root else ("index.html",)
        for candidate in candidates:
            if (base / candidate).is_file():
                fixed["main"] = candidate
                fixes.append(f"set main entry point to {candidate}")
                break

    # 3. chromium-args (autoplay policy + string type)
    if is_root or "chromium-args" in fixed:
        new_args, arg_fixes = _fix_chromium_args(fixed.get("chromium-args"))
        if new_args:
            fixed["chromium-args"] = new_args
        fixes.extend(arg_fixes)

    # 4. js-flags (strip removed legacy V8 --harmony* flags)
    if "js-flags" in fixed:
        new_js_flags, js_fixes = _fix_js_flags(fixed.get("js-flags"))
        if new_js_flags:
            fixed["js-flags"] = new_js_flags
        else:
            fixed.pop("js-flags", None)
        fixes.extend(js_fixes)

    # 5. window fields (integer dimensions & valid icon path)
    if isinstance(window_obj, dict):
        win_copy = dict(window_obj)
        for dim in ("width", "height", "min_width", "min_height", "max_width", "max_height"):
            val = win_copy.get(dim)
            if isinstance(val, str) and val.strip().isdigit():
                win_copy[dim] = int(val.strip())
                fixes.append(f"converted window {dim} to an integer")
        icon = win_copy.get("icon")
        if isinstance(icon, str) and icon.strip() and not (base / icon).is_file():
            fallback_icons = ("www/icon/icon.png", "icon/icon.png") if is_root else ("icon/icon.png",)
            replaced = False
            for candidate in fallback_icons:
                if (base / candidate).is_file():
                    win_copy["icon"] = candidate
                    fixes.append(f"repointed window icon to {candidate}")
                    replaced = True
                    break
            if not replaced:
                win_copy.pop("icon", None)
                fixes.append("removed a missing window icon path")
        fixed["window"] = win_copy

    # 6. inject_js_start for process.mainModule polyfill (root only)
    if is_root and not fixed.get("inject_js_start"):
        fixed["inject_js_start"] = COMPAT_SHIM_FILE
        fixes.append(f"enabled the {COMPAT_SHIM_FILE} compatibility shim")

    return fixed, fixes


def _load_root_package(game_dir: str | Path) -> tuple[dict, list[str], Path, Path]:
    root = Path(game_dir)
    root_pkg = root / "package.json"
    www_pkg = root / "www" / "package.json"
    fixes: list[str] = []

    if not root_pkg.is_file() and www_pkg.is_file():
        www_data, syntax_fix = _load_package_json(www_pkg)
        if syntax_fix:
            fixes.append("stripped BOM/trailing commas from www/package.json")
        root_data = dict(www_data)
        if root_data.get("main") == "index.html" and (root / "www" / "index.html").is_file():
            root_data["main"] = "www/index.html"
        if isinstance(root_data.get("window"), dict):
            win = dict(root_data["window"])
            icon = win.get("icon")
            if (
                isinstance(icon, str)
                and icon
                and not icon.startswith("www/")
                and (root / "www" / icon).is_file()
            ):
                win["icon"] = "www/" + icon
            root_data["window"] = win
        fixes.append("created package.json from www/package.json")
    elif root_pkg.is_file():
        root_data, syntax_fix = _load_package_json(root_pkg)
        if syntax_fix:
            fixes.append("stripped BOM/trailing commas from package.json")
    else:
        root_data = {}
        fixes.append("created a default package.json")
    return root_data, fixes, root_pkg, www_pkg


def ensure_root_package_json(game_dir: str | Path) -> dict:
    """Create the root ``package.json`` that ``rpgmaker-linux`` sniffs for MV/MZ.

    Every game is launched from the wrapper's shared NW.js manifest
    (``packagefiles/package.json``), so a game's manifest contents are not used
    by the launch path; the wrapper only checks that the file exists. Repacks
    sometimes ship only ``www/package.json`` (or none), so create a minimal
    root manifest. Nested web roots (e.g. ``Files/index.html``) use direct
    NW.js staging and are never modified. Existing files are never modified.
    """
    root = Path(game_dir)
    root_pkg = root / "package.json"
    if not root.is_dir():
        return {"ok": False, "created": False, "message": "Game folder does not exist."}
    if root_pkg.is_file():
        return {"ok": True, "created": False, "path": str(root_pkg)}

    from . import detect as _detect
    wr = _detect.find_rpgmaker_web_root(root)
    if wr is not None and wr[2] == "nested":
        return {
            "ok": True,
            "created": False,
            "nested": True,
            "message": "Nested RPG Maker web root uses direct NW.js staging.",
        }

    if (root / "www" / "index.html").is_file():
        main = "www/index.html"
    elif (root / "index.html").is_file():
        main = "index.html"
    else:
        return {"ok": False, "created": False, "message": "No RPG Maker MV/MZ layout detected."}

    data = {"name": _generate_package_name(root), "main": main}
    _atomic_write(root_pkg, (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    return {"ok": True, "created": True, "path": str(root_pkg), "main": main}


def inspect_package_json(game_dir: str | Path) -> list[str]:
    """Return a list of human-readable ``package.json`` issues (no writes)."""
    root = Path(game_dir)
    if not root.is_dir():
        return ["game folder does not exist"]
    try:
        data, init_fixes, _root_pkg, www_pkg = _load_root_package(root)
    except (OSError, ValueError) as exc:
        return [f"package.json could not be read: {exc}"]

    fixed, fixes = fix_package_json_dict(data, root, root, is_root=True)
    issues = list(init_fixes) + list(fixes)

    inject = str(fixed.get("inject_js_start") or "")
    if inject in (COMPAT_SHIM_FILE, LEGACY_COMPAT_SHIM_FILE) and not (root / inject).is_file():
        issues.append(f"compatibility shim {inject} is missing")

    if www_pkg.is_file():
        try:
            www_data, www_syntax = _load_package_json(www_pkg)
            _www_fixed, www_fixes = fix_package_json_dict(
                www_data,
                www_pkg.parent,
                root,
                is_root=False,
                forced_name=str(fixed.get("name") or ""),
            )
            if www_syntax:
                issues.append("www/package.json: stripped BOM/trailing commas")
            issues.extend(f"www/package.json: {message}" for message in www_fixes)
        except (OSError, ValueError) as exc:
            issues.append(f"www/package.json could not be read: {exc}")

    return issues


def fix_package_json(
    game_dir: str | Path,
    backup_dir: str | Path | None = None,
    game_id: str = "",
) -> dict:
    """Repair the root (and ``www/``) ``package.json`` and write the compat shim."""
    root = Path(game_dir)
    if not root.is_dir():
        return {
            "ok": False,
            "fixes": [],
            "touched": [],
            "message": "Game folder does not exist.",
        }

    slug = _game_key(root, game_id)
    backups = _backups_root(backup_dir)
    root_pkg = root / "package.json"
    www_pkg = root / "www" / "package.json"
    if backup_dir:
        if root_pkg.is_file():
            _backup_file(root_pkg, backups, slug, "package.json")
        if www_pkg.is_file():
            _backup_file(www_pkg, backups, slug, "www_package.json")

    try:
        data, init_fixes, root_pkg, www_pkg = _load_root_package(root)
    except (OSError, ValueError) as exc:
        return {
            "ok": False,
            "fixes": [],
            "touched": [],
            "message": f"package.json could not be read: {exc}",
        }

    fixed, fixes = fix_package_json_dict(data, root, root, is_root=True)
    fixes = init_fixes + fixes
    touched: list[str] = []

    inject = str(fixed.get("inject_js_start") or "")
    if inject in (COMPAT_SHIM_FILE, LEGACY_COMPAT_SHIM_FILE):
        shim_path = root / inject
        if not shim_path.is_file():
            _atomic_write(shim_path, COMPAT_SHIM_SOURCE.encode("utf-8"))
            touched.append(inject)

    _atomic_write(
        root_pkg,
        (json.dumps(fixed, indent=2, ensure_ascii=False) + "\n").encode("utf-8"),
    )
    touched.append("package.json")

    if www_pkg.is_file():
        try:
            www_data, www_syntax = _load_package_json(www_pkg)
            fixed_www, www_fixes = fix_package_json_dict(
                www_data,
                www_pkg.parent,
                root,
                is_root=False,
                forced_name=str(fixed.get("name") or ""),
            )
            if www_fixes or www_syntax:
                _atomic_write(
                    www_pkg,
                    (json.dumps(fixed_www, indent=2, ensure_ascii=False) + "\n").encode("utf-8"),
                )
                touched.append("www/package.json")
                if www_syntax:
                    fixes.append("www/package.json: stripped BOM/trailing commas")
                fixes.extend(f"www/package.json: {message}" for message in www_fixes)
        except (OSError, ValueError):
            pass

    message = (
        f"Applied {len(fixes)} package.json fix(es)."
        if fixes
        else "No package.json fixes were needed."
    )
    return {"ok": True, "fixes": fixes, "touched": touched, "message": message}


# ---------------------------------------------------------------------------
# Install / uninstall
# ---------------------------------------------------------------------------

def _plugin_is_active(js_dir: str | Path, plugin_key: str) -> bool:
    spec = PLUGINS[plugin_key]
    try:
        text, _encoding, _bom = _read_plugins_text(Path(js_dir) / "plugins.js")
    except OSError:
        return False
    legacy_name = LEGACY_PLUGIN_NAMES.get(plugin_key, "")
    return is_plugin_enabled(text, spec.name) or (
        bool(legacy_name) and is_plugin_enabled(text, legacy_name)
    )


def is_supported_engine(engine_key: str) -> bool:
    return engine_key in SUPPORTED_ENGINES


def is_plugin_active(
    game_dir: str | Path,
    plugin_key: str = HIDE_TEXTBOX,
) -> bool:
    """True when a managed (or migrated AniShade) plugin is enabled in plugins.js."""
    if plugin_key not in PLUGINS:
        return False
    js_dir = find_js_dir(game_dir)
    if js_dir is None:
        return False
    return _plugin_is_active(js_dir, plugin_key)


def inspect_plugin(game_dir: str | Path, plugin_meta: dict) -> tuple[bool, list[str]]:
    """Verify an installed managed plugin file and its plugins.js registration."""
    problems: list[str] = []
    plugin_name = str((plugin_meta or {}).get("name") or PLUGIN_NAME)
    plugin_rel = str((plugin_meta or {}).get("plugin_path") or "")
    file_ok = bool(plugin_rel) and (Path(game_dir) / plugin_rel).is_file()
    if not file_ok:
        problems.append(f"{plugin_name}.js is missing.")

    reg_ok = False
    js_dir = find_js_dir(game_dir)
    if js_dir is not None:
        try:
            text, _encoding, _bom = _read_plugins_text(js_dir / "plugins.js")
            reg_ok = is_plugin_enabled(text, plugin_name)
        except OSError:
            reg_ok = False
    if not reg_ok:
        problems.append(f"{plugin_name} is not enabled in plugins.js.")

    return file_ok and reg_ok, problems


def _read_secure_token(path: str) -> str:
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                     | getattr(os, "O_CLOEXEC", 0))
    except OSError:
        return ""
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid():
            return ""
        if st.st_mode & 0o077:
            try:
                os.fchmod(fd, 0o600)
            except OSError:
                return ""
        raw = b""
        while len(raw) < 4096:
            chunk = os.read(fd, 512)
            if not chunk:
                break
            raw += chunk
        return raw.decode("utf-8", "replace").strip()
    except OSError:
        return ""
    finally:
        os.close(fd)


def _write_secure_token(path: str, token: str) -> None:
    parent = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{os.path.basename(path)}.",
                               suffix=".tmp", dir=parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            fd = -1
            f.write(token)
        os.replace(tmp, path)
    except BaseException:
        if fd >= 0:
            os.close(fd)
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _live_editor_token():
    """Shared local token for the Live Editor WebSocket (:6678)."""
    env = os.environ.get("MIGAKI_LIVE_EDITOR_TOKEN", "")
    if env:
        return env
    path = os.environ.get(
        "MIGAKI_LIVE_EDITOR_TOKEN_FILE",
        os.path.join(paths.CACHE_DIR, "live-editor.token"),
    )
    tok = _read_secure_token(path)
    if tok:
        return tok
    tok = secrets.token_hex(24)
    try:
        _write_secure_token(path, tok)
    except OSError:
        pass
    return tok


def _expected_plugin_bytes(plugin_key: str, *, include_user_lang: bool = True) -> bytes:
    spec = PLUGINS[plugin_key]
    plugin_source = spec.source
    if plugin_key == LIVE_EDITOR:
        plugin_source = plugin_source.replace(
            "__MIGAKI_LIVE_EDITOR_TOKEN__", _live_editor_token()
        )
    if plugin_key == LIVE_EDITOR and include_user_lang:
        try:
            cfg_data = _store.load_config()
            lang = str(cfg_data.get("language") or "en").strip()
            if lang in ("pt-BR", "pt"):
                plugin_source = plugin_source.replace(
                    'var DEFAULT_LANG = "en";', 'var DEFAULT_LANG = "pt-BR";', 1
                )
        except Exception:
            pass
    return plugin_source.encode("utf-8")


def _looks_like_migaki_plugin(path: Path) -> bool:
    try:
        head = path.read_bytes()[:4096].decode("utf-8", errors="ignore")
    except OSError:
        return False
    return (
        "Installed and managed automatically by Migaki." in head
        or "@author Migaki" in head
    )


def sync_installed_plugins(
    game_dir: str | Path,
    game_id: str = "",
    state_path: str | Path | None = None,
    backup_dir: str | Path | None = None,
    *,
    js_dir: Path | None = None,
    plugins_text: str | None = None,
    include_user_lang: bool | None = None,
) -> list[str]:
    """Refresh any enabled Migaki-managed plugins whose on-disk copy is outdated.

    Only touches plugins already enabled in ``plugins.js`` and owned by Migaki
    (matching the recorded manifest SHA-256 or carrying Migaki's plugin header).
    Returns the list of plugin keys that were updated.
    """
    root = Path(game_dir)
    if js_dir is None:
        js_dir = find_js_dir(root)
    if js_dir is None:
        return []

    plugins_js = js_dir / "plugins.js"
    if plugins_text is None:
        try:
            text, _encoding, _bom = _read_plugins_text(plugins_js)
        except OSError:
            return []
    else:
        text = plugins_text

    status_map = _parse_plugins_status_map(text)
    if not any(status_map.get(spec.name, False) for spec in PLUGINS.values()):
        return []

    _store.ensure_object_state(str(_state_path(state_path)))
    state = _load_state(state_path)
    slug = _game_key(root, game_id)
    rpg_map = state.get("rpgmaker") if isinstance(state.get("rpgmaker"), dict) else {}
    existing_game_state = rpg_map.get(slug) if isinstance(rpg_map, dict) else None
    existing_plugins = (
        existing_game_state.get("plugins")
        if isinstance(existing_game_state, dict) and isinstance(existing_game_state.get("plugins"), dict)
        else {}
    )

    updated: list[str] = []
    plugin_updates: dict[str, dict] = {}
    eff_include_lang = True if include_user_lang is None else bool(include_user_lang)

    for key, spec in PLUGINS.items():
        if not status_map.get(spec.name, False):
            continue
        plugin_target = js_dir / "plugins" / spec.filename
        expected_bytes = _expected_plugin_bytes(key, include_user_lang=eff_include_lang)
        expected_sha = _sha256_bytes(expected_bytes)

        manifest = existing_plugins.get(key) if isinstance(existing_plugins.get(key), dict) else {}
        recorded_sha = str(manifest.get("plugin_sha256") or "")

        if plugin_target.is_file():
            try:
                current_sha = _sha256_file(plugin_target)
            except OSError:
                continue
            if current_sha == expected_sha:
                continue
            matches_manifest = bool(recorded_sha) and current_sha == recorded_sha
            if not matches_manifest and not _looks_like_migaki_plugin(plugin_target):
                continue
            if not matches_manifest:
                _backup_file(plugin_target, _backups_root(backup_dir), slug, spec.filename + ".old")

        try:
            _atomic_write(plugin_target, expected_bytes)
        except OSError:
            continue

        plugin_updates[key] = {
            "name": spec.name,
            "plugin_path": _rel(plugin_target, root),
            "plugin_sha256": expected_sha,
            "plugins_js_path": _rel(plugins_js, root),
        }
        updated.append(key)

    if updated:
        def _apply(st: dict) -> None:
            game_state = _state_game(st, slug)
            plugins_dict = game_state.get("plugins")
            if not isinstance(plugins_dict, dict):
                plugins_dict = game_state["plugins"] = {}
            for key, dirty in plugin_updates.items():
                entry = dict(plugins_dict.get(key)) if isinstance(plugins_dict.get(key), dict) else {}
                entry.update(dirty)
                plugins_dict[key] = entry
            game_state["game_dir"] = str(root)

        try:
            _mutate_state(state_path, _apply)
        except (_store.StoreError, OSError):
            pass
    return updated


def _install_plugin(
    game_dir: Path,
    js_dir: Path,
    plugin_key: str,
    game_state: dict,
    slug: str,
    backup_dir: str | Path | None,
    include_user_lang: bool | None = None,
) -> dict:
    spec = PLUGINS[plugin_key]
    plugins_js = js_dir / "plugins.js"
    plugin_target = js_dir / "plugins" / spec.filename
    raw = plugins_js.read_bytes()
    try:
        text, encoding, has_bom = _decode_plugins(raw)
    except UnicodeDecodeError:
        return {
            "ok": False,
            "active": _plugin_is_active(js_dir, plugin_key),
            "message": "plugins.js could not be decoded (UTF-8 or Shift-JIS expected).",
            "disabled_incompatible": [],
        }

    legacy_name = LEGACY_PLUGIN_NAMES.get(plugin_key, "")
    already_managed = is_plugin_enabled(text, spec.name) and plugin_target.is_file()

    # Game-level backup of the untouched plugins.js on the first managed install.
    any_managed = any(has_plugin_entry(text, name) for name in ALL_MANAGED_NAMES)
    if not any_managed and not game_state.get("plugins_js_backup"):
        saved = _backup_file(plugins_js, _backups_root(backup_dir), slug, "plugins.js")
        if saved:
            game_state["plugins_js_backup"] = saved
            game_state["plugins_js_original_sha256"] = _sha256_bytes(raw)

    updated = text
    if legacy_name and has_plugin_entry(updated, legacy_name):
        updated = unregister_plugin_in_text(updated, legacy_name)
    updated = register_plugin_in_text(updated, spec.name, spec.description)
    updated, disabled_incompatible = disable_incompatible_mz_plugins(js_dir, updated)

    eff_include_lang = True if include_user_lang is None else bool(include_user_lang)
    plugin_bytes = _expected_plugin_bytes(plugin_key, include_user_lang=eff_include_lang)
    _atomic_write(plugin_target, plugin_bytes)

    updated_bytes = _encode_plugins(updated, encoding, has_bom)
    if updated != text:
        _atomic_write(plugins_js, updated_bytes)
    elif not plugins_js.is_file():
        _atomic_write(plugins_js, updated_bytes)

    # Remove the equivalent AniShade plugin file, keeping a backup.
    if legacy_name:
        legacy_file = js_dir / "plugins" / f"{legacy_name}.js"
        if legacy_file.is_file():
            _backup_file(legacy_file, _backups_root(backup_dir), slug, f"{legacy_name}.js")
            try:
                legacy_file.unlink()
            except OSError:
                pass

    manifest = {
        "name": spec.name,
        "plugin_path": _rel(plugin_target, game_dir),
        "plugin_sha256": _sha256_bytes(plugin_bytes),
        "plugins_js_path": _rel(plugins_js, game_dir),
        "plugins_js_sha256": _sha256_bytes(updated_bytes),
        "plugins_js_backup": str(game_state.get("plugins_js_backup") or ""),
    }
    plugins = game_state.get("plugins")
    if not isinstance(plugins, dict):
        plugins = game_state["plugins"] = {}
    plugins[plugin_key] = manifest
    game_state["game_dir"] = str(game_dir)

    if already_managed:
        message = f"{spec.name} is already enabled."
    else:
        message = f"Enabled {spec.name}."
    return {
        "ok": True,
        "active": True,
        "message": message,
        "disabled_incompatible": disabled_incompatible,
    }


def _uninstall_plugin(
    game_dir: Path,
    js_dir: Path,
    plugin_key: str,
    game_state: dict,
    slug: str,
    backup_dir: str | Path | None,
) -> dict:
    spec = PLUGINS[plugin_key]
    legacy_name = LEGACY_PLUGIN_NAMES.get(plugin_key, "")
    plugins_js = js_dir / "plugins.js"
    plugins = game_state.get("plugins") if isinstance(game_state.get("plugins"), dict) else {}
    manifest = plugins.get(plugin_key) if isinstance(plugins, dict) else {}
    if not isinstance(manifest, dict):
        manifest = {}

    if plugins_js.is_file():
        raw = plugins_js.read_bytes()
        text = None
        encoding = "utf-8"
        has_bom = False
        try:
            text, encoding, has_bom = _decode_plugins(raw)
        except UnicodeDecodeError:
            text = None

        if text is not None:
            other_managed = any(
                name != spec.name and has_plugin_entry(text, name)
                for name in ALL_MANAGED_NAMES
            )
            game_backup = str(game_state.get("plugins_js_backup") or "")
            manifest_backup = str(manifest.get("plugins_js_backup") or "")
            backup_path = game_backup or manifest_backup

            if not other_managed and backup_path and Path(backup_path).is_file():
                expected = str(manifest.get("plugins_js_sha256") or "")
                if expected and _sha256_bytes(raw) != expected:
                    # Preserve any user edits made after installation.
                    _backup_file(plugins_js, _backups_root(backup_dir), slug, "plugins.js.modified")
                restored = Path(backup_path).read_bytes()
                # The original may have contained an AniShade plugin that we
                # migrated away from; never resurrect managed/legacy entries.
                try:
                    restored_text, restored_encoding, restored_bom = _decode_plugins(restored)
                    for managed_name in (*ALL_MANAGED_NAMES, *ALL_LEGACY_NAMES):
                        restored_text = unregister_plugin_in_text(restored_text, managed_name)
                    restored = _encode_plugins(restored_text, restored_encoding, restored_bom)
                except UnicodeDecodeError:
                    pass
                _atomic_write(plugins_js, restored)
                game_state.pop("plugins_js_backup", None)
                game_state.pop("plugins_js_original_sha256", None)
            else:
                cleaned = unregister_plugin_in_text(text, spec.name)
                if legacy_name:
                    cleaned = unregister_plugin_in_text(cleaned, legacy_name)
                cleaned_bytes = _encode_plugins(cleaned, encoding, has_bom)
                if cleaned_bytes != raw:
                    _atomic_write(plugins_js, cleaned_bytes)

    filenames = [spec.filename]
    if legacy_name:
        filenames.append(f"{legacy_name}.js")
    for filename in filenames:
        candidate = js_dir / "plugins" / filename
        if not candidate.is_file():
            continue
        if filename == spec.filename:
            expected = str(manifest.get("plugin_sha256") or "")
            if expected and _sha256_file(candidate) != expected:
                _backup_file(candidate, _backups_root(backup_dir), slug, filename + ".modified")
        try:
            candidate.unlink()
        except OSError:
            pass

    if isinstance(plugins, dict):
        plugins.pop(plugin_key, None)

    return {
        "ok": True,
        "active": _plugin_is_active(js_dir, plugin_key),
        "message": f"Disabled {spec.name}.",
        "disabled_incompatible": [],
    }


# ---------------------------------------------------------------------------
# High-level API
# ---------------------------------------------------------------------------

def status(
    game_dir: str | Path,
    game_id: str = "",
    state_path: str | Path | None = None,
    *,
    js_dir: Path | None = None,
    plugins_text: str | None = None,
) -> dict:
    """Return a JSON-serialisable snapshot of RPG Maker tool state for a game."""
    root = Path(game_dir)
    if js_dir is None:
        js_dir = find_js_dir(root)
    package_issues = inspect_package_json(root)

    state = _load_state(state_path)
    slug = _game_key(root, game_id)
    game_state = state.get("rpgmaker", {}).get(slug, {}) if isinstance(state.get("rpgmaker"), dict) else {}
    if not isinstance(game_state, dict):
        game_state = {}
    package_fixed = bool(game_state.get("package", {}).get("fixed")) or not package_issues

    plugins: dict[str, dict] = {}
    if js_dir is None:
        for key, spec in PLUGINS.items():
            plugins[key] = {
                "active": False,
                "name": spec.name,
                "label": PLUGIN_LABELS[key],
                "description": spec.description,
            }
    else:
        if plugins_text is None:
            try:
                text, _encoding, _bom = _read_plugins_text(js_dir / "plugins.js")
            except OSError:
                text = ""
        else:
            text = plugins_text
        status_map = _parse_plugins_status_map(text) if text else {}
        for key, spec in PLUGINS.items():
            legacy_name = LEGACY_PLUGIN_NAMES.get(key, "")
            active = status_map.get(spec.name, False) or (
                bool(legacy_name) and status_map.get(legacy_name, False)
            )
            plugins[key] = {
                "active": active,
                "name": spec.name,
                "label": PLUGIN_LABELS[key],
                "description": spec.description,
            }

    return {
        "supported": js_dir is not None,
        "engine_variant": engine_variant(js_dir) if js_dir is not None else "",
        "js_dir": str(js_dir) if js_dir is not None else "",
        "plugins": plugins,
        "package_issues": package_issues,
        "package_fixed": package_fixed,
    }


def toggle_plugin(
    game_dir: str | Path,
    plugin_key: str,
    enabled: bool,
    game_id: str = "",
    state_path: str | Path | None = None,
    backup_dir: str | Path | None = None,
    *,
    include_user_lang: bool | None = None,
) -> dict:
    """Enable or disable one managed plugin, returning a JSON-serialisable dict."""
    root = Path(game_dir)
    if plugin_key not in PLUGINS:
        return {
            "ok": False,
            "active": False,
            "message": f"Unknown plugin: {plugin_key}",
            "disabled_incompatible": [],
        }

    js_dir = find_js_dir(root)
    if js_dir is None:
        return {
            "ok": False,
            "active": False,
            "message": "This folder does not look like an RPG Maker MV/MZ game (plugins.js not found).",
            "disabled_incompatible": [],
        }

    slug = _game_key(root, game_id)
    holder: dict = {}

    def _apply(state: dict) -> None:
        game_state = _state_game(state, slug)
        if enabled:
            holder["result"] = _install_plugin(
                root, js_dir, plugin_key, game_state, slug, backup_dir,
                include_user_lang=include_user_lang,
            )
        else:
            holder["result"] = _uninstall_plugin(root, js_dir, plugin_key, game_state, slug, backup_dir)

    _mutate_state(state_path, _apply)
    result = holder["result"]
    result["active"] = _plugin_is_active(js_dir, plugin_key)
    return result


def apply_package_fixes(
    game_dir: str | Path,
    game_id: str = "",
    backup_dir: str | Path | None = None,
    state_path: str | Path | None = None,
) -> dict:
    """Apply ``package.json`` fixes and remember that this game was repaired."""
    root = Path(game_dir)
    _store.ensure_object_state(str(_state_path(state_path)))
    backups = Path(backup_dir) if backup_dir is not None else Path(paths.BACKUPS_DIR)
    result = fix_package_json(root, backup_dir=backups, game_id=game_id)
    if result.get("ok"):
        slug = _game_key(root, game_id)

        def _apply(state: dict) -> None:
            game_state = _state_game(state, slug)
            game_state["game_dir"] = str(root)
            package = game_state.get("package")
            if not isinstance(package, dict):
                package = game_state["package"] = {}
            package["fixed"] = True
            package["fixes"] = list(result.get("fixes") or [])

        _mutate_state(state_path, _apply)
    result["package_issues"] = inspect_package_json(root)
    return result

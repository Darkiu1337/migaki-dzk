/*:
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

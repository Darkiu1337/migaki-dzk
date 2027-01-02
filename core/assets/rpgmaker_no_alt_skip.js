/*:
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

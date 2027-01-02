/*:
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

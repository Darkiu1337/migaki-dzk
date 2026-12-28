/*:
 * @target MZ
 * @plugindesc [Migaki] Real-time Live Editor & Trainer (MTool parity — WebSocket :6678 + F7 overlay).
 * @author Migaki
 * @help
 * Connects to Migaki's Live Editor on ws://127.0.0.1:6678 for real-time
 * battle controls (win/lose/escape/per-enemy), granular god mode, damage/EXP/
 * gold multipliers, hold-to-speedup, infinite items, gold/switch/variable
 * locking, party roster management, skill editing, inventory, switches,
 * variables, self switches, common events, teleport, full scene manager,
 * resource error / freeze guard, and live JS console.
 *
 * Press F7 in-game to toggle the compact in-game quick overlay.
 * Compatible with RPG Maker MV and RPG Maker MZ.
 * Installed and managed automatically by Migaki.
 */

(function() {
    "use strict";

    if (window.__MigakiLiveEditorLoaded) {
        return;
    }
    window.__MigakiLiveEditorLoaded = true;

    var WS_URL = "ws://127.0.0.1:6678";
    var WS_TOKEN = "__MIGAKI_LIVE_EDITOR_TOKEN__";
    if (WS_TOKEN && WS_TOKEN.indexOf("__MIGAKI") !== 0) {
        WS_URL += "?token=" + encodeURIComponent(WS_TOKEN);
    }
    var DEFAULT_LANG = "en";
    var currentLang = DEFAULT_LANG;
    try {
        var savedLang = window.localStorage && window.localStorage.getItem("migaki_live_lang");
        if (savedLang === "pt-BR" || savedLang === "en") {
            currentLang = savedLang;
        }
    } catch (e) {}

    var I18N = {
        en: {
            title: "Migaki Live Editor (F7)",
            gui: "● GUI",
            local: "Local",
            winBattle: "Win Battle",
            loseBattle: "Lose Battle",
            escape: "Escape Battle",
            fullHeal: "Full Heal",
            addGold: "+10k Gold",
            godMode: "God Mode",
            oneHit: "1-Hit Kill",
            autoWin: "Auto-Win",
            wallPass: "Wall Pass",
            noEnc: "No Encounters",
            infItems: "Infinite Items",
            speed: "Speed",
            forceSave: "Force Save",
            unstuck: "Unstuck",
            msgNotInBattle: "Not currently in battle.",
            msgBattleWon: "Battle won!",
            msgBattleLost: "Forced battle defeat.",
            msgEscaped: "Escaped battle.",
            msgPartyHealed: "Party fully recovered.",
            msgUnstuck: "Freeze guard & recovery applied."
        },
        "pt-BR": {
            title: "Migaki Editor ao Vivo (F7)",
            gui: "● Conectado",
            local: "Local",
            winBattle: "Vencer Batalha",
            loseBattle: "Forçar Derrota",
            escape: "Fugir da Batalha",
            fullHeal: "Curar Grupo",
            addGold: "+10k Ouro",
            godMode: "Modo Deus",
            oneHit: "1 Golpe (Kill)",
            autoWin: "Auto-Vitória",
            wallPass: "Atravessar Paredes",
            noEnc: "Sem Encontros",
            infItems: "Itens Infinitos",
            speed: "Velocidade",
            forceSave: "Forçar Salvar",
            unstuck: "Destravar",
            msgNotInBattle: "Não está em batalha no momento.",
            msgBattleWon: "Batalha vencida!",
            msgBattleLost: "Derrota em batalha forçada.",
            msgEscaped: "Fugiu da batalha.",
            msgPartyHealed: "Grupo totalmente recuperado.",
            msgUnstuck: "Destravamento aplicado."
        }
    };

    function tr(key) {
        var table = I18N[currentLang] || I18N.en;
        return table[key] || I18N.en[key] || key;
    }

    function setLang(lang) {
        currentLang = (lang === "pt-BR" || lang === "pt") ? "pt-BR" : "en";
        try {
            if (window.localStorage) window.localStorage.setItem("migaki_live_lang", currentLang);
        } catch (e) {}
        refreshOverlay();
    }

    var ws = null;
    var reconnectTimer = null;
    var reconnectDelay = 2500;
    var snapshotTimer = null;
    var speedAccum = 0;
    var autoWinPending = false;
    var speedKeyHeld = false;

    var lockedSwitches = {};
    var lockedVariables = {};
    var lockedGoldValue = null;

    var cheats = {
        godMode: false,
        lockHp: false,
        lockMp: false,
        lockTp: false,
        noDebuffs: false,
        oneHitKill: false,
        damageMult: 1,
        autoWin: false,
        noEncounter: false,
        wallPass: false,
        clickTeleport: false,
        alwaysDash: false,
        moveSpeedAdd: 0,
        gameSpeed: 1,
        holdToSpeedUp: false,
        holdSpeedKey: "Shift",
        expMult: 1,
        goldMult: 1,
        drop100: false,
        infiniteItems: false,
        lockGold: false,
        unlockEquip: false,
        unlockChoices: false,
        forceEnableSave: false,
        forceEnableMenu: false,
        forceEnableFormation: false,
        fixResourceErrors: false
    };

    // -----------------------------------------------------------------------
    // Helpers
    // -----------------------------------------------------------------------

    function safeCall(fn, fallback) {
        try {
            return fn();
        } catch (e) {
            return fallback;
        }
    }

    function engineName() {
        if (typeof Utils !== "undefined" && Utils && Utils.RPGMAKER_NAME) {
            return String(Utils.RPGMAKER_NAME);
        }
        return (typeof Window_SavefileList !== "undefined" &&
                Window_SavefileList.prototype &&
                typeof Window_SavefileList.prototype.indexToSavefileId === "function")
            ? "MZ" : "MV";
    }

    function gameReady() {
        return typeof $gameParty !== "undefined" && !!$gameParty &&
               typeof $gamePlayer !== "undefined" && !!$gamePlayer &&
               typeof $dataSystem !== "undefined" && !!$dataSystem;
    }

    function isInBattle() {
        return safeCall(function() {
            return !!(typeof $gameParty !== "undefined" && $gameParty && $gameParty.inBattle());
        }, false);
    }

    function shouldLockHp() { return !!(cheats.godMode || cheats.lockHp); }
    function shouldLockMp() { return !!(cheats.godMode || cheats.lockMp); }
    function shouldLockTp() { return !!(cheats.godMode || cheats.lockTp); }
    function shouldBlockDebuffs() { return !!(cheats.godMode || cheats.noDebuffs); }

    function currentMapName() {
        return safeCall(function() {
            var id = $gameMap ? $gameMap.mapId() : 0;
            if (!id) return "";
            if (typeof $dataMapInfos !== "undefined" && $dataMapInfos && $dataMapInfos[id] && $dataMapInfos[id].name) {
                return String($dataMapInfos[id].name);
            }
            if ($gameMap && typeof $gameMap.displayName === "function") {
                return String($gameMap.displayName() || "");
            }
            return "";
        }, "");
    }

    function serializeActor(actor) {
        return {
            id: actor.actorId(),
            name: actor.name(),
            level: actor.level,
            exp: actor.currentExp(),
            hp: actor.hp,
            mhp: actor.mhp,
            mp: actor.mp,
            mmp: actor.mmp,
            tp: actor.tp,
            mtp: typeof actor.maxTp === "function" ? actor.maxTp() : 100,
            atk: actor.atk,
            def: actor.def,
            mat: actor.mat,
            mdf: actor.mdf,
            agi: actor.agi,
            luk: actor.luk
        };
    }

    function countKeys(obj) {
        var n = 0;
        for (var k in obj) {
            if (Object.prototype.hasOwnProperty.call(obj, k)) n++;
        }
        return n;
    }

    function buildSnapshot() {
        var party = [];
        if (gameReady()) {
            safeCall(function() {
                var members = $gameParty.members();
                for (var i = 0; i < members.length; i++) {
                    if (members[i]) party.push(serializeActor(members[i]));
                }
            });
        }
        var enemies = [];
        if (isInBattle() && typeof $gameTroop !== "undefined" && $gameTroop) {
            safeCall(function() {
                var list = $gameTroop.members();
                for (var i = 0; i < list.length; i++) {
                    var en = list[i];
                    if (en) {
                        enemies.push({
                            index: i,
                            name: typeof en.name === "function" ? en.name() : ("Enemy #" + (i + 1)),
                            hp: en.hp,
                            mhp: en.mhp,
                            mp: en.mp,
                            mmp: en.mmp,
                            alive: en.isAlive()
                        });
                    }
                }
            });
        }
        var cheatsCopy = {};
        for (var k in cheats) {
            if (Object.prototype.hasOwnProperty.call(cheats, k)) {
                cheatsCopy[k] = cheats[k];
            }
        }
        cheatsCopy.lockedSwitchCount = countKeys(lockedSwitches);
        cheatsCopy.lockedVarCount = countKeys(lockedVariables);
        cheatsCopy.followersVisible = safeCall(function() {
            return !!($gamePlayer && $gamePlayer.followers && $gamePlayer.followers().isVisible());
        }, true);

        return {
            type: "snapshot",
            ready: gameReady(),
            engine: engineName(),
            gameTitle: safeCall(function() {
                return ($dataSystem && $dataSystem.gameTitle) ? String($dataSystem.gameTitle) : document.title;
            }, document.title || "RPG Maker"),
            inBattle: isInBattle(),
            gold: gameReady() ? safeCall(function() { return $gameParty.gold(); }, 0) : 0,
            mapId: (typeof $gameMap !== "undefined" && $gameMap) ? safeCall(function() { return $gameMap.mapId(); }, 0) : 0,
            mapName: currentMapName(),
            playerX: gameReady() ? safeCall(function() { return $gamePlayer.x; }, 0) : 0,
            playerY: gameReady() ? safeCall(function() { return $gamePlayer.y; }, 0) : 0,
            party: party,
            enemies: enemies,
            cheats: cheatsCopy
        };
    }

    function sendJson(obj) {
        try {
            if (ws && ws.readyState === 1) {
                ws.send(JSON.stringify(obj));
            }
        } catch (e) {}
    }

    function pushSnapshot() {
        sendJson(buildSnapshot());
        refreshOverlay();
    }

    function applyLocksAndVitals() {
        if (!gameReady()) return;
        // Locked switches
        if (typeof $gameSwitches !== "undefined" && $gameSwitches) {
            for (var sid in lockedSwitches) {
                if (Object.prototype.hasOwnProperty.call(lockedSwitches, sid)) {
                    var id = Number(sid);
                    var want = !!lockedSwitches[sid];
                    if ($gameSwitches.value(id) !== want) {
                        $gameSwitches.setValue(id, want);
                    }
                }
            }
        }
        // Locked variables
        if (typeof $gameVariables !== "undefined" && $gameVariables) {
            for (var vid in lockedVariables) {
                if (Object.prototype.hasOwnProperty.call(lockedVariables, vid)) {
                    var vId = Number(vid);
                    var wantV = lockedVariables[vid];
                    if ($gameVariables.value(vId) !== wantV) {
                        $gameVariables.setValue(vId, wantV);
                    }
                }
            }
        }
        // Locked gold
        if (cheats.lockGold && lockedGoldValue !== null) {
            var curG = $gameParty.gold();
            if (curG !== lockedGoldValue) {
                $gameParty.gainGold(lockedGoldValue - curG);
            }
        }
        // Granular HP / MP / TP lock
        if (shouldLockHp() || shouldLockMp() || shouldLockTp()) {
            var members = $gameParty.members();
            for (var i = 0; i < members.length; i++) {
                var m = members[i];
                if (!m) continue;
                if (shouldLockHp() && m.hp < m.mhp) m.setHp(m.mhp);
                if (shouldLockMp() && m.mp < m.mmp) m.setMp(m.mmp);
                if (shouldLockTp() && typeof m.maxTp === "function" && m.tp < m.maxTp()) {
                    m.setTp(m.maxTp());
                }
            }
        }
    }

    function isNegativeState(stateId) {
        if (typeof $dataStates === "undefined" || !$dataStates) return false;
        var st = $dataStates[stateId];
        if (!st) return false;
        if (stateId === 1) return true; // Death
        if (st.restriction && st.restriction > 0) return true;
        if (st.removeByDamage) return true;
        return false;
    }

    function matchesHoldKey(event) {
        if (!event) return false;
        var k = cheats.holdSpeedKey || "Shift";
        if (k === "Shift") return event.key === "Shift" || event.keyCode === 16;
        if (k === "Control") return event.key === "Control" || event.keyCode === 17;
        if (k === "Alt") return event.key === "Alt" || event.keyCode === 18;
        if (k === "Tab") return event.key === "Tab" || event.keyCode === 9;
        return event.key === k;
    }

    // -----------------------------------------------------------------------
    // RPG Maker Core Hooks (MV & MZ safe)
    // -----------------------------------------------------------------------

    function installHooks() {
        // 1. Game Speed + Hold-to-SpeedUp + Real-time Locks
        if (typeof SceneManager !== "undefined" && SceneManager && typeof SceneManager.updateScene === "function") {
            var _SM_updateScene = SceneManager.updateScene;
            SceneManager.updateScene = function() {
                safeCall(applyLocksAndVitals);
                var mult = Number(cheats.gameSpeed) || 1;
                if (cheats.holdToSpeedUp && !speedKeyHeld) {
                    mult = 1;
                }
                if (mult <= 1) {
                    speedAccum = 0;
                    _SM_updateScene.call(this);
                    return;
                }
                speedAccum += mult;
                var steps = Math.floor(speedAccum);
                speedAccum -= steps;
                if (steps < 1) steps = 1;
                if (steps > 8) steps = 8;
                for (var i = 0; i < steps; i++) {
                    _SM_updateScene.call(this);
                }
            };
        }

        // 2. Resource / Crash Freeze Guard
        if (typeof Graphics !== "undefined" && Graphics && typeof Graphics.printError === "function") {
            var _G_printError = Graphics.printError;
            Graphics.printError = function(name, message) {
                if (cheats.fixResourceErrors) {
                    try { console.warn("[Migaki LiveEditor] Suppressed error:", name, message); } catch (e) {}
                    return;
                }
                _G_printError.apply(this, arguments);
            };
        }
        if (typeof SceneManager !== "undefined" && SceneManager && typeof SceneManager.catchException === "function") {
            var _SM_catch = SceneManager.catchException;
            SceneManager.catchException = function(e) {
                if (cheats.fixResourceErrors) {
                    try { console.warn("[Migaki LiveEditor] Suppressed exception:", e); } catch (err) {}
                    return;
                }
                _SM_catch.apply(this, arguments);
            };
        }

        // 3. Granular God Mode & Equipment Unlock
        if (typeof Game_Actor !== "undefined" && Game_Actor.prototype) {
            if (typeof Game_Actor.prototype.gainHp === "function") {
                var _GA_gainHp = Game_Actor.prototype.gainHp;
                Game_Actor.prototype.gainHp = function(value) {
                    if (shouldLockHp() && value < 0) return;
                    _GA_gainHp.call(this, value);
                };
            }
            if (typeof Game_Actor.prototype.setHp === "function") {
                var _GA_setHp = Game_Actor.prototype.setHp;
                Game_Actor.prototype.setHp = function(hp) {
                    if (shouldLockHp() && hp < this.mhp) {
                        _GA_setHp.call(this, this.mhp);
                        return;
                    }
                    _GA_setHp.call(this, hp);
                };
            }
            if (typeof Game_Actor.prototype.gainMp === "function") {
                var _GA_gainMp = Game_Actor.prototype.gainMp;
                Game_Actor.prototype.gainMp = function(value) {
                    if (shouldLockMp() && value < 0) return;
                    _GA_gainMp.call(this, value);
                };
            }
            if (typeof Game_Actor.prototype.gainTp === "function") {
                var _GA_gainTp = Game_Actor.prototype.gainTp;
                Game_Actor.prototype.gainTp = function(value) {
                    if (shouldLockTp() && value < 0) return;
                    _GA_gainTp.call(this, value);
                };
            }
            if (typeof Game_Actor.prototype.addState === "function") {
                var _GA_addState = Game_Actor.prototype.addState;
                Game_Actor.prototype.addState = function(stateId) {
                    if ((shouldLockHp() || shouldBlockDebuffs()) && stateId === this.deathStateId()) {
                        return;
                    }
                    if (shouldBlockDebuffs() && isNegativeState(stateId)) {
                        return;
                    }
                    _GA_addState.call(this, stateId);
                };
            }
            if (typeof Game_Actor.prototype.isEquipChangeOk === "function") {
                var _GA_isEquipChangeOk = Game_Actor.prototype.isEquipChangeOk;
                Game_Actor.prototype.isEquipChangeOk = function(slotId) {
                    if (cheats.unlockEquip) return true;
                    return _GA_isEquipChangeOk.call(this, slotId);
                };
            }
        }

        // 4. One-Hit Kill & Damage Multiplier
        if (typeof Game_Action !== "undefined" && Game_Action.prototype && typeof Game_Action.prototype.executeDamage === "function") {
            var _GAct_executeDamage = Game_Action.prototype.executeDamage;
            Game_Action.prototype.executeDamage = function(target, value) {
                if (value > 0 && target && typeof target.isEnemy === "function" && target.isEnemy()) {
                    var subj = typeof this.subject === "function" ? this.subject() : null;
                    if (subj && typeof subj.isActor === "function" && subj.isActor()) {
                        if (cheats.oneHitKill) {
                            value = Math.max(value, target.hp || 999999, 999999);
                        } else if (Number(cheats.damageMult) > 1) {
                            value = Math.floor(value * Number(cheats.damageMult));
                        }
                    }
                }
                _GAct_executeDamage.call(this, target, value);
            };
        }

        // 5. Infinite Consumable Items
        if (typeof Game_Party !== "undefined" && Game_Party.prototype && typeof Game_Party.prototype.consumeItem === "function") {
            var _GP_consumeItem = Game_Party.prototype.consumeItem;
            Game_Party.prototype.consumeItem = function(item) {
                if (cheats.infiniteItems) return;
                _GP_consumeItem.call(this, item);
            };
        }

        // 6. EXP / Gold Multipliers + 100% Drop Rate
        if (typeof Game_Troop !== "undefined" && Game_Troop.prototype) {
            if (typeof Game_Troop.prototype.expTotal === "function") {
                var _GT_expTotal = Game_Troop.prototype.expTotal;
                Game_Troop.prototype.expTotal = function() {
                    var base = _GT_expTotal.call(this);
                    return Math.floor(base * (Number(cheats.expMult) || 1));
                };
            }
            if (typeof Game_Troop.prototype.goldTotal === "function") {
                var _GT_goldTotal = Game_Troop.prototype.goldTotal;
                Game_Troop.prototype.goldTotal = function() {
                    var base = _GT_goldTotal.call(this);
                    return Math.floor(base * (Number(cheats.goldMult) || 1));
                };
            }
        }
        if (typeof Game_Enemy !== "undefined" && Game_Enemy.prototype && typeof Game_Enemy.prototype.dropItemRate === "function") {
            var _GE_dropItemRate = Game_Enemy.prototype.dropItemRate;
            Game_Enemy.prototype.dropItemRate = function() {
                if (cheats.drop100) return 1000;
                return _GE_dropItemRate.call(this);
            };
        }

        // 7. Auto-Win Battle
        if (typeof BattleManager !== "undefined" && BattleManager && typeof BattleManager.startBattle === "function") {
            var _BM_startBattle = BattleManager.startBattle;
            BattleManager.startBattle = function() {
                _BM_startBattle.call(this);
                if (cheats.autoWin && !autoWinPending) {
                    autoWinPending = true;
                    setTimeout(function() {
                        autoWinPending = false;
                        if (cheats.autoWin && isInBattle()) {
                            doWinBattle();
                        }
                    }, 180);
                }
            };
        }

        // 8. System Permissions (Save / Menu / Formation)
        if (typeof Game_System !== "undefined" && Game_System.prototype) {
            if (typeof Game_System.prototype.isSaveEnabled === "function") {
                var _GS_save = Game_System.prototype.isSaveEnabled;
                Game_System.prototype.isSaveEnabled = function() {
                    if (cheats.forceEnableSave) return true;
                    return _GS_save.call(this);
                };
            }
            if (typeof Game_System.prototype.isMenuEnabled === "function") {
                var _GS_menu = Game_System.prototype.isMenuEnabled;
                Game_System.prototype.isMenuEnabled = function() {
                    if (cheats.forceEnableMenu) return true;
                    return _GS_menu.call(this);
                };
            }
            if (typeof Game_System.prototype.isFormationEnabled === "function") {
                var _GS_form = Game_System.prototype.isFormationEnabled;
                Game_System.prototype.isFormationEnabled = function() {
                    if (cheats.forceEnableFormation) return true;
                    return _GS_form.call(this);
                };
            }
        }

        // 9. Unlock Disabled Choices
        if (typeof Window_ChoiceList !== "undefined" && Window_ChoiceList.prototype) {
            if (typeof Window_ChoiceList.prototype.isCommandEnabled === "function") {
                var _WC_enabled = Window_ChoiceList.prototype.isCommandEnabled;
                Window_ChoiceList.prototype.isCommandEnabled = function(index) {
                    if (cheats.unlockChoices) return true;
                    return _WC_enabled.call(this, index);
                };
            }
        }

        // 10. Wall Pass, No Encounters, Always Dash, Move Speed Boost
        if (typeof Game_Player !== "undefined" && Game_Player.prototype) {
            if (typeof Game_Player.prototype.isDebugThrough === "function") {
                var _GP_isDebugThrough = Game_Player.prototype.isDebugThrough;
                Game_Player.prototype.isDebugThrough = function() {
                    if (cheats.wallPass) return true;
                    return _GP_isDebugThrough.call(this);
                };
            }
            if (typeof Game_Player.prototype.canEncounter === "function") {
                var _GP_canEncounter = Game_Player.prototype.canEncounter;
                Game_Player.prototype.canEncounter = function() {
                    if (cheats.noEncounter) return false;
                    return _GP_canEncounter.call(this);
                };
            }
            if (typeof Game_Player.prototype.isDashing === "function") {
                var _GP_isDashing = Game_Player.prototype.isDashing;
                Game_Player.prototype.isDashing = function() {
                    if (cheats.alwaysDash) return true;
                    return _GP_isDashing.call(this);
                };
            }
            if (typeof Game_Player.prototype.realMoveSpeed === "function") {
                var _GP_realMoveSpeed = Game_Player.prototype.realMoveSpeed;
                Game_Player.prototype.realMoveSpeed = function() {
                    return _GP_realMoveSpeed.call(this) + (Number(cheats.moveSpeedAdd) || 0);
                };
            }
        }

        // 11. Click to Teleport
        if (typeof Game_Temp !== "undefined" && Game_Temp.prototype && typeof Game_Temp.prototype.setDestination === "function") {
            var _GTemp_setDestination = Game_Temp.prototype.setDestination;
            Game_Temp.prototype.setDestination = function(x, y) {
                if (cheats.clickTeleport && gameReady() && !isInBattle() &&
                    typeof SceneManager !== "undefined" && SceneManager._scene instanceof Scene_Map) {
                    $gamePlayer.locate(x, y);
                    return;
                }
                _GTemp_setDestination.call(this, x, y);
            };
        }
    }

    // -----------------------------------------------------------------------
    // Battle & Party Actions
    // -----------------------------------------------------------------------

    function doWinBattle() {
        if (!isInBattle() || typeof BattleManager === "undefined") {
            return { ok: false, message: tr("msgNotInBattle") };
        }
        try {
            if (typeof $gameTroop !== "undefined" && $gameTroop) {
                var enemies = $gameTroop.aliveMembers();
                for (var i = 0; i < enemies.length; i++) {
                    var en = enemies[i];
                    if (en) {
                        en.setHp(0);
                        if (typeof en.addState === "function" && typeof en.deathStateId === "function") {
                            en.addState(en.deathStateId());
                        }
                        if (typeof en.performCollapse === "function") en.performCollapse();
                    }
                }
            }
            if (typeof BattleManager.checkBattleEnd === "function") {
                if (!BattleManager.checkBattleEnd() && typeof BattleManager.processVictory === "function") {
                    BattleManager.processVictory();
                }
            } else if (typeof BattleManager.processVictory === "function") {
                BattleManager.processVictory();
            }
            return { ok: true, message: tr("msgBattleWon") };
        } catch (e) {
            return { ok: false, message: "Win battle failed: " + String(e) };
        }
    }

    function doLoseBattle() {
        if (!isInBattle() || typeof BattleManager === "undefined") {
            return { ok: false, message: tr("msgNotInBattle") };
        }
        try {
            if (typeof BattleManager.processDefeat === "function") {
                BattleManager.processDefeat();
                return { ok: true, message: tr("msgBattleLost") };
            }
            return { ok: false, message: "processDefeat unavailable." };
        } catch (e) {
            return { ok: false, message: "Lose battle failed: " + String(e) };
        }
    }

    function doEscapeBattle() {
        if (!isInBattle() || typeof BattleManager === "undefined") {
            return { ok: false, message: tr("msgNotInBattle") };
        }
        try {
            if (typeof BattleManager.processAbort === "function") {
                BattleManager.processAbort();
            } else if (typeof BattleManager.processEscape === "function") {
                BattleManager.processEscape();
            }
            return { ok: true, message: tr("msgEscaped") };
        } catch (e) {
            return { ok: false, message: "Escape failed: " + String(e) };
        }
    }

    function doEnemies1Hp() {
        if (!isInBattle() || typeof $gameTroop === "undefined" || !$gameTroop) {
            return { ok: false, message: "Not currently in battle." };
        }
        var enemies = $gameTroop.aliveMembers();
        for (var i = 0; i < enemies.length; i++) {
            if (enemies[i]) enemies[i].setHp(1);
        }
        return { ok: true, message: "All enemies set to 1 HP." };
    }

    function doEditEnemy(p) {
        if (!isInBattle() || typeof $gameTroop === "undefined" || !$gameTroop) {
            return { ok: false, message: "Not currently in battle." };
        }
        var list = $gameTroop.members();
        var idx = Number(p.index);
        var en = (idx >= 0 && idx < list.length) ? list[idx] : null;
        if (!en) return { ok: false, message: "Enemy not found." };
        var mode = String(p.mode || "kill");
        if (mode === "kill") {
            en.setHp(0);
            if (typeof en.addState === "function" && typeof en.deathStateId === "function") {
                en.addState(en.deathStateId());
            }
            if (typeof en.performCollapse === "function") en.performCollapse();
            if (typeof BattleManager !== "undefined" && typeof BattleManager.checkBattleEnd === "function") {
                BattleManager.checkBattleEnd();
            }
            return { ok: true, message: en.name() + " defeated." };
        }
        if (mode === "hp1") {
            en.setHp(1);
            return { ok: true, message: en.name() + " set to 1 HP." };
        }
        if (mode === "heal") {
            en.recoverAll();
            return { ok: true, message: en.name() + " healed." };
        }
        if (mode === "set_hp") {
            en.setHp(Math.max(0, Math.floor(Number(p.value) || 0)));
            return { ok: true, message: en.name() + " HP updated." };
        }
        return { ok: false, message: "Unknown enemy mode." };
    }

    function doRecoverParty() {
        if (!gameReady()) return { ok: false, message: "Game not loaded yet." };
        var members = $gameParty.members();
        for (var i = 0; i < members.length; i++) {
            if (members[i]) {
                members[i].recoverAll();
                if (typeof members[i].setTp === "function" && typeof members[i].maxTp === "function") {
                    members[i].setTp(members[i].maxTp());
                }
            }
        }
        return { ok: true, message: tr("msgPartyHealed") };
    }

    // -----------------------------------------------------------------------
    // Catalog Builders
    // -----------------------------------------------------------------------

    function getCatalogInventory() {
        if (!gameReady()) return { items: [], weapons: [], armors: [] };
        function collect(db, kind) {
            var out = [];
            if (!db) return out;
            for (var i = 1; i < db.length; i++) {
                var obj = db[i];
                if (!obj || !obj.name) continue;
                out.push({
                    id: obj.id,
                    kind: kind,
                    name: String(obj.name),
                    description: String(obj.description || "").replace(/\s+/g, " ").trim(),
                    price: Number(obj.price || 0),
                    count: $gameParty.numItems(obj)
                });
            }
            return out;
        }
        return {
            items: collect(typeof $dataItems !== "undefined" ? $dataItems : null, "item"),
            weapons: collect(typeof $dataWeapons !== "undefined" ? $dataWeapons : null, "weapon"),
            armors: collect(typeof $dataArmors !== "undefined" ? $dataArmors : null, "armor")
        };
    }

    function getCatalogSwitches() {
        var out = [];
        if (typeof $dataSystem === "undefined" || !$dataSystem || typeof $gameSwitches === "undefined" || !$gameSwitches) {
            return out;
        }
        var names = $dataSystem.switches || [];
        for (var i = 1; i < names.length; i++) {
            out.push({
                id: i,
                name: String(names[i] || ""),
                value: !!$gameSwitches.value(i),
                locked: Object.prototype.hasOwnProperty.call(lockedSwitches, String(i))
            });
        }
        return out;
    }

    function getCatalogVariables() {
        var out = [];
        if (typeof $dataSystem === "undefined" || !$dataSystem || typeof $gameVariables === "undefined" || !$gameVariables) {
            return out;
        }
        var names = $dataSystem.variables || [];
        for (var i = 1; i < names.length; i++) {
            var v = $gameVariables.value(i);
            out.push({
                id: i,
                name: String(names[i] || ""),
                value: (v === undefined || v === null) ? 0 : v,
                locked: Object.prototype.hasOwnProperty.call(lockedVariables, String(i))
            });
        }
        return out;
    }

    function getCatalogSelfSwitches() {
        var out = [];
        if (typeof $gameMap === "undefined" || !$gameMap || typeof $gameSelfSwitches === "undefined" || !$gameSelfSwitches) {
            return out;
        }
        var mapId = $gameMap.mapId();
        var events = $gameMap.events ? $gameMap.events() : [];
        var keys = ["A", "B", "C", "D"];
        for (var i = 0; i < events.length; i++) {
            var ev = events[i];
            if (!ev) continue;
            var evId = ev.eventId();
            var dataEv = ev.event ? ev.event() : null;
            var row = {
                mapId: mapId,
                eventId: evId,
                name: (dataEv && dataEv.name) ? String(dataEv.name) : ("Event #" + evId),
                x: ev.x,
                y: ev.y
            };
            for (var k = 0; k < keys.length; k++) {
                row[keys[k]] = !!$gameSelfSwitches.value([mapId, evId, keys[k]]);
            }
            out.push(row);
        }
        return out;
    }

    function getCatalogMaps() {
        var maps = [];
        if (typeof $dataMapInfos !== "undefined" && $dataMapInfos) {
            for (var i = 1; i < $dataMapInfos.length; i++) {
                var info = $dataMapInfos[i];
                if (!info) continue;
                maps.push({
                    id: info.id,
                    name: String(info.name || ("Map #" + info.id)),
                    parentId: Number(info.parentId || 0)
                });
            }
        }
        var events = [];
        if (typeof $gameMap !== "undefined" && $gameMap && typeof $gameMap.events === "function") {
            var list = $gameMap.events();
            for (var j = 0; j < list.length; j++) {
                var ev = list[j];
                if (!ev) continue;
                var d = ev.event ? ev.event() : null;
                events.push({
                    id: ev.eventId(),
                    name: (d && d.name) ? String(d.name) : ("Event #" + ev.eventId()),
                    x: ev.x,
                    y: ev.y
                });
            }
        }
        return { maps: maps, events: events };
    }

    function getCatalogAllActors() {
        var out = [];
        if (!gameReady() || typeof $dataActors === "undefined" || !$dataActors || typeof $gameActors === "undefined") {
            return out;
        }
        var members = $gameParty.members();
        var partyIds = {};
        for (var m = 0; m < members.length; m++) {
            if (members[m]) partyIds[members[m].actorId()] = true;
        }
        for (var i = 1; i < $dataActors.length; i++) {
            var data = $dataActors[i];
            if (!data || !data.name) continue;
            var actor = $gameActors.actor(i);
            out.push({
                id: i,
                name: actor ? actor.name() : String(data.name),
                level: actor ? actor.level : Number(data.initialLevel || 1),
                inParty: !!partyIds[i]
            });
        }
        return out;
    }

    function getCatalogCommonEvents() {
        var out = [];
        if (typeof $dataCommonEvents === "undefined" || !$dataCommonEvents) return out;
        for (var i = 1; i < $dataCommonEvents.length; i++) {
            var ce = $dataCommonEvents[i];
            if (!ce) continue;
            out.push({
                id: ce.id,
                name: String(ce.name || ""),
                trigger: Number(ce.trigger || 0)
            });
        }
        return out;
    }

    function getActorDetails(actorId) {
        var actor = (typeof $gameActors !== "undefined" && $gameActors) ? $gameActors.actor(actorId) : null;
        if (!actor) return { id: actorId, name: "", skills: [] };
        var learnedSet = Object.create(null);
        if (actor._skills && actor._skills.length) {
            for (var li = 0; li < actor._skills.length; li++) {
                learnedSet[actor._skills[li]] = true;
            }
        }
        var skills = [];
        if (typeof $dataSkills !== "undefined" && $dataSkills) {
            for (var i = 1; i < $dataSkills.length; i++) {
                var sk = $dataSkills[i];
                if (!sk || !sk.name) continue;
                skills.push({
                    id: sk.id,
                    name: String(sk.name),
                    description: String(sk.description || "").replace(/\s+/g, " ").trim(),
                    mpCost: Number(sk.mpCost || 0),
                    learned: !!learnedSet[sk.id]
                });
            }
        }
        return {
            id: actor.actorId(),
            name: actor.name(),
            skills: skills
        };
    }

    function formatEvalOutput(val) {
        if (val === undefined) return "undefined";
        if (val === null) return "null";
        var t = typeof val;
        if (t === "string" || t === "number" || t === "boolean") return String(val);
        try {
            var seen = typeof Set === "function" ? new Set() : null;
            var seenArr = seen ? null : [];
            var json = JSON.stringify(val, function(k, v) {
                if (typeof v === "object" && v !== null) {
                    if (seen) {
                        if (seen.has(v)) return "[Circular]";
                        seen.add(v);
                    } else {
                        if (seenArr.indexOf(v) !== -1) return "[Circular]";
                        seenArr.push(v);
                    }
                }
                return v;
            }, 2);
            if (json && json.length > 2000) return json.slice(0, 2000) + "…";
            return json || String(val);
        } catch (e) {
            return String(val);
        }
    }

    function resolveItemObj(kind, id) {
        if (kind === "weapon") return (typeof $dataWeapons !== "undefined" && $dataWeapons) ? $dataWeapons[id] : null;
        if (kind === "armor") return (typeof $dataArmors !== "undefined" && $dataArmors) ? $dataArmors[id] : null;
        return (typeof $dataItems !== "undefined" && $dataItems) ? $dataItems[id] : null;
    }

    function openSceneByName(name) {
        if (typeof SceneManager === "undefined") return { ok: false, message: "SceneManager unavailable." };
        var pushMap = {
            save: typeof Scene_Save !== "undefined" ? Scene_Save : null,
            load: typeof Scene_Load !== "undefined" ? Scene_Load : null,
            menu: typeof Scene_Menu !== "undefined" ? Scene_Menu : null,
            options: typeof Scene_Options !== "undefined" ? Scene_Options : null,
            status: typeof Scene_Status !== "undefined" ? Scene_Status : null,
            equip: typeof Scene_Equip !== "undefined" ? Scene_Equip : null,
            skill: typeof Scene_Skill !== "undefined" ? Scene_Skill : null,
            item: typeof Scene_Item !== "undefined" ? Scene_Item : null,
            debug: typeof Scene_Debug !== "undefined" ? Scene_Debug : null
        };
        if (name === "title" && typeof Scene_Title !== "undefined") {
            SceneManager.goto(Scene_Title);
            return { ok: true, message: "Went to Title scene." };
        }
        if (name === "map" && typeof Scene_Map !== "undefined") {
            SceneManager.goto(Scene_Map);
            return { ok: true, message: "Went to Map scene." };
        }
        var cls = pushMap[name];
        if (cls) {
            SceneManager.push(cls);
            return { ok: true, message: "Opened " + name + " scene." };
        }
        return { ok: false, message: "Scene unavailable: " + name };
    }

    function doFixFreeze() {
        safeCall(function() {
            if (typeof Graphics !== "undefined" && Graphics) {
                if (Graphics._errorPrinter) Graphics._errorPrinter.innerHTML = "";
                if (typeof Graphics.endLoading === "function") Graphics.endLoading();
                if (typeof Graphics.hideLoading === "function") Graphics.hideLoading();
            }
            if (typeof SceneManager !== "undefined" && SceneManager) {
                SceneManager._stopped = false;
                if (typeof SceneManager.resume === "function") SceneManager.resume();
            }
            if (typeof $gameMap !== "undefined" && $gameMap && $gameMap._interpreter) {
                $gameMap._interpreter.clear();
            }
            if (typeof $gamePlayer !== "undefined" && $gamePlayer && typeof $gamePlayer.forceMoveRoute === "function") {
                $gamePlayer.forceMoveRoute({ list: [{ code: 0 }], repeat: false, skippable: true, wait: false });
            }
            if (typeof $gameScreen !== "undefined" && $gameScreen) {
                $gameScreen.startFadeIn(1);
            }
        });
        return { ok: true, message: tr("msgUnstuck") };
    }

    // -----------------------------------------------------------------------
    // Command Dispatcher
    // -----------------------------------------------------------------------

    function handleCommand(msg) {
        var action = msg.action || "";
        var p = msg.payload || {};
        var res = { ok: true, message: "" };

        try {
            if (action === "snapshot") { pushSnapshot(); return; }
            if (action === "set_lang") { setLang(String(p.lang || "en")); return; }
            if (action === "get_inventory") { sendJson({ type: "catalog", kind: "inventory", data: getCatalogInventory() }); return; }
            if (action === "get_switches") { sendJson({ type: "catalog", kind: "switches", data: getCatalogSwitches() }); return; }
            if (action === "get_variables") { sendJson({ type: "catalog", kind: "variables", data: getCatalogVariables() }); return; }
            if (action === "get_self_switches") { sendJson({ type: "catalog", kind: "self_switches", data: getCatalogSelfSwitches() }); return; }
            if (action === "get_maps") { sendJson({ type: "catalog", kind: "maps", data: getCatalogMaps() }); return; }
            if (action === "get_all_actors") { sendJson({ type: "catalog", kind: "all_actors", data: getCatalogAllActors() }); return; }
            if (action === "get_common_events") { sendJson({ type: "catalog", kind: "common_events", data: getCatalogCommonEvents() }); return; }
            if (action === "get_actor_details") {
                sendJson({ type: "catalog", kind: "actor_details", data: getActorDetails(Number(p.id) || 0) });
                return;
            }
            if (action === "eval_js") {
                var code = String(p.code || "");
                try {
                    var out = (0, eval)(code);
                    sendJson({ type: "eval_result", ok: true, code: code, output: formatEvalOutput(out) });
                } catch (evalErr) {
                    sendJson({ type: "eval_result", ok: false, code: code, output: String(evalErr) });
                }
                pushSnapshot();
                return;
            }

            if (action === "set_cheat") {
                var key = String(p.key || "");
                if (key in cheats) {
                    cheats[key] = p.value;
                    if (key === "lockGold") {
                        lockedGoldValue = (p.value && gameReady()) ? $gameParty.gold() : null;
                    }
                    res.message = key + " updated.";
                } else {
                    res = { ok: false, message: "Unknown cheat key: " + key };
                }
            } else if (action === "set_followers") {
                if (gameReady() && $gamePlayer.followers) {
                    if (p.visible) $gamePlayer.followers().show();
                    else $gamePlayer.followers().hide();
                    $gamePlayer.refresh();
                    res.message = p.visible ? "Followers shown." : "Followers hidden.";
                }
            } else if (action === "win_battle") {
                res = doWinBattle();
            } else if (action === "lose_battle") {
                res = doLoseBattle();
            } else if (action === "escape_battle") {
                res = doEscapeBattle();
            } else if (action === "enemies_1hp") {
                res = doEnemies1Hp();
            } else if (action === "edit_enemy") {
                res = doEditEnemy(p);
            } else if (action === "recover_party") {
                res = doRecoverParty();
            } else if (action === "set_gold") {
                if (!gameReady()) {
                    res = { ok: false, message: "Game not loaded yet." };
                } else {
                    var targetGold = Math.max(0, Math.floor(Number(p.amount) || 0));
                    $gameParty.gainGold(targetGold - $gameParty.gold());
                    if (cheats.lockGold) lockedGoldValue = targetGold;
                    res.message = "Gold set to " + targetGold + ".";
                }
            } else if (action === "add_gold") {
                if (!gameReady()) {
                    res = { ok: false, message: "Game not loaded yet." };
                } else {
                    var deltaGold = Math.floor(Number(p.delta) || 0);
                    $gameParty.gainGold(deltaGold);
                    if (cheats.lockGold) lockedGoldValue = $gameParty.gold();
                    res.message = "Gold updated (" + (deltaGold >= 0 ? "+" : "") + deltaGold + ").";
                }
            } else if (action === "add_party_actor") {
                if (gameReady()) {
                    var aid = Number(p.id) || 0;
                    $gameParty.addActor(aid);
                    res.message = "Added actor #" + aid + " to party.";
                    sendJson({ type: "catalog", kind: "all_actors", data: getCatalogAllActors() });
                }
            } else if (action === "remove_party_actor") {
                if (gameReady()) {
                    var rid = Number(p.id) || 0;
                    $gameParty.removeActor(rid);
                    res.message = "Removed actor #" + rid + " from party.";
                    sendJson({ type: "catalog", kind: "all_actors", data: getCatalogAllActors() });
                }
            } else if (action === "set_item" || action === "gain_item") {
                if (!gameReady()) {
                    res = { ok: false, message: "Game not loaded yet." };
                } else {
                    var obj = resolveItemObj(String(p.kind || "item"), Number(p.id) || 0);
                    if (!obj) {
                        res = { ok: false, message: "Item not found." };
                    } else {
                        var cur = $gameParty.numItems(obj);
                        var delta = (action === "set_item")
                            ? (Math.max(0, Math.floor(Number(p.amount) || 0)) - cur)
                            : Math.floor(Number(p.delta) || 0);
                        $gameParty.gainItem(obj, delta, false);
                        res.message = obj.name + " -> " + $gameParty.numItems(obj);
                        sendJson({ type: "catalog", kind: "inventory", data: getCatalogInventory() });
                    }
                }
            } else if (action === "give_all_items") {
                if (!gameReady()) {
                    res = { ok: false, message: "Game not loaded yet." };
                } else {
                    var kind = String(p.kind || "item");
                    var qty = Math.max(1, Math.floor(Number(p.amount) || 10));
                    var db = kind === "weapon" ? $dataWeapons : (kind === "armor" ? $dataArmors : $dataItems);
                    var added = 0;
                    if (db) {
                        for (var i = 1; i < db.length; i++) {
                            if (db[i] && db[i].name) {
                                $gameParty.gainItem(db[i], qty, false);
                                added++;
                            }
                        }
                    }
                    res.message = "Added +" + qty + " to " + added + " " + kind + "(s).";
                    sendJson({ type: "catalog", kind: "inventory", data: getCatalogInventory() });
                }
            } else if (action === "edit_actor") {
                if (!gameReady() || typeof $gameActors === "undefined") {
                    res = { ok: false, message: "Game not loaded yet." };
                } else {
                    var actor = $gameActors.actor(Number(p.id) || 0);
                    if (!actor) {
                        res = { ok: false, message: "Actor not found." };
                    } else {
                        var field = String(p.field || "");
                        var val = Math.floor(Number(p.value) || 0);
                        var paramMap = { mhp: 0, mmp: 1, atk: 2, def: 3, mat: 4, mdf: 5, agi: 6, luk: 7 };
                        if (field === "level") actor.changeLevel(Math.max(1, val), false);
                        else if (field === "exp") actor.changeExp(Math.max(0, val), false);
                        else if (field === "hp") actor.setHp(Math.max(0, val));
                        else if (field === "mp") actor.setMp(Math.max(0, val));
                        else if (field === "tp") actor.setTp(Math.max(0, val));
                        else if (field in paramMap) {
                            var pid = paramMap[field];
                            actor.addParam(pid, val - actor.param(pid));
                        }
                        res.message = actor.name() + " " + field.toUpperCase() + " updated.";
                    }
                }
            } else if (action === "heal_actor") {
                var hActor = (typeof $gameActors !== "undefined" && $gameActors) ? $gameActors.actor(Number(p.id) || 0) : null;
                if (hActor) { hActor.recoverAll(); res.message = hActor.name() + " recovered."; }
                else res = { ok: false, message: "Actor not found." };
            } else if (action === "clear_actor_states") {
                var cActor = (typeof $gameActors !== "undefined" && $gameActors) ? $gameActors.actor(Number(p.id) || 0) : null;
                if (cActor) { cActor.clearStates(); res.message = cActor.name() + " states cleared."; }
                else res = { ok: false, message: "Actor not found." };
            } else if (action === "level_up_actor") {
                var lActor = (typeof $gameActors !== "undefined" && $gameActors) ? $gameActors.actor(Number(p.id) || 0) : null;
                if (lActor) { lActor.changeLevel(lActor.level + 1, false); lActor.recoverAll(); res.message = lActor.name() + " -> Lv." + lActor.level; }
                else res = { ok: false, message: "Actor not found." };
            } else if (action === "max_actor_stats") {
                var mActor = (typeof $gameActors !== "undefined" && $gameActors) ? $gameActors.actor(Number(p.id) || 0) : null;
                if (mActor) {
                    var targetMax = Math.max(1, Math.floor(Number(p.value) || 999));
                    for (var pid = 2; pid <= 7; pid++) mActor.addParam(pid, targetMax - mActor.param(pid));
                    mActor.addParam(0, Math.max(9999, targetMax) - mActor.param(0));
                    mActor.addParam(1, Math.max(9999, targetMax) - mActor.param(1));
                    mActor.recoverAll();
                    res.message = mActor.name() + " stats maxed.";
                } else res = { ok: false, message: "Actor not found." };
            } else if (action === "learn_all_skills") {
                var sActor = (typeof $gameActors !== "undefined" && $gameActors) ? $gameActors.actor(Number(p.id) || 0) : null;
                if (sActor && typeof $dataSkills !== "undefined" && $dataSkills) {
                    var sLearnedSet = Object.create(null);
                    if (sActor._skills && sActor._skills.length) {
                        for (var sl = 0; sl < sActor._skills.length; sl++) {
                            sLearnedSet[sActor._skills[sl]] = true;
                        }
                    }
                    var learned = 0;
                    for (var si = 1; si < $dataSkills.length; si++) {
                        if ($dataSkills[si] && $dataSkills[si].name && !sLearnedSet[si]) {
                            sActor.learnSkill(si);
                            sLearnedSet[si] = true;
                            learned++;
                        }
                    }
                    res.message = sActor.name() + " learned " + learned + " skill(s).";
                } else res = { ok: false, message: "Actor not found." };
            } else if (action === "toggle_actor_skill") {
                var skActor = (typeof $gameActors !== "undefined" && $gameActors) ? $gameActors.actor(Number(p.actorId) || 0) : null;
                var skId = Number(p.skillId) || 0;
                if (skActor && skId > 0) {
                    if (p.learn) skActor.learnSkill(skId);
                    else skActor.forgetSkill(skId);
                    res.message = (p.learn ? "Learned" : "Forgot") + " skill #" + skId + ".";
                    sendJson({ type: "catalog", kind: "actor_details", data: getActorDetails(skActor.actorId()) });
                } else res = { ok: false, message: "Actor or skill not found." };
            } else if (action === "set_switch") {
                if (typeof $gameSwitches !== "undefined" && $gameSwitches) {
                    var swId = Number(p.id) || 0;
                    var swVal = !!p.value;
                    $gameSwitches.setValue(swId, swVal);
                    if (Object.prototype.hasOwnProperty.call(lockedSwitches, String(swId))) {
                        lockedSwitches[String(swId)] = swVal;
                    }
                    res.message = "Switch #" + swId + " = " + (swVal ? "ON" : "OFF");
                    sendJson({ type: "catalog", kind: "switches", data: getCatalogSwitches() });
                } else res = { ok: false, message: "Switches not loaded." };
            } else if (action === "lock_switch") {
                var lswId = String(Number(p.id) || 0);
                if (p.locked) {
                    var curSw = (typeof $gameSwitches !== "undefined" && $gameSwitches) ? !!$gameSwitches.value(Number(lswId)) : !!p.value;
                    lockedSwitches[lswId] = curSw;
                    res.message = "Locked Switch #" + lswId + " = " + (curSw ? "ON" : "OFF");
                } else {
                    delete lockedSwitches[lswId];
                    res.message = "Unlocked Switch #" + lswId;
                }
                sendJson({ type: "catalog", kind: "switches", data: getCatalogSwitches() });
            } else if (action === "set_variable") {
                if (typeof $gameVariables !== "undefined" && $gameVariables) {
                    var varId = Number(p.id) || 0;
                    var rawV = p.value;
                    var parsedV = rawV;
                    if (typeof rawV === "string" && rawV.trim() !== "" && !isNaN(Number(rawV))) {
                        parsedV = Number(rawV);
                    }
                    $gameVariables.setValue(varId, parsedV);
                    if (Object.prototype.hasOwnProperty.call(lockedVariables, String(varId))) {
                        lockedVariables[String(varId)] = parsedV;
                    }
                    res.message = "Variable #" + varId + " = " + String(parsedV);
                    sendJson({ type: "catalog", kind: "variables", data: getCatalogVariables() });
                } else res = { ok: false, message: "Variables not loaded." };
            } else if (action === "lock_variable") {
                var lvId = String(Number(p.id) || 0);
                if (p.locked) {
                    var curV = (typeof $gameVariables !== "undefined" && $gameVariables) ? $gameVariables.value(Number(lvId)) : p.value;
                    lockedVariables[lvId] = (curV === undefined || curV === null) ? 0 : curV;
                    res.message = "Locked Variable #" + lvId + " = " + String(lockedVariables[lvId]);
                } else {
                    delete lockedVariables[lvId];
                    res.message = "Unlocked Variable #" + lvId;
                }
                sendJson({ type: "catalog", kind: "variables", data: getCatalogVariables() });
            } else if (action === "clear_locks") {
                lockedSwitches = {};
                lockedVariables = {};
                cheats.lockGold = false;
                lockedGoldValue = null;
                res.message = "Cleared all value locks.";
                sendJson({ type: "catalog", kind: "switches", data: getCatalogSwitches() });
                sendJson({ type: "catalog", kind: "variables", data: getCatalogVariables() });
            } else if (action === "set_self_switch") {
                if (typeof $gameSelfSwitches !== "undefined" && $gameSelfSwitches) {
                    $gameSelfSwitches.setValue([Number(p.mapId) || 0, Number(p.eventId) || 0, String(p.key || "A")], !!p.value);
                    res.message = "SelfSwitch updated.";
                    sendJson({ type: "catalog", kind: "self_switches", data: getCatalogSelfSwitches() });
                } else res = { ok: false, message: "SelfSwitches not loaded." };
            } else if (action === "toggle_all_self_switches") {
                if (typeof $gameSelfSwitches !== "undefined" && $gameSelfSwitches) {
                    var mId = Number(p.mapId) || ($gameMap ? $gameMap.mapId() : 0);
                    var eId = Number(p.eventId) || 0;
                    var valSS = !!p.value;
                    var ssKeys = ["A", "B", "C", "D"];
                    for (var ssi = 0; ssi < ssKeys.length; ssi++) {
                        $gameSelfSwitches.setValue([mId, eId, ssKeys[ssi]], valSS);
                    }
                    res.message = "Event #" + eId + " self switches -> " + (valSS ? "ON" : "OFF");
                    sendJson({ type: "catalog", kind: "self_switches", data: getCatalogSelfSwitches() });
                }
            } else if (action === "run_common_event") {
                if (typeof $gameTemp !== "undefined" && $gameTemp && typeof $gameTemp.reserveCommonEvent === "function") {
                    var ceId = Number(p.id) || 0;
                    $gameTemp.reserveCommonEvent(ceId);
                    res.message = "Reserved Common Event #" + ceId + ".";
                } else res = { ok: false, message: "Common events unavailable." };
            } else if (action === "teleport") {
                if (!gameReady()) {
                    res = { ok: false, message: "Game not loaded yet." };
                } else {
                    var mapId = Number(p.mapId) || ($gameMap ? $gameMap.mapId() : 1);
                    var tx = Math.max(0, Math.floor(Number(p.x) || 0));
                    var ty = Math.max(0, Math.floor(Number(p.y) || 0));
                    if ($gameMap && mapId === $gameMap.mapId() && typeof $gamePlayer.locate === "function") {
                        $gamePlayer.locate(tx, ty);
                    } else {
                        $gamePlayer.reserveTransfer(mapId, tx, ty, 2, 0);
                    }
                    res.message = "Teleported to Map #" + mapId + " (" + tx + ", " + ty + ").";
                }
            } else if (action === "open_scene") {
                res = openSceneByName(String(p.name || ""));
            } else if (action === "open_save") {
                res = openSceneByName("save");
            } else if (action === "open_menu") {
                res = openSceneByName("menu");
            } else if (action === "open_debug") {
                res = openSceneByName("debug");
            } else if (action === "goto_title") {
                res = openSceneByName("title");
            } else if (action === "scene_pop") {
                if (typeof SceneManager !== "undefined" && typeof SceneManager.pop === "function") {
                    SceneManager.pop();
                    res.message = "Popped current scene.";
                }
            } else if (action === "close_all_windows") {
                safeCall(function() {
                    var sc = typeof SceneManager !== "undefined" ? SceneManager._scene : null;
                    if (sc && sc._windowLayer && Array.isArray(sc._windowLayer.children)) {
                        for (var wi = 0; wi < sc._windowLayer.children.length; wi++) {
                            var w = sc._windowLayer.children[wi];
                            if (w && typeof w.close === "function") w.close();
                        }
                    }
                });
                res.message = "Closed scene windows.";
            } else if (action === "erase_pictures") {
                if (typeof $gameScreen !== "undefined" && $gameScreen && typeof $gameScreen.clearPictures === "function") {
                    $gameScreen.clearPictures();
                    res.message = "Cleared all screen pictures.";
                }
            } else if (action === "fade_in_screen") {
                if (typeof $gameScreen !== "undefined" && $gameScreen && typeof $gameScreen.startFadeIn === "function") {
                    $gameScreen.startFadeIn(1);
                    res.message = "Faded in screen.";
                }
            } else if (action === "clear_event") {
                if (typeof $gameMap !== "undefined" && $gameMap && $gameMap._interpreter) {
                    $gameMap._interpreter.clear();
                    res.message = "Cleared active map event.";
                }
            } else if (action === "clear_move_route") {
                if (gameReady() && typeof $gamePlayer.forceMoveRoute === "function") {
                    $gamePlayer.forceMoveRoute({ list: [{ code: 0 }], repeat: false, skippable: true, wait: false });
                    res.message = "Cleared player move route.";
                }
            } else if (action === "fix_freeze" || action === "unstuck") {
                res = doFixFreeze();
            } else {
                res = { ok: false, message: "Unknown action: " + action };
            }
        } catch (e) {
            res = { ok: false, message: String(e) };
        }

        sendJson({ type: "ack", action: action, ok: !!res.ok, message: res.message || "" });
        pushSnapshot();
    }

    // -----------------------------------------------------------------------
    // WebSocket Client
    // -----------------------------------------------------------------------

    function scheduleReconnect() {
        if (reconnectTimer) return;
        var delay = reconnectDelay;
        reconnectDelay = Math.min(Math.round(reconnectDelay * 1.5), 30000);
        reconnectTimer = setTimeout(function() {
            reconnectTimer = null;
            connectWs();
        }, delay);
    }

    function connectWs() {
        if (ws && (ws.readyState === 0 || ws.readyState === 1)) return;
        try {
            ws = new WebSocket(WS_URL);
        } catch (e) {
            scheduleReconnect();
            return;
        }
        ws.onopen = function() {
            reconnectDelay = 2500;
            pushSnapshot();
            if (!snapshotTimer) {
                snapshotTimer = setInterval(function() {
                    if (ws && ws.readyState === 1) sendJson(buildSnapshot());
                }, 1200);
            }
        };
        ws.onmessage = function(ev) {
            try {
                var msg = JSON.parse(ev.data);
                if (msg && typeof msg === "object") handleCommand(msg);
            } catch (e) {}
        };
        ws.onclose = function() {
            ws = null;
            if (snapshotTimer) { clearInterval(snapshotTimer); snapshotTimer = null; }
            scheduleReconnect();
        };
        ws.onerror = function() {};
    }

    // -----------------------------------------------------------------------
    // Compact In-Game Quick Overlay (F7) & Hold-to-SpeedUp Key Tracking
    // -----------------------------------------------------------------------

    var overlayEl = null;

    function createOverlay() {
        if (overlayEl || !document.body) return;
        var el = document.createElement("div");
        el.id = "migaki-live-editor-overlay";
        el.style.cssText = [
            "position:fixed", "top:12px", "right:12px", "width:320px",
            "background:rgba(16,18,24,0.95)", "color:#e6edf3",
            "border:1px solid #3d4756", "border-radius:6px",
            "font:12px/1.35 system-ui,-apple-system,sans-serif",
            "padding:11px", "z-index:999999", "display:none",
            "box-shadow:0 8px 28px rgba(0,0,0,0.55)", "user-select:none"
        ].join(";");
        el.addEventListener("mousedown", function(e) { e.stopPropagation(); });
        el.addEventListener("click", function(e) { e.stopPropagation(); });
        el.addEventListener("wheel", function(e) { e.stopPropagation(); });
        document.body.appendChild(el);
        overlayEl = el;
        refreshOverlay();
    }

    function makeBtn(label, active, onClick) {
        var b = document.createElement("button");
        b.textContent = label;
        b.style.cssText = [
            "cursor:pointer", "border-radius:4px", "padding:6px 8px",
            "font:600 11px/1.25 system-ui,sans-serif", "text-align:left",
            "white-space:nowrap", "overflow:hidden", "text-overflow:ellipsis",
            "border:1px solid " + (active ? "#58a6ff" : "#30363d"),
            "background:" + (active ? "rgba(88,166,255,0.22)" : "#1c2128"),
            "color:" + (active ? "#93c5fd" : "#e6edf3")
        ].join(";");
        b.onclick = function(e) {
            e.preventDefault();
            e.stopPropagation();
            onClick();
            pushSnapshot();
        };
        return b;
    }

    function refreshOverlay() {
        if (!overlayEl || overlayEl.style.display === "none") return;
        overlayEl.innerHTML = "";
        var hdr = document.createElement("div");
        hdr.style.cssText = "display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:9px;padding-bottom:6px;border-bottom:1px solid #30363d;";
        var titleEl = document.createElement("strong");
        titleEl.style.cssText = "font-size:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;";
        titleEl.textContent = tr("title");
        var badgeEl = document.createElement("span");
        badgeEl.style.cssText = "font-size:10px;white-space:nowrap;color:" + (ws && ws.readyState === 1 ? "#3fb950" : "#8b949e") + ";";
        badgeEl.textContent = (ws && ws.readyState === 1) ? tr("gui") : tr("local");
        hdr.appendChild(titleEl);
        hdr.appendChild(badgeEl);
        overlayEl.appendChild(hdr);

        var grid = document.createElement("div");
        grid.style.cssText = "display:grid;grid-template-columns:1fr 1fr;gap:6px;";
        grid.appendChild(makeBtn(tr("winBattle"), false, function() { doWinBattle(); }));
        grid.appendChild(makeBtn(tr("loseBattle"), false, function() { doLoseBattle(); }));
        grid.appendChild(makeBtn(tr("escape"), false, function() { doEscapeBattle(); }));
        grid.appendChild(makeBtn(tr("fullHeal"), false, function() { doRecoverParty(); }));
        grid.appendChild(makeBtn(tr("addGold"), false, function() { if (gameReady()) $gameParty.gainGold(10000); }));
        grid.appendChild(makeBtn(tr("godMode"), cheats.godMode, function() { cheats.godMode = !cheats.godMode; }));
        grid.appendChild(makeBtn(tr("oneHit"), cheats.oneHitKill, function() { cheats.oneHitKill = !cheats.oneHitKill; }));
        grid.appendChild(makeBtn(tr("autoWin"), cheats.autoWin, function() { cheats.autoWin = !cheats.autoWin; }));
        grid.appendChild(makeBtn(tr("wallPass"), cheats.wallPass, function() { cheats.wallPass = !cheats.wallPass; }));
        grid.appendChild(makeBtn(tr("noEnc"), cheats.noEncounter, function() { cheats.noEncounter = !cheats.noEncounter; }));
        grid.appendChild(makeBtn(tr("infItems"), cheats.infiniteItems, function() { cheats.infiniteItems = !cheats.infiniteItems; }));
        grid.appendChild(makeBtn(tr("speed") + ": " + cheats.gameSpeed + "x", cheats.gameSpeed > 1, function() {
            cheats.gameSpeed = cheats.gameSpeed === 1 ? 2 : (cheats.gameSpeed === 2 ? 4 : 1);
        }));
        grid.appendChild(makeBtn(tr("forceSave"), false, function() { openSceneByName("save"); }));
        grid.appendChild(makeBtn(tr("unstuck"), false, function() { doFixFreeze(); }));
        overlayEl.appendChild(grid);
    }

    function toggleOverlay() {
        createOverlay();
        if (!overlayEl) return;
        overlayEl.style.display = (overlayEl.style.display === "none") ? "block" : "none";
        refreshOverlay();
    }

    document.addEventListener("keydown", function(event) {
        if (!event) return;
        if (matchesHoldKey(event)) speedKeyHeld = true;
        if (!event.repeat && (event.key === "F7" || event.keyCode === 118)) {
            if (typeof event.preventDefault === "function") event.preventDefault();
            toggleOverlay();
        }
    }, true);

    document.addEventListener("keyup", function(event) {
        if (matchesHoldKey(event)) speedKeyHeld = false;
    }, true);

    window.addEventListener("blur", function() { speedKeyHeld = false; });

    installHooks();
    connectWs();
})();

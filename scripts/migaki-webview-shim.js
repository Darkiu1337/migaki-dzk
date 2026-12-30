// Managed by Migaki: Linux / NW.js shim for the WebView2 host API used by
// portable RPG Maker MV/MZ web builds. Implements window.chrome.webview
// against MIGAKI_SAVE_DIR (or sibling Save/). Loaded from Migaki's ephemeral
// staging directory — never written into the game folder.
(function () {
    "use strict";
    if (window.chrome && window.chrome.webview) return;

    var fs = null, path = null, nw = null;
    try { fs = require("fs"); } catch (e) {}
    try { path = require("path"); } catch (e) {}
    try { nw = require("nw.gui"); } catch (e) { try { nw = window.nw; } catch (e2) {} }

    function baseDir() {
        try {
            if (typeof process !== "undefined" && process.mainModule && process.mainModule.filename) {
                return path.dirname(process.mainModule.filename);
            }
        } catch (e) {}
        try {
            if (typeof __dirname === "string" && __dirname) return __dirname;
        } catch (e) {}
        try {
            return process.cwd();
        } catch (e) {}
        return "";
    }

    var saveDir = "";
    try {
        if (typeof process !== "undefined" && process.env) {
            saveDir = process.env.MIGAKI_SAVE_DIR || process.env.FUTAGENIC_SAVE_DIR || "";
        }
    } catch (e) {}
    if (!saveDir && fs && path) {
        saveDir = path.join(baseDir(), "..", "Save");
    }
    if (saveDir && path) {
        try { saveDir = path.resolve(saveDir); } catch (e) {}
    }

    var listeners = [];

    function emit(data) {
        var snapshot = listeners.slice();
        for (var i = 0; i < snapshot.length; i++) {
            (function (cb) {
                setTimeout(function () {
                    try { cb({ data: data }); } catch (e) { console.error(e); }
                }, 0);
            })(snapshot[i]);
        }
    }

    function reply(id, status, data) {
        emit(String(id) + "|" + status + "|" + (data == null ? "" : String(data)));
    }

    function safeKey(key) {
        key = String(key == null ? "" : key);
        if (!/^[A-Za-z0-9_.-]+$/.test(key) || key.indexOf("..") >= 0) {
            throw new Error("Invalid save slot");
        }
        return key;
    }

    function savePath(key) {
        return path.join(saveDir, safeKey(key) + ".rmmzsave");
    }

    function ensureDir() {
        if (!saveDir) throw new Error("Save directory is not configured");
        if (!fs.existsSync(saveDir)) fs.mkdirSync(saveDir, { recursive: true });
    }

    function writeAtomic(key, b64) {
        ensureDir();
        var target = savePath(key);
        var tmp = target + ".tmp";
        var buf = Buffer.from(String(b64 || ""), "base64");
        fs.writeFileSync(tmp, buf);
        fs.renameSync(tmp, target);
    }

    function doQuit() {
        try {
            if (nw && nw.App && typeof nw.App.quit === "function") {
                nw.App.quit();
                return;
            }
        } catch (e) {}
        try {
            if (typeof window.close === "function") window.close();
        } catch (e) {}
    }

    function isSafeExternalUrl(url) {
        return /^https?:\/\//i.test(String(url || "").trim());
    }

    function handle(raw) {
        var text = String(raw == null ? "" : raw);
        // Some portable builds (e.g. SceneManager.terminate) send bare "quit"
        // with no request-id prefix.
        if (text === "quit") {
            doQuit();
            return;
        }
        var parts = text.split("|");
        var id = parts[0];
        var cmd = parts[1];
        try {
            if (cmd === "quit") {
                doQuit();
                return;
            }
            if (cmd === "open") {
                var prefix = String(id) + "|open|";
                var url = text.slice(prefix.length).trim();
                if (!isSafeExternalUrl(url)) {
                    reply(id, "error", "Blocked URL scheme");
                    return;
                }
                try {
                    if (nw && nw.Shell && typeof nw.Shell.openExternal === "function") {
                        nw.Shell.openExternal(url);
                    }
                } catch (e) {}
                reply(id, "ok", "");
                return;
            }
            if (!fs || !path) {
                reply(id, "error", "Node fs unavailable");
                return;
            }
            if (cmd === "list") {
                ensureDir();
                var names = fs.readdirSync(saveDir).filter(function (f) {
                    return /\.rmmzsave$/i.test(f);
                }).map(function (f) {
                    return f.replace(/\.rmmzsave$/i, "");
                });
                reply(id, "ok", names.join(","));
            } else if (cmd === "read") {
                var rp = savePath(parts[2]);
                if (!fs.existsSync(rp)) {
                    reply(id, "error", "Missing save");
                    return;
                }
                var data = fs.readFileSync(rp);
                reply(id, "ok", data.toString("base64"));
            } else if (cmd === "write") {
                writeAtomic(parts[2], parts[3]);
                reply(id, "ok", "");
            } else if (cmd === "commit") {
                // id|commit|slot|base64(slot zip)|base64(global zip)
                var b64Slot = parts[3] || "";
                var b64Global = parts.slice(4).join("|");
                writeAtomic(parts[2], b64Slot);
                if (b64Global) writeAtomic("global", b64Global);
                reply(id, "ok", "");
            } else if (cmd === "delete") {
                var dp = savePath(parts[2]);
                if (fs.existsSync(dp)) fs.unlinkSync(dp);
                reply(id, "ok", "");
            } else {
                reply(id, "error", "Malformed request");
            }
        } catch (e) {
            reply(id, "error", e && e.message ? e.message : String(e));
        }
    }

    var webview = {
        postMessage: function (msg) { handle(msg); },
        addEventListener: function (type, cb) {
            if (type === "message" && typeof cb === "function" && listeners.indexOf(cb) < 0) {
                listeners.push(cb);
            }
        },
        removeEventListener: function (type, cb) {
            if (type !== "message") return;
            var i = listeners.indexOf(cb);
            if (i >= 0) listeners.splice(i, 1);
        }
    };

    if (!window.chrome) window.chrome = {};
    try {
        Object.defineProperty(window.chrome, "webview", {
            value: webview,
            configurable: true,
            writable: true
        });
    } catch (e) {
        window.chrome.webview = webview;
    }
    if (!window.chrome.webview) window.chrome.webview = webview;
})();

// Managed by Migaki: compatibility shim for RPG Maker MV/MZ on modern NW.js.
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

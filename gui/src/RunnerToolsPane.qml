import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts

// Compact per-runner / per-engine tools pane (AniShade RPG Maker & Ren'Py
// tools + Proton / Native runner options).
ColumnLayout {
    id: root

    required property var game
    required property var tools

    signal openUnrenRequested()
    signal openLiveEditorRequested()
    signal openDecrypterRequested()

    spacing: 10

    readonly property var rpg: (tools && tools.rpgmaker) ? tools.rpgmaker : ({})
    readonly property var rpgDec: (rpg && rpg.decrypter) ? rpg.decrypter : ({})
    readonly property var renpy: (tools && tools.renpy) ? tools.renpy : ({})
    readonly property var unren: (renpy && renpy.unren) ? renpy.unren : ({})
    readonly property bool rpgSupported: Boolean(rpg.supported)
    readonly property bool renpySupported: Boolean(renpy.supported)
    readonly property string runner: (game && game.runner) ? game.runner : "proton"
    readonly property bool upscaleOn: Boolean(game && game.upscale === "1")
    readonly property bool forceGrabCursor: Boolean(game &&
        String(game.gamescope_args || "").split(/\s+/).indexOf("--force-grab-cursor") !== -1)

    // --- RPG Maker MV / MZ Tools ---
    Rectangle {
        Layout.fillWidth: true
        visible: root.rpgSupported
        implicitHeight: rpgCol.implicitHeight + 20
        radius: theme.radius
        color: theme.surface
        border.width: 1
        border.color: theme.border

        ColumnLayout {
            id: rpgCol
            anchors.fill: parent
            anchors.margins: 10
            spacing: 8

            RowLayout {
                Layout.fillWidth: true
                spacing: 8

                Label {
                    text: qsTr("RPG Maker %1 Plugins").arg(root.rpg.engine_variant || "MV/MZ")
                    font.pixelSize: theme.textSize
                    font.bold: true
                    color: theme.foreground
                }
                Item { Layout.fillWidth: true }
                BusyIndicator {
                    visible: backend.toolsBusy
                    running: backend.toolsBusy
                    Layout.preferredWidth: 16
                    Layout.preferredHeight: 16
                }
            }

            // Hide Textbox (H)
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: hideRow.implicitHeight + 12
                radius: Math.min(4, theme.radius)
                color: theme.background
                border.width: 1
                border.color: theme.border

                RowLayout {
                    id: hideRow
                    anchors.fill: parent
                    anchors.leftMargin: 10
                    anchors.rightMargin: 10
                    anchors.topMargin: 6
                    anchors.bottomMargin: 6
                    spacing: 10

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 1
                        Label {
                            text: qsTr("Hide Textbox (H key)")
                            font.bold: true
                            font.pixelSize: theme.textSize - 1
                            color: theme.foreground
                        }
                        Label {
                            Layout.fillWidth: true
                            text: qsTr("Press H during dialogue to hide or show the message window.")
                            wrapMode: Text.Wrap
                            font.pixelSize: theme.textSize - 2
                            color: theme.muted
                        }
                    }

                    AppSwitch {
                        enabled: !backend.toolsBusy
                        checked: Boolean(root.rpg.plugins && root.rpg.plugins.hide_textbox && root.rpg.plugins.hide_textbox.active)
                        onToggled: function(val) { backend.toggleTool("hide_textbox", val) }
                    }
                }
            }

            // Disable Alt Skip
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: altRow.implicitHeight + 12
                radius: Math.min(4, theme.radius)
                color: theme.background
                border.width: 1
                border.color: theme.border

                RowLayout {
                    id: altRow
                    anchors.fill: parent
                    anchors.leftMargin: 10
                    anchors.rightMargin: 10
                    anchors.topMargin: 6
                    anchors.bottomMargin: 6
                    spacing: 10

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 1
                        Label {
                            text: qsTr("Disable Alt / Alt+Tab Skip")
                            font.bold: true
                            font.pixelSize: theme.textSize - 1
                            color: theme.foreground
                        }
                        Label {
                            Layout.fillWidth: true
                            text: qsTr("Stops Alt+Tab / Alt+Enter from skipping dialogue (keeps Ctrl).")
                            wrapMode: Text.Wrap
                            font.pixelSize: theme.textSize - 2
                            color: theme.muted
                        }
                    }

                    AppSwitch {
                        enabled: !backend.toolsBusy
                        checked: Boolean(root.rpg.plugins && root.rpg.plugins.no_alt_skip && root.rpg.plugins.no_alt_skip.active)
                        onToggled: function(val) { backend.toggleTool("no_alt_skip", val) }
                    }
                }
            }

            // 100 Save Slots
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: saveRow.implicitHeight + 12
                radius: Math.min(4, theme.radius)
                color: theme.background
                border.width: 1
                border.color: theme.border

                RowLayout {
                    id: saveRow
                    anchors.fill: parent
                    anchors.leftMargin: 10
                    anchors.rightMargin: 10
                    anchors.topMargin: 6
                    anchors.bottomMargin: 6
                    spacing: 10

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 1
                        Label {
                            text: qsTr("100 Manual Save Slots")
                            font.bold: true
                            font.pixelSize: theme.textSize - 1
                            color: theme.foreground
                        }
                        Label {
                            Layout.fillWidth: true
                            text: qsTr("Expands save screen to 100 slots (MV & MZ) with MZ crash guard.")
                            wrapMode: Text.Wrap
                            font.pixelSize: theme.textSize - 2
                            color: theme.muted
                        }
                    }

                    AppSwitch {
                        enabled: !backend.toolsBusy
                        checked: Boolean(root.rpg.plugins && root.rpg.plugins.save_slots_100 && root.rpg.plugins.save_slots_100.active)
                        onToggled: function(val) { backend.toggleTool("save_slots_100", val) }
                    }
                }
            }

            // Live Editor & Trainer (MTool-style)
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: liveEdRow.implicitHeight + 12
                radius: Math.min(4, theme.radius)
                color: theme.background
                border.width: 1
                border.color: (backend.rpgEditor && backend.rpgEditor.connected) ? theme.success : theme.border

                RowLayout {
                    id: liveEdRow
                    anchors.fill: parent
                    anchors.leftMargin: 10
                    anchors.rightMargin: 10
                    anchors.topMargin: 6
                    anchors.bottomMargin: 6
                    spacing: 10

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 1
                        RowLayout {
                            spacing: 6
                            Label {
                                text: qsTr("Live Editor & Trainer (F7)")
                                font.bold: true
                                font.pixelSize: theme.textSize - 1
                                color: theme.foreground
                            }
                            Label {
                                visible: Boolean(backend.rpgEditor && backend.rpgEditor.connected)
                                text: qsTr("● Connected")
                                font.bold: true
                                font.pixelSize: Math.max(10, theme.textSize - 3)
                                color: theme.success
                            }
                        }
                        Label {
                            Layout.fillWidth: true
                            text: qsTr("Real-time battle win, god mode, inventory, stats, gold, switches, variables, and teleport (MV & MZ).")
                            wrapMode: Text.Wrap
                            font.pixelSize: theme.textSize - 2
                            color: theme.muted
                        }
                    }

                    AppButton {
                        primary: Boolean(backend.rpgEditor && backend.rpgEditor.connected)
                        text: qsTr("Open Editor…")
                        onClicked: root.openLiveEditorRequested()
                    }

                    AppSwitch {
                        enabled: !backend.toolsBusy
                        checked: Boolean(root.rpg.plugins && root.rpg.plugins.live_editor && root.rpg.plugins.live_editor.active)
                        onToggled: function(val) { backend.toggleTool("live_editor", val) }
                    }
                }
            }

            // Asset Decrypter (Images & Audio)
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: decRow.implicitHeight + 12
                radius: Math.min(4, theme.radius)
                color: theme.background
                border.width: 1
                border.color: theme.border

                RowLayout {
                    id: decRow
                    anchors.fill: parent
                    anchors.leftMargin: 10
                    anchors.rightMargin: 10
                    anchors.topMargin: 6
                    anchors.bottomMargin: 6
                    spacing: 10

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 1
                        RowLayout {
                            spacing: 6
                            Label {
                                text: qsTr("Asset Decrypter (Images & Audio)")
                                font.bold: true
                                font.pixelSize: theme.textSize - 1
                                color: theme.foreground
                            }
                            Label {
                                visible: Boolean(root.rpgDec && root.rpgDec.supported)
                                text: (root.rpgDec.total_count || 0) > 0
                                      ? qsTr("%1 image(s) · %2 folder(s)")
                                            .arg(root.rpgDec.image_count || 0)
                                            .arg((root.rpgDec.folders || []).length)
                                      : qsTr("No encrypted assets")
                                font.pixelSize: Math.max(10, theme.textSize - 3)
                                color: (root.rpgDec.total_count || 0) > 0 ? theme.accent : theme.muted
                            }
                        }
                        Label {
                            Layout.fillWidth: true
                            text: qsTr("Decrypt .rpgmvp / .png_ images and audio by folder into a subfolder inside the game directory, preserving folder structure.")
                            wrapMode: Text.Wrap
                            font.pixelSize: theme.textSize - 2
                            color: theme.muted
                        }
                    }

                    AppButton {
                        text: qsTr("Open Decrypter…")
                        onClicked: root.openDecrypterRequested()
                    }
                }
            }

            // package.json compatibility check
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: pkgRow.implicitHeight + 12
                radius: Math.min(4, theme.radius)
                color: theme.background
                border.width: 1
                border.color: theme.border

                RowLayout {
                    id: pkgRow
                    anchors.fill: parent
                    anchors.leftMargin: 10
                    anchors.rightMargin: 10
                    anchors.topMargin: 6
                    anchors.bottomMargin: 6
                    spacing: 10

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 1
                        Label {
                            text: qsTr("NW.js package.json")
                            font.bold: true
                            font.pixelSize: theme.textSize - 1
                            color: theme.foreground
                        }
                        Label {
                            Layout.fillWidth: true
                            text: {
                                const issues = root.rpg.package_issues || []
                                if (issues.length === 0)
                                    return qsTr("OK")
                                return issues.join(" · ")
                            }
                            wrapMode: Text.Wrap
                            font.pixelSize: theme.textSize - 2
                            color: (root.rpg.package_issues && root.rpg.package_issues.length > 0)
                                   ? theme.warning : theme.success
                        }
                    }

                    AppButton {
                        text: qsTr("Apply Fixes")
                        enabled: !backend.toolsBusy && Boolean(root.rpg.package_issues && root.rpg.package_issues.length > 0)
                        onClicked: backend.fixRpgmakerPackage()
                    }
                }
            }
        }
    }

    // --- Ren'Py Mods & Tools ---
    Rectangle {
        Layout.fillWidth: true
        visible: root.renpySupported
        implicitHeight: rpCol.implicitHeight + 20
        radius: theme.radius
        color: theme.surface
        border.width: 1
        border.color: theme.border

        ColumnLayout {
            id: rpCol
            anchors.fill: parent
            anchors.margins: 10
            spacing: 8

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Label {
                    text: qsTr("Ren'Py Mods")
                    font.pixelSize: theme.textSize
                    font.bold: true
                    color: theme.foreground
                }
                Item { Layout.fillWidth: true }
                BusyIndicator {
                    visible: backend.toolsBusy
                    running: backend.toolsBusy
                    Layout.preferredWidth: 16
                    Layout.preferredHeight: 16
                }
            }

            // Universal Ren'Py Mod (URM)
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: urmRow.implicitHeight + 12
                radius: Math.min(4, theme.radius)
                color: theme.background
                border.width: 1
                border.color: theme.border

                RowLayout {
                    id: urmRow
                    anchors.fill: parent
                    anchors.leftMargin: 10
                    anchors.rightMargin: 10
                    anchors.topMargin: 6
                    anchors.bottomMargin: 6
                    spacing: 10

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 1
                        RowLayout {
                            spacing: 6
                            Label {
                                text: qsTr("Universal Ren'Py Mod (URM)")
                                font.bold: true
                                font.pixelSize: theme.textSize - 1
                                color: theme.foreground
                            }
                            Label {
                                visible: Boolean(root.renpy.urm && root.renpy.urm.cached_version)
                                text: root.renpy.urm ? ("v" + root.renpy.urm.cached_version) : ""
                                font.pixelSize: theme.textSize - 2
                                color: theme.muted
                            }
                        }
                        Label {
                            Layout.fillWidth: true
                            text: qsTr("Installs cached 0x52_URM.rpa into game/.")
                            wrapMode: Text.Wrap
                            font.pixelSize: theme.textSize - 2
                            color: theme.muted
                        }
                    }

                    AppSwitch {
                        enabled: !backend.toolsBusy
                        checked: Boolean(root.renpy.urm && root.renpy.urm.active)
                        onToggled: function(val) { backend.toggleTool("renpy_urm", val) }
                    }
                }
            }

            // Live Textbox Editor
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: tbCol.implicitHeight + 12
                radius: Math.min(4, theme.radius)
                color: theme.background
                border.width: 1
                border.color: theme.border

                ColumnLayout {
                    id: tbCol
                    anchors.fill: parent
                    anchors.leftMargin: 10
                    anchors.rightMargin: 10
                    anchors.topMargin: 6
                    anchors.bottomMargin: 6
                    spacing: 6

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 1
                            Label {
                                text: qsTr("Live Textbox Editor (Shift+T / F8)")
                                font.bold: true
                                font.pixelSize: theme.textSize - 1
                                color: theme.foreground
                            }
                            Label {
                                Layout.fillWidth: true
                                text: qsTr("In-game font, size, outline, shadow, and box opacity editor (Ren'Py 7 & 8).")
                                wrapMode: Text.Wrap
                                font.pixelSize: theme.textSize - 2
                                color: theme.muted
                            }
                        }
                        AppSwitch {
                            enabled: !backend.toolsBusy
                            checked: Boolean(root.renpy.textbox && root.renpy.textbox.active)
                            onToggled: function(val) { backend.toggleTool("renpy_textbox", val) }
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        visible: Boolean(root.renpy.textbox && root.renpy.textbox.existing_settings && root.renpy.textbox.existing_settings.detected)
                        implicitHeight: warnLbl.implicitHeight + 10
                        radius: Math.min(4, theme.radius)
                        color: Qt.rgba(theme.warning.r, theme.warning.g, theme.warning.b, 0.14)
                        border.width: 1
                        border.color: Qt.rgba(theme.warning.r, theme.warning.g, theme.warning.b, 0.45)

                        Label {
                            id: warnLbl
                            anchors.fill: parent
                            anchors.margins: 5
                            wrapMode: Text.Wrap
                            font.pixelSize: theme.textSize - 2
                            color: theme.warning
                            text: {
                                void translator.language
                                const ex = (root.renpy.textbox && root.renpy.textbox.existing_settings) ? root.renpy.textbox.existing_settings : {}
                                const cats = (ex.categories || []).map(function(c) {
                                    if (c === "box_opacity") return qsTr("textbox opacity")
                                    if (c === "font") return qsTr("font family")
                                    if (c === "font_size") return qsTr("font size")
                                    if (c === "text_outline") return qsTr("text outline/shadow")
                                    if (c === "text_color") return qsTr("text color")
                                    return c
                                })
                                return qsTr("Built-in textbox settings detected (%1). Editor starts as Game Default.").arg(cats.join(", "))
                            }
                        }
                    }
                }
            }

            // UnRenPy (Extractor, Decompiler & Tweaks)
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: unrenRow.implicitHeight + 12
                radius: Math.min(4, theme.radius)
                color: theme.background
                border.width: 1
                border.color: theme.border

                RowLayout {
                    id: unrenRow
                    anchors.fill: parent
                    anchors.leftMargin: 10
                    anchors.rightMargin: 10
                    anchors.topMargin: 6
                    anchors.bottomMargin: 6
                    spacing: 10

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 1
                        RowLayout {
                            spacing: 6
                            Label {
                                text: qsTr("UnRenPy (Extract & Tweaks)")
                                font.bold: true
                                font.pixelSize: theme.textSize - 1
                                color: theme.foreground
                            }
                            Label {
                                visible: Boolean(root.unren && root.unren.supported)
                                text: qsTr("%1 .rpa · %2 .rpyc · %3/4 tweaks")
                                          .arg(root.unren.rpa_count || 0)
                                          .arg(root.unren.rpyc_count || 0)
                                          .arg(root.unren.active_tweak_count || 0)
                                font.pixelSize: Math.max(10, theme.textSize - 3)
                                color: theme.muted
                            }
                        }
                        Label {
                            Layout.fillWidth: true
                            text: qsTr("Extract .rpa archives, decompile .rpyc scripts, and toggle dev console, quick save, skip, and rollback.")
                            wrapMode: Text.Wrap
                            font.pixelSize: theme.textSize - 2
                            color: theme.muted
                        }
                    }

                    AppButton {
                        text: qsTr("Open UnRenPy…")
                        onClicked: root.openUnrenRequested()
                    }
                }
            }

            // Ren'Py renderer override (Windows/Proton builds)
            RowLayout {
                Layout.fillWidth: true
                visible: root.runner === "proton"
                spacing: 10
                Label {
                    text: qsTr("Ren'Py Renderer")
                    font.pixelSize: theme.textSize - 1
                    color: theme.foreground
                }
                AppComboBox {
                    Layout.preferredWidth: 230
                    implicitHeight: 34
                    model: [
                        { value: "auto", label: qsTr("Auto (ANGLE2 / DXVK)") },
                        { value: "angle2", label: qsTr("ANGLE2 (Direct3D -> DXVK)") },
                        { value: "gl2", label: qsTr("GL2 (OpenGL)") }
                    ]
                    textRole: "label"
                    currentIndex: {
                        const v = (root.game && root.game.renpy_renderer) ? root.game.renpy_renderer : "auto"
                        return v === "angle2" ? 1 : (v === "gl2" ? 2 : 0)
                    }
                    onActivated: function(idx) {
                        const vals = ["auto", "angle2", "gl2"]
                        backend.updateField("renpy_renderer", vals[idx])
                    }
                }
                Item { Layout.fillWidth: true }
            }
        }
    }

    // --- Proton / Windows Runtime ---
    Rectangle {
        Layout.fillWidth: true
        visible: root.runner === "proton"
        implicitHeight: protCol.implicitHeight + 20
        radius: theme.radius
        color: theme.surface
        border.width: 1
        border.color: theme.border

        ColumnLayout {
            id: protCol
            anchors.fill: parent
            anchors.margins: 10
            spacing: 10

            Label {
                text: qsTr("Proton / Windows Runtime")
                font.pixelSize: theme.textSize
                font.bold: true
                color: theme.foreground
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 1
                    Label {
                        text: qsTr("Wine New WoW64 (32-bit Shader Support)")
                        font.bold: true
                        font.pixelSize: theme.textSize - 1
                        color: theme.foreground
                    }
                    Label {
                        Layout.fillWidth: true
                        text: qsTr("Filters 32-bit D3D9/11 titles via 64-bit Vulkan.")
                        wrapMode: Text.Wrap
                        font.pixelSize: theme.textSize - 2
                        color: theme.muted
                    }
                }
                AppSwitch {
                    checked: !root.game || root.game.wow64 !== "0"
                    onToggled: function(val) { backend.updateField("wow64", val ? "1" : "0") }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 1
                    Label {
                        text: qsTr("Native Wayland Driver (PROTON_ENABLE_WAYLAND)")
                        font.bold: true
                        font.pixelSize: theme.textSize - 1
                        color: theme.foreground
                    }
                    Label {
                        Layout.fillWidth: true
                        text: qsTr("Runs Proton directly on Wayland instead of XWayland (skipped under 2x Upscale).")
                        wrapMode: Text.Wrap
                        font.pixelSize: theme.textSize - 2
                        color: theme.muted
                    }
                }
                AppSwitch {
                    checked: Boolean(root.game && root.game.wayland === "1")
                    onToggled: function(val) { backend.updateField("wayland", val ? "1" : "0") }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                Label {
                    text: qsTr("Wine Prefix")
                    font.pixelSize: theme.textSize - 1
                    color: theme.foreground
                }
                AppComboBox {
                    Layout.preferredWidth: 210
                    implicitHeight: 34
                    model: [qsTr("Shared (default)"), qsTr("Isolated per-game")]
                    currentIndex: (root.game && root.game.prefix_mode === "game") ? 1 : 0
                    onActivated: function(idx) {
                        backend.updateField("prefix_mode", idx === 1 ? "game" : "shared")
                    }
                }
                AppButton {
                    text: qsTr("Open Prefix")
                    onClicked: backend.openPrefixFolder()
                }
                Item { Layout.fillWidth: true }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                Label {
                    text: qsTr("Game Locale")
                    font.pixelSize: theme.textSize - 1
                    color: theme.foreground
                }
                AppComboBox {
                    Layout.preferredWidth: 220
                    implicitHeight: 34
                    model: backend.locales
                    labelForItem: function(item) {
                        void translator.language
                        return item === "" ? qsTr("System default") : String(item)
                    }
                    currentIndex: {
                        const cur = (root.game && root.game.lang) ? root.game.lang : ""
                        const idx = backend.locales.indexOf(cur)
                        return idx >= 0 ? idx : 0
                    }
                    onActivated: function(idx) {
                        backend.updateField("lang", backend.locales[idx])
                    }
                }
                Item { Layout.fillWidth: true }
            }
        }
    }

    // --- Native Linux Runtime ---
    Rectangle {
        Layout.fillWidth: true
        visible: root.runner === "native"
        implicitHeight: natCol.implicitHeight + 20
        radius: theme.radius
        color: theme.surface
        border.width: 1
        border.color: theme.border

        ColumnLayout {
            id: natCol
            anchors.fill: parent
            anchors.margins: 10
            spacing: 10

            Label {
                text: qsTr("Native Linux Runtime")
                font.pixelSize: theme.textSize
                font.bold: true
                color: theme.foreground
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 1
                    Label {
                        text: qsTr("Translate OpenGL via Zink")
                        font.bold: true
                        font.pixelSize: theme.textSize - 1
                        color: theme.foreground
                    }
                    Label {
                        Layout.fillWidth: true
                        text: qsTr("Routes OpenGL titles onto Vulkan for shader filtering.")
                        wrapMode: Text.Wrap
                        font.pixelSize: theme.textSize - 2
                        color: theme.muted
                    }
                }
                AppSwitch {
                    checked: !root.game || root.game.gl_mode !== "auto"
                    onToggled: function(val) { backend.updateField("gl_mode", val ? "zink" : "auto") }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                Label {
                    text: qsTr("Game Locale")
                    font.pixelSize: theme.textSize - 1
                    color: theme.foreground
                }
                AppComboBox {
                    Layout.preferredWidth: 220
                    implicitHeight: 34
                    model: backend.locales
                    labelForItem: function(item) {
                        void translator.language
                        return item === "" ? qsTr("System default") : String(item)
                    }
                    currentIndex: {
                        const cur = (root.game && root.game.lang) ? root.game.lang : ""
                        const idx = backend.locales.indexOf(cur)
                        return idx >= 0 ? idx : 0
                    }
                    onActivated: function(idx) {
                        backend.updateField("lang", backend.locales[idx])
                    }
                }
                Item { Layout.fillWidth: true }
            }
        }
    }

    // --- Gamescope input (2x Upscale) ---
    Rectangle {
        Layout.fillWidth: true
        implicitHeight: grabCol.implicitHeight + 20
        radius: theme.radius
        color: theme.surface
        border.width: 1
        border.color: theme.border

        ColumnLayout {
            id: grabCol
            anchors.fill: parent
            anchors.margins: 10
            spacing: 8

            Label {
                text: qsTr("Gamescope Input")
                font.pixelSize: theme.textSize
                font.bold: true
                color: theme.foreground
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 1
                    Label {
                        text: qsTr("Force Grab Cursor")
                        font.bold: true
                        font.pixelSize: theme.textSize - 1
                        color: theme.foreground
                    }
                    Label {
                        Layout.fillWidth: true
                        text: qsTr("Always use relative mouse mode. Fixes menu hover flicker in some games (e.g. KiriKiri visual novels).")
                        wrapMode: Text.Wrap
                        font.pixelSize: theme.textSize - 2
                        color: theme.muted
                    }
                }
                AppSwitch {
                    enabled: root.upscaleOn
                    checked: root.forceGrabCursor
                    onToggled: function(val) { backend.setForceGrabCursor(val) }
                }
            }

            Label {
                Layout.fillWidth: true
                visible: !root.upscaleOn
                text: qsTr("Enable Upscale to change this.")
                font.pixelSize: theme.textSize - 2
                color: theme.muted
            }
        }
    }
}

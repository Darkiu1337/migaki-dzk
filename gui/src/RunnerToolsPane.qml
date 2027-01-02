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
    signal openPrefixToolsRequested()
    signal resetPrefixRequested()
    signal restoreSnapshotRequested(string snapshotId, string snapshotLabel)
    signal deleteSnapshotRequested(string snapshotId, string snapshotLabel)

    property string snapLabelDraft: ""
    property string overridesGid: ""
    property bool syncingOverrides: false
    readonly property var saves: backend.savesState || ({})
    readonly property var saveLocs: saves.locations ? saves.locations : []
    readonly property var saveSnaps: saves.snapshots ? saves.snapshots : []
    readonly property var pfxInfo: backend.prefixInfo || ({})

    function canCommitOverrides() {
        const curGid = (root.game && root.game.gid) ? String(root.game.gid) : ""
        return !syncingOverrides && overridesGid.length > 0 && overridesGid === curGid
    }

    function syncOverrideFields() {
        const gid = (root.game && root.game.gid) ? String(root.game.gid) : ""
        if (gid !== overridesGid)
            snapLabelDraft = ""
        syncingOverrides = true
        overridesGid = gid
        const envVal = (root.game && root.game.launch_env) ? String(root.game.launch_env) : ""
        const argsVal = (root.game && root.game.launch_args) ? String(root.game.launch_args) : ""
        const gsVal = (root.game && root.game.gamescope_args) ? String(root.game.gamescope_args) : ""
        if (protonLaunchEnvField) protonLaunchEnvField.text = envVal
        if (protonLaunchArgsField) protonLaunchArgsField.text = argsVal
        if (nativeLaunchEnvField) nativeLaunchEnvField.text = envVal
        if (nativeLaunchArgsField) nativeLaunchArgsField.text = argsVal
        if (gamescopeArgsField) gamescopeArgsField.text = gsVal
        syncingOverrides = false
    }

    onGameChanged: syncOverrideFields()
    Component.onCompleted: syncOverrideFields()

    function formatBytes(b) {
        const n = Number(b || 0)
        if (!isFinite(n) || n <= 0) return "0 B"
        if (n >= 1073741824) return (n / 1073741824).toFixed(2) + " GB"
        if (n >= 1048576) return (n / 1048576).toFixed(1) + " MB"
        if (n >= 1024) return (n / 1024).toFixed(0) + " KB"
        return n + " B"
    }

    spacing: 10

    readonly property var rpg: (tools && tools.rpgmaker) ? tools.rpgmaker : ({})
    readonly property var rpgDec: (rpg && rpg.decrypter) ? rpg.decrypter : ({})
    readonly property var packageIssues: (rpg && rpg.package_issues) ? rpg.package_issues : []
    readonly property var renpy: (tools && tools.renpy) ? tools.renpy : ({})
    readonly property var unren: (renpy && renpy.unren) ? renpy.unren : ({})
    readonly property bool rpgSupported: Boolean(rpg.supported)
    readonly property bool renpySupported: Boolean(renpy.supported)
    readonly property string runner: (game && game.runner) ? game.runner : "proton"
    readonly property bool upscaleOn: Boolean(game && game.upscale === "1")
    readonly property bool hudOn: Boolean(game && game.hud === "1")
    readonly property var hudDefaults: {
        const toggles = (backend.appMeta && backend.appMeta.hud_toggles) ? backend.appMeta.hud_toggles : null
        if (toggles && toggles.length > 0) {
            const out = {}
            for (let i = 0; i < toggles.length; ++i)
                out[toggles[i].field] = Boolean(toggles[i].default)
            return out
        }
        return ({
            hud_fps: true, hud_frametime: true, hud_graph: true,
            hud_gpu: true, hud_cpu: true, hud_ram: false, hud_vram: false,
            hud_temp: false, hud_power: false
        })
    }
    readonly property bool forceGrabCursor: Boolean(game &&
        String(game.gamescope_args || "").split(/\s+/).indexOf("--force-grab-cursor") !== -1)

    // Package manifest health (RPG Maker)
    Rectangle {
        Layout.fillWidth: true
        visible: root.rpgSupported && root.packageIssues.length > 0
        implicitHeight: pkgRow.implicitHeight + 16
        radius: theme.panelRadius
        color: Qt.rgba(theme.warning.r, theme.warning.g, theme.warning.b, 0.12)
        border.width: 1
        border.color: Qt.rgba(theme.warning.r, theme.warning.g, theme.warning.b, 0.45)

        RowLayout {
            id: pkgRow
            anchors.fill: parent
            anchors.margins: 8
            spacing: 8
            ColumnLayout {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                spacing: 2
                RowLayout {
                    spacing: 6
                    Label { text: "package.json"; font.weight: Font.DemiBold; font.pixelSize: theme.textSize - 1; color: theme.foreground }
                    Label { text: qsTr("Needs repair"); font.pixelSize: theme.textSize - 2; font.weight: Font.DemiBold; color: theme.warning }
                }
                Label {
                    Layout.fillWidth: true
                    text: root.packageIssues.length > 0 ? String(root.packageIssues[0]) : ""
                    elide: Text.ElideRight
                    font.pixelSize: theme.textSize - 2
                    color: theme.muted
                }
            }
            AppButton {
                text: qsTr("Fix package.json")
                enabled: !backend.toolsBusy
                onClicked: backend.fixRpgPackage()
            }
        }
    }

    // --- MangoHud helpers (flags mirror core/commands.py defaults) ---
    function hudFlag(key, fallback) {
        const v = game ? game[key] : undefined
        if (v === undefined || v === null || v === "")
            return fallback
        return String(v) !== "0"
    }

    readonly property var hudFontSizeModel: ["16", "20", "24", "28", "32"]
    readonly property var hudPositionKeys: ["top-left", "top-right", "bottom-left", "bottom-right"]
    readonly property var hudPresetKeys: ["minimal", "standard", "detailed"]
    readonly property var renpyRendererValues: ["auto", "angle2", "gl2"]

    readonly property var hudToggleItems: {
        void translator.language
        return [
            { key: "hud_fps", label: qsTr("FPS"), dflt: root.hudDefaults.hud_fps },
            { key: "hud_frametime", label: qsTr("Frametime"), dflt: root.hudDefaults.hud_frametime },
            { key: "hud_graph", label: qsTr("Graph"), dflt: root.hudDefaults.hud_graph },
            { key: "hud_gpu", label: qsTr("GPU"), dflt: root.hudDefaults.hud_gpu },
            { key: "hud_cpu", label: qsTr("CPU"), dflt: root.hudDefaults.hud_cpu },
            { key: "hud_ram", label: qsTr("RAM"), dflt: root.hudDefaults.hud_ram },
            { key: "hud_vram", label: qsTr("VRAM"), dflt: root.hudDefaults.hud_vram },
            { key: "hud_temp", label: qsTr("Temps"), dflt: root.hudDefaults.hud_temp },
            { key: "hud_power", label: qsTr("Power"), dflt: root.hudDefaults.hud_power }
        ]
    }

    readonly property var hudPresetItems: {
        void translator.language
        return [
            { key: "minimal", label: qsTr("Minimal") },
            { key: "standard", label: qsTr("Standard") },
            { key: "detailed", label: qsTr("Detailed") }
        ]
    }

    function hudPresetValues(name) {
        if (name === "minimal") {
            return { hud_fps: "1", hud_frametime: "0", hud_graph: "0",
                     hud_gpu: "0", hud_cpu: "0", hud_ram: "0", hud_vram: "0",
                     hud_temp: "0", hud_power: "0" }
        }
        if (name === "detailed") {
            return { hud_fps: "1", hud_frametime: "1", hud_graph: "1",
                     hud_gpu: "1", hud_cpu: "1", hud_ram: "1", hud_vram: "1",
                     hud_temp: "1", hud_power: "1" }
        }
        return { hud_fps: "1", hud_frametime: "1", hud_graph: "1",
                 hud_gpu: "1", hud_cpu: "1", hud_ram: "0", hud_vram: "0",
                 hud_temp: "0", hud_power: "0" }
    }

    function applyHudPreset(name) {
        backend.updateFields(hudPresetValues(name))
    }

    readonly property string hudPreset: {
        const names = root.hudPresetKeys
        for (let i = 0; i < names.length; ++i) {
            const vals = hudPresetValues(names[i])
            let match = true
            for (const key in vals) {
                if (hudFlag(key, root.hudDefaults[key]) !== (vals[key] === "1")) {
                    match = false
                    break
                }
            }
            if (match)
                return names[i]
        }
        return "custom"
    }

    readonly property var hudPositionItems: {
        void translator.language
        return [
            { label: qsTr("Top left") },
            { label: qsTr("Top right") },
            { label: qsTr("Bottom left") },
            { label: qsTr("Bottom right") }
        ]
    }

    readonly property var hudBackgroundItems: {
        void translator.language
        return [
            { value: "0", label: qsTr("Transparent") },
            { value: "0.25", label: qsTr("Subtle") },
            { value: "0.5", label: qsTr("Medium") },
            { value: "0.75", label: qsTr("Strong") }
        ]
    }

    readonly property var renpyRendererItems: {
        void translator.language
        return [
            { value: "auto", label: qsTr("Auto (ANGLE2 / DXVK)") },
            { value: "angle2", label: qsTr("ANGLE2 (Direct3D -> DXVK)") },
            { value: "gl2", label: qsTr("GL2 (OpenGL)") }
        ]
    }

    readonly property var winePrefixItems: {
        void translator.language
        return [qsTr("Shared (default)"), qsTr("Isolated per-game")]
    }

    readonly property var dxvkAfItems: {
        void translator.language
        return [
            { value: "off", label: qsTr("Game default") },
            { value: "4", label: "4x" },
            { value: "8", label: "8x" },
            { value: "16", label: "16x" }
        ]
    }

    // --- MangoHud Overlay (cross-runner performance HUD) ---
    Rectangle {
        id: hudCard
        objectName: "mangoHudCard"
        Layout.fillWidth: true
        implicitHeight: hudCol.implicitHeight + 20
        radius: theme.panelRadius
        color: theme.surface
        border.width: 1
        border.color: root.hudOn
                      ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.45)
                      : theme.borderSubtle

        ColumnLayout {
            id: hudCol
            anchors.fill: parent
            anchors.margins: 10
            spacing: 8

            RowLayout {
                Layout.fillWidth: true
                spacing: 10

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 1
                    Label {
                        text: qsTr("MangoHud Overlay")
                        font.pixelSize: theme.textSize
                        font.weight: Font.DemiBold
                        color: theme.foreground
                    }
                    Label {
                        Layout.fillWidth: true
                        text: qsTr("Performance overlay for every runner: FPS, frametime graph, GPU/CPU load, and memory.")
                        wrapMode: Text.Wrap
                        font.pixelSize: theme.textSize - 2
                        color: theme.muted
                    }
                }

                AppSwitch {
                    objectName: "mangoHudSwitch"
                    label: qsTr("MangoHud Overlay")
                    checked: root.hudOn
                    onToggled: function(val) { backend.updateField("hud", val ? "1" : "0") }
                }
            }

            Label {
                Layout.fillWidth: true
                visible: !root.hudOn
                text: qsTr("Enable to configure presets, metrics, position, and styling.")
                wrapMode: Text.Wrap
                font.pixelSize: theme.textSize - 2
                color: theme.muted
            }

            // Configurable submenu: only relevant while the overlay is enabled.
            Rectangle {
                Layout.fillWidth: true
                visible: root.hudOn
                implicitHeight: hudOpts.implicitHeight + 16
                radius: theme.controlRadius
                color: theme.background
                border.width: 1
                border.color: theme.border

                ColumnLayout {
                    id: hudOpts
                    anchors.fill: parent
                    anchors.margins: 8
                    spacing: 8

                    // Quick presets (set the toggles below in one click)
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6

                        Label {
                            text: qsTr("Preset")
                            font.pixelSize: theme.textSize - 2
                            font.weight: Font.DemiBold
                            color: theme.muted
                        }

                        Repeater {
                            model: root.hudPresetItems
                            Rectangle {
                                id: hudPresetChip
                                required property var modelData
                                readonly property bool sel: root.hudPreset === modelData.key
                                implicitWidth: presetLbl.implicitWidth + 16
                                implicitHeight: 24
                                radius: Math.max(3, theme.controlRadius - 2)
                                color: sel ? theme.accent
                                           : (presetHover.hovered ? theme.surfaceHover
                                                                  : Qt.rgba(theme.foreground.r, theme.foreground.g, theme.foreground.b, 0))
                                border.width: hudPresetChip.activeFocus ? 2 : 1
                                border.color: hudPresetChip.activeFocus
                                              ? theme.accent
                                              : (sel ? theme.accent : theme.border)
                                activeFocusOnTab: true
                                Accessible.role: Accessible.RadioButton
                                Accessible.name: presetLbl.text
                                Accessible.checked: sel
                                Accessible.focusable: true
                                Keys.onReturnPressed: function(event) {
                                    root.applyHudPreset(modelData.key)
                                    event.accepted = true
                                }
                                Keys.onEnterPressed: function(event) {
                                    root.applyHudPreset(modelData.key)
                                    event.accepted = true
                                }
                                Keys.onSpacePressed: function(event) {
                                    root.applyHudPreset(modelData.key)
                                    event.accepted = true
                                }
                                HoverHandler { id: presetHover; cursorShape: Qt.PointingHandCursor }
                                TapHandler {
                                    onTapped: {
                                        hudPresetChip.forceActiveFocus()
                                        root.applyHudPreset(modelData.key)
                                    }
                                }
                                Label {
                                    id: presetLbl
                                    anchors.centerIn: parent
                                    text: modelData.label
                                    font.pixelSize: theme.textSize - 2
                                    font.weight: sel ? Font.DemiBold : Font.Medium
                                    color: sel ? theme.accentForeground
                                               : (presetHover.hovered ? theme.foreground : theme.muted)
                                }
                            }
                        }

                        Item { Layout.fillWidth: true }
                    }

                    // Individual data rows shown in the overlay
                    Flow {
                        Layout.fillWidth: true
                        spacing: 6

                        Repeater {
                            model: root.hudToggleItems
                            Rectangle {
                                id: hudToggleChip
                                required property var modelData
                                readonly property bool on: root.hudFlag(modelData.key, modelData.dflt)
                                readonly property bool toggling: on
                                implicitWidth: toggleLbl.implicitWidth + 18
                                implicitHeight: 24
                                radius: Math.max(3, theme.controlRadius - 2)
                                color: on ? theme.accent : (toggleHover.hovered ? theme.surfaceElevatedHover : theme.surfaceElevated)
                                border.width: hudToggleChip.activeFocus ? 2 : 1
                                border.color: hudToggleChip.activeFocus
                                              ? theme.accent
                                              : (on ? theme.accent : theme.border)
                                activeFocusOnTab: true
                                Accessible.role: Accessible.CheckBox
                                Accessible.name: toggleLbl.text
                                Accessible.checked: on
                                Accessible.focusable: true
                                Keys.onReturnPressed: function(event) {
                                    backend.updateField(modelData.key, toggling ? "0" : "1")
                                    event.accepted = true
                                }
                                Keys.onEnterPressed: function(event) {
                                    backend.updateField(modelData.key, toggling ? "0" : "1")
                                    event.accepted = true
                                }
                                Keys.onSpacePressed: function(event) {
                                    backend.updateField(modelData.key, toggling ? "0" : "1")
                                    event.accepted = true
                                }
                                HoverHandler { id: toggleHover; cursorShape: Qt.PointingHandCursor }
                                TapHandler {
                                    onTapped: {
                                        hudToggleChip.forceActiveFocus()
                                        backend.updateField(modelData.key, toggling ? "0" : "1")
                                    }
                                }
                                Label {
                                    id: toggleLbl
                                    anchors.centerIn: parent
                                    text: modelData.label
                                    font.pixelSize: theme.textSize - 2
                                    font.weight: on ? Font.DemiBold : Font.Medium
                                    color: on ? theme.accentForeground
                                              : (toggleHover.hovered ? theme.foreground : theme.muted)
                                }
                            }
                        }
                    }

                    // Placement and styling
                    Flow {
                        Layout.fillWidth: true
                        spacing: 10

                        RowLayout {
                            spacing: 6
                            Label {
                                text: qsTr("Position")
                                font.pixelSize: theme.textSize - 2
                                color: theme.muted
                            }
                            AppComboBox {
                                Layout.preferredWidth: 128
                                implicitHeight: 32
                                model: root.hudPositionItems
                                textRole: "label"
                                currentIndex: {
                                    const cur = (root.game && root.game.hud_position) ? root.game.hud_position : "top-left"
                                    const idx = root.hudPositionKeys.indexOf(cur)
                                    return idx >= 0 ? idx : 0
                                }
                                onActivated: function(idx) {
                                    backend.updateField("hud_position", root.hudPositionKeys[idx])
                                }
                            }
                        }

                        RowLayout {
                            spacing: 6
                            Label {
                                text: qsTr("Font")
                                font.pixelSize: theme.textSize - 2
                                color: theme.muted
                            }
                            AppComboBox {
                                Layout.preferredWidth: 76
                                implicitHeight: 32
                                model: root.hudFontSizeModel
                                currentIndex: {
                                    const idx = root.hudFontSizeModel.indexOf((root.game && root.game.hud_font_size)
                                                                              ? String(root.game.hud_font_size) : "24")
                                    return idx >= 0 ? idx : 2
                                }
                                onActivated: function(idx) {
                                    backend.updateField("hud_font_size", root.hudFontSizeModel[idx])
                                }
                            }
                        }

                        RowLayout {
                            spacing: 6
                            Label {
                                text: qsTr("Background")
                                font.pixelSize: theme.textSize - 2
                                color: theme.muted
                            }
                            AppComboBox {
                                Layout.preferredWidth: 132
                                implicitHeight: 32
                                model: root.hudBackgroundItems
                                textRole: "label"
                                currentIndex: {
                                    const m = root.hudBackgroundItems
                                    const cur = (root.game && root.game.hud_bg_alpha) ? String(root.game.hud_bg_alpha) : "0.5"
                                    for (let i = 0; i < m.length; ++i) {
                                        if (m[i].value === cur)
                                            return i
                                    }
                                    return 2
                                }
                                onActivated: function(idx) {
                                    backend.updateField("hud_bg_alpha", root.hudBackgroundItems[idx].value)
                                }
                            }
                        }
                    }

                    // Raw MANGOHUD_CONFIG passthrough for anything not exposed above.
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8

                        Label {
                            text: qsTr("Extra options")
                            font.pixelSize: theme.textSize - 2
                            color: theme.muted
                        }
                        AppTextField {
                            Layout.fillWidth: true
                            implicitHeight: 32
                            placeholderText: qsTr("e.g. custom_text=VN, round_corners=6")
                            text: (root.game && root.game.hud_extra) ? root.game.hud_extra : ""
                            onEditingFinished: {
                                if (!root.canCommitOverrides())
                                    return
                                backend.updateField("hud_extra", text.trim())
                            }
                        }
                    }

                    Label {
                        Layout.fillWidth: true
                        text: qsTr("Raw MANGOHUD_CONFIG options. Changes apply on the next launch.")
                        wrapMode: Text.Wrap
                        font.pixelSize: Math.max(10, theme.textSize - 3)
                        color: theme.muted
                    }
                }
            }
        }
    }

    // --- RPG Maker MV / MZ Tools ---
    Rectangle {
        Layout.fillWidth: true
        visible: root.rpgSupported
        implicitHeight: rpgCol.implicitHeight + 20
        radius: theme.panelRadius
        color: theme.surface
        border.width: 1
        border.color: theme.borderSubtle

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
                    font.weight: Font.DemiBold
                    color: theme.foreground
                }
                Item { Layout.fillWidth: true }
                BusyIndicator {
                    visible: backend.toolsBusy
                    running: visible && root.visible && backend.toolsBusy
                    Layout.preferredWidth: 16
                    Layout.preferredHeight: 16
                }
            }

            // Hide Textbox (H)
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: hideRow.implicitHeight + 12
                radius: theme.controlRadius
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
                            font.weight: Font.DemiBold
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
                        label: qsTr("Hide Textbox (H key)")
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
                radius: theme.controlRadius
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
                            font.weight: Font.DemiBold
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
                        label: qsTr("Disable Alt / Alt+Tab Skip")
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
                radius: theme.controlRadius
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
                            font.weight: Font.DemiBold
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
                        label: qsTr("100 Manual Save Slots")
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
                radius: theme.controlRadius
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
                                font.weight: Font.DemiBold
                                font.pixelSize: theme.textSize - 1
                                color: theme.foreground
                            }
                            Label {
                                visible: Boolean(backend.rpgEditor && backend.rpgEditor.connected)
                                text: qsTr("● Connected")
                                font.weight: Font.DemiBold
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
                        label: qsTr("Live Editor & Trainer (F7)")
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
                radius: theme.controlRadius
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
                                font.weight: Font.DemiBold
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
        }
    }

    // --- Ren'Py Mods & Tools ---
    Rectangle {
        Layout.fillWidth: true
        visible: root.renpySupported
        implicitHeight: rpCol.implicitHeight + 20
        radius: theme.panelRadius
        color: theme.surface
        border.width: 1
        border.color: theme.borderSubtle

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
                    font.weight: Font.DemiBold
                    color: theme.foreground
                }
                Item { Layout.fillWidth: true }
                BusyIndicator {
                    visible: backend.toolsBusy
                    running: visible && root.visible && backend.toolsBusy
                    Layout.preferredWidth: 16
                    Layout.preferredHeight: 16
                }
            }

            // Universal Ren'Py Mod (URM)
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: urmRow.implicitHeight + 12
                radius: theme.controlRadius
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
                                font.weight: Font.DemiBold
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
                        label: qsTr("Universal Ren'Py Mod (URM)")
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
                radius: theme.controlRadius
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
                                font.weight: Font.DemiBold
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
                            label: qsTr("Live Textbox Editor (Shift+T / F8)")
                            enabled: !backend.toolsBusy
                            checked: Boolean(root.renpy.textbox && root.renpy.textbox.active)
                            onToggled: function(val) { backend.toggleTool("renpy_textbox", val) }
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        visible: Boolean(root.renpy.textbox && root.renpy.textbox.existing_settings && root.renpy.textbox.existing_settings.detected)
                        implicitHeight: warnLbl.implicitHeight + 10
                        radius: theme.controlRadius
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
                radius: theme.controlRadius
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
                                font.weight: Font.DemiBold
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
            GridLayout {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                visible: root.runner === "proton"
                columns: root.width < 460 ? 1 : 2
                columnSpacing: 10
                rowSpacing: 6
                Label {
                    text: qsTr("Ren'Py Renderer")
                    font.pixelSize: theme.textSize - 1
                    color: theme.foreground
                }
                AppComboBox {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    Layout.maximumWidth: 260
                    implicitHeight: 34
                    model: root.renpyRendererItems
                    textRole: "label"
                    currentIndex: {
                        const v = (root.game && root.game.renpy_renderer) ? root.game.renpy_renderer : "auto"
                        return v === "angle2" ? 1 : (v === "gl2" ? 2 : 0)
                    }
                    onActivated: function(idx) {
                        backend.updateField("renpy_renderer", root.renpyRendererValues[idx])
                    }
                }
            }
        }
    }

    // --- Proton / Windows Runtime ---
    Rectangle {
        Layout.fillWidth: true
        visible: root.runner === "proton"
        implicitHeight: protCol.implicitHeight + 20
        radius: theme.panelRadius
        color: theme.surface
        border.width: 1
        border.color: theme.borderSubtle

        ColumnLayout {
            id: protCol
            anchors.fill: parent
            anchors.margins: 10
            spacing: 10

            Label {
                text: qsTr("Proton / Windows Runtime")
                font.pixelSize: theme.textSize
                font.weight: Font.DemiBold
                color: theme.foreground
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 1
                    Label {
                        text: qsTr("Wine WoW64 (32-bit Shader Support)")
                        font.weight: Font.DemiBold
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
                    label: qsTr("Wine WoW64 (32-bit Shader Support)")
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
                        font.weight: Font.DemiBold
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
                    label: qsTr("Native Wayland Driver (PROTON_ENABLE_WAYLAND)")
                    checked: Boolean(root.game && root.game.wayland === "1")
                    onToggled: function(val) { backend.updateField("wayland", val ? "1" : "0") }
                }
            }

            GridLayout {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                columns: root.width < 460 ? 1 : 2
                columnSpacing: 10
                rowSpacing: 6
                Label {
                    text: qsTr("Wine Prefix")
                    font.pixelSize: theme.textSize - 1
                    color: theme.foreground
                }
                Flow {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    spacing: 8
                    AppComboBox {
                        width: root.width < 460 ? Math.min(260, parent.width) : Math.min(220, Math.max(120, parent.width - 120))
                        implicitHeight: 34
                        model: root.winePrefixItems
                        currentIndex: (root.game && root.game.prefix_mode === "game") ? 1 : 0
                        onActivated: function(idx) {
                            backend.updateField("prefix_mode", idx === 1 ? "game" : "shared")
                        }
                    }
                    AppButton {
                        text: qsTr("Open Prefix")
                        onClicked: backend.openPrefixFolder()
                    }
                }

                Label {
                    text: qsTr("Proton Version")
                    font.pixelSize: theme.textSize - 1
                    color: theme.foreground
                }
                AppComboBox {
                    objectName: "gameProtonCombo"
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    Layout.maximumWidth: 320
                    implicitHeight: 34
                    readonly property var items: {
                        void translator.language
                        const out = [{ label: qsTr("Global default"), value: "" }]
                        const list = backend.protons || []
                        for (let i = 0; i < list.length; ++i) {
                            const lbl = String(list[i].label || "")
                            const val = String(list[i].value || "")
                            out.push({
                                label: val === "" ? qsTr("umu-managed (UMU-Proton)") : lbl,
                                value: val === "" ? "umu" : val
                            })
                        }
                        return out
                    }
                    model: items
                    textRole: "label"
                    currentIndex: {
                        const cur = (root.game && root.game.proton) ? String(root.game.proton) : ""
                        for (let i = 0; i < items.length; ++i)
                            if (items[i].value === cur) return i
                        return 0
                    }
                    onActivated: function(idx) {
                        if (idx >= 0 && idx < items.length)
                            backend.updateField("proton", items[idx].value)
                    }
                }

                Label {
                    text: qsTr("Anisotropic Filtering (DXVK)")
                    font.pixelSize: theme.textSize - 1
                    color: theme.foreground
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    spacing: 2
                    AppComboBox {
                        objectName: "dxvkAfCombo"
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        Layout.maximumWidth: 260
                        implicitHeight: 34
                        model: root.dxvkAfItems
                        textRole: "label"
                        currentIndex: {
                            const cur = (root.game && root.game.dxvk_af) ? String(root.game.dxvk_af) : "off"
                            for (let i = 0; i < root.dxvkAfItems.length; ++i)
                                if (root.dxvkAfItems[i].value === cur) return i
                            return 0
                        }
                        onActivated: function(idx) {
                            if (idx >= 0 && idx < root.dxvkAfItems.length)
                                backend.updateField("dxvk_af", root.dxvkAfItems[idx].value)
                        }
                    }
                    Label {
                        Layout.fillWidth: true
                        wrapMode: Text.Wrap
                        font.pixelSize: Math.max(10, theme.textSize - 3)
                        color: theme.muted
                        text: qsTr("Sharpens oblique 3D textures at near-zero cost (D3D9/D3D11).")
                    }
                }
            }

            // Prefix Tools row (E3)
            Rectangle {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                implicitHeight: pfxRow.implicitHeight + 16
                radius: theme.controlRadius
                color: theme.background
                border.width: 1
                border.color: theme.border

                ColumnLayout {
                    id: pfxRow
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.margins: 8
                    spacing: 6
                    RowLayout {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        spacing: 8
                        Label {
                            text: qsTr("Prefix Tools")
                            font.weight: Font.DemiBold
                            font.pixelSize: theme.textSize - 1
                            color: theme.foreground
                        }
                        Label {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            elide: Text.ElideRight
                            font.pixelSize: theme.textSize - 2
                            color: theme.muted
                            text: backend.prefixBusy
                                  ? qsTr("Inspecting prefix…")
                                  : (root.pfxInfo.exists
                                     ? qsTr("%1 · %2").arg(String(root.pfxInfo.mode || "shared")).arg(root.formatBytes(root.pfxInfo.size_bytes))
                                     : qsTr("Not created yet — launches create it automatically."))
                        }
                    }
                    Flow {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        spacing: 6
                        AppButton {
                            compact: true
                            enabled: !backend.prefixToolRunning && Boolean(root.pfxInfo.umu_available !== false)
                            text: qsTr("Open winecfg")
                            onClicked: backend.runPrefixWinecfg()
                        }
                        AppButton {
                            compact: true
                            objectName: "openWinetricksBtn"
                            text: qsTr("Winetricks…")
                            onClicked: root.openPrefixToolsRequested()
                        }
                        AppButton {
                            compact: true
                            danger: true
                            visible: Boolean(root.pfxInfo.can_reset)
                            enabled: !backend.prefixToolRunning && !backend.prefixBusy
                            text: qsTr("Reset Prefix")
                            onClicked: root.resetPrefixRequested()
                        }
                    }
                }
            }

            // Per-game Environment Variables & Launch Arguments (E1)
            ColumnLayout {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                spacing: 4
                Label {
                    text: qsTr("Environment Variables")
                    font.pixelSize: theme.textSize - 1
                    color: theme.foreground
                }
                Rectangle {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    Layout.preferredHeight: 58
                    Layout.minimumHeight: 58
                    Layout.maximumHeight: 58
                    radius: theme.controlRadius
                    color: theme.surfaceRecessed
                    border.width: 1
                    border.color: protonLaunchEnvField.activeFocus ? theme.accent : theme.borderStrong
                    clip: true

                    Flickable {
                        anchors.fill: parent
                        anchors.margins: 6
                        contentWidth: width
                        contentHeight: Math.max(height, protonLaunchEnvField.contentHeight)
                        clip: true
                        boundsBehavior: Flickable.StopAtBounds

                        Label {
                            anchors.left: parent.left
                            anchors.top: parent.top
                            visible: protonLaunchEnvField.text.length === 0
                            text: "KEY=VALUE"
                            font.family: theme.monoFont
                            font.pixelSize: theme.textSize - 2
                            color: theme.muted
                        }

                        TextEdit {
                            id: protonLaunchEnvField
                            objectName: "protonLaunchEnvField"
                            width: parent.width
                            height: Math.max(parent.height, contentHeight)
                            wrapMode: TextEdit.Wrap
                            selectByMouse: true
                            Accessible.role: Accessible.EditableText
                            Accessible.name: qsTr("Environment Variables")
                            font.family: theme.monoFont
                            font.pixelSize: theme.textSize - 2
                            color: theme.foreground
                            selectionColor: theme.accent
                            selectedTextColor: theme.accentForeground
                            text: (root.game && root.game.launch_env) ? String(root.game.launch_env) : ""
                            onActiveFocusChanged: {
                                if (!root.canCommitOverrides())
                                    return
                                if (!activeFocus && text !== String((root.game && root.game.launch_env) || "")) {
                                    if (!backend.updateField("launch_env", text))
                                        text = String((root.game && root.game.launch_env) || "")
                                }
                            }
                        }
                    }
                }
                Label {
                    Layout.fillWidth: true
                    text: qsTr("Plain text; do not store secrets.")
                    font.pixelSize: Math.max(10, theme.textSize - 3)
                    color: theme.muted
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 4
                Label {
                    text: qsTr("Launch Arguments")
                    font.pixelSize: theme.textSize - 1
                    color: theme.foreground
                }
                AppTextField {
                    id: protonLaunchArgsField
                    objectName: "protonLaunchArgsField"
                    Layout.fillWidth: true
                    implicitHeight: 34
                    font.family: theme.monoFont
                    font.pixelSize: theme.textSize - 2
                    accessibleLabel: qsTr("Launch Arguments")
                    placeholderText: "-windowed --skip-intro"
                    text: (root.game && root.game.launch_args) ? String(root.game.launch_args) : ""
                    onEditingFinished: {
                        if (!root.canCommitOverrides())
                            return
                        if (text !== String((root.game && root.game.launch_args) || "")) {
                            if (!backend.updateField("launch_args", text))
                                text = String((root.game && root.game.launch_args) || "")
                        }
                    }
                }
            }

            GridLayout {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                columns: root.width < 460 ? 1 : 2
                columnSpacing: 10
                rowSpacing: 6
                Label {
                    text: qsTr("Game Locale")
                    font.pixelSize: theme.textSize - 1
                    color: theme.foreground
                }
                AppComboBox {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    Layout.maximumWidth: 260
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
            }
        }
    }

    // --- Native Linux Runtime ---
    Rectangle {
        Layout.fillWidth: true
        visible: root.runner === "native"
        implicitHeight: natCol.implicitHeight + 20
        radius: theme.panelRadius
        color: theme.surface
        border.width: 1
        border.color: theme.borderSubtle

        ColumnLayout {
            id: natCol
            anchors.fill: parent
            anchors.margins: 10
            spacing: 10

            Label {
                text: qsTr("Native Linux Runtime")
                font.pixelSize: theme.textSize
                font.weight: Font.DemiBold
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
                        font.weight: Font.DemiBold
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
                    label: qsTr("Translate OpenGL via Zink")
                    checked: !root.game || root.game.gl_mode !== "auto"
                    onToggled: function(val) { backend.updateField("gl_mode", val ? "zink" : "auto") }
                }
            }

            GridLayout {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                columns: root.width < 460 ? 1 : 2
                columnSpacing: 10
                rowSpacing: 6
                Label {
                    text: qsTr("Game Locale")
                    font.pixelSize: theme.textSize - 1
                    color: theme.foreground
                }
                AppComboBox {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    Layout.maximumWidth: 260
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
            }

            ColumnLayout {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                spacing: 4
                Label {
                    text: qsTr("Environment Variables")
                    font.pixelSize: theme.textSize - 1
                    color: theme.foreground
                }
                Rectangle {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    Layout.preferredHeight: 58
                    Layout.minimumHeight: 58
                    Layout.maximumHeight: 58
                    radius: theme.controlRadius
                    color: theme.surfaceRecessed
                    border.width: 1
                    border.color: nativeLaunchEnvField.activeFocus ? theme.accent : theme.borderStrong
                    clip: true

                    Flickable {
                        anchors.fill: parent
                        anchors.margins: 6
                        contentWidth: width
                        contentHeight: Math.max(height, nativeLaunchEnvField.contentHeight)
                        clip: true
                        boundsBehavior: Flickable.StopAtBounds

                        Label {
                            anchors.left: parent.left
                            anchors.top: parent.top
                            visible: nativeLaunchEnvField.text.length === 0
                            text: "KEY=VALUE"
                            font.family: theme.monoFont
                            font.pixelSize: theme.textSize - 2
                            color: theme.muted
                        }

                        TextEdit {
                            id: nativeLaunchEnvField
                            objectName: "nativeLaunchEnvField"
                            width: parent.width
                            height: Math.max(parent.height, contentHeight)
                            wrapMode: TextEdit.Wrap
                            selectByMouse: true
                            Accessible.role: Accessible.EditableText
                            Accessible.name: qsTr("Environment Variables")
                            font.family: theme.monoFont
                            font.pixelSize: theme.textSize - 2
                            color: theme.foreground
                            selectionColor: theme.accent
                            selectedTextColor: theme.accentForeground
                            text: (root.game && root.game.launch_env) ? String(root.game.launch_env) : ""
                            onActiveFocusChanged: {
                                if (!root.canCommitOverrides())
                                    return
                                if (!activeFocus && text !== String((root.game && root.game.launch_env) || "")) {
                                    if (!backend.updateField("launch_env", text))
                                        text = String((root.game && root.game.launch_env) || "")
                                }
                            }
                        }
                    }
                }
                Label {
                    Layout.fillWidth: true
                    text: qsTr("Plain text; do not store secrets.")
                    font.pixelSize: Math.max(10, theme.textSize - 3)
                    color: theme.muted
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 4
                Label {
                    text: qsTr("Launch Arguments")
                    font.pixelSize: theme.textSize - 1
                    color: theme.foreground
                }
                AppTextField {
                    id: nativeLaunchArgsField
                    objectName: "nativeLaunchArgsField"
                    Layout.fillWidth: true
                    implicitHeight: 34
                    font.family: theme.monoFont
                    font.pixelSize: theme.textSize - 2
                    accessibleLabel: qsTr("Launch Arguments")
                    placeholderText: "-windowed --skip-intro"
                    text: (root.game && root.game.launch_args) ? String(root.game.launch_args) : ""
                    onEditingFinished: {
                        if (!root.canCommitOverrides())
                            return
                        if (text !== String((root.game && root.game.launch_args) || "")) {
                            if (!backend.updateField("launch_args", text))
                                text = String((root.game && root.game.launch_args) || "")
                        }
                    }
                }
            }
        }
    }

    // --- Gamescope input (2x Upscale) ---
    Rectangle {
        Layout.fillWidth: true
        implicitHeight: grabCol.implicitHeight + 20
        radius: theme.panelRadius
        color: theme.surface
        border.width: 1
        border.color: theme.borderSubtle

        ColumnLayout {
            id: grabCol
            anchors.fill: parent
            anchors.margins: 10
            spacing: 8

            Label {
                text: qsTr("Gamescope Input")
                font.pixelSize: theme.textSize
                font.weight: Font.DemiBold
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
                        font.weight: Font.DemiBold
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
                    label: qsTr("Force Grab Cursor")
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

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 4
                Label {
                    text: qsTr("Extra Gamescope Flags")
                    font.pixelSize: theme.textSize - 1
                    color: theme.foreground
                }
                AppTextField {
                    id: gamescopeArgsField
                    objectName: "gamescopeArgsField"
                    Layout.fillWidth: true
                    implicitHeight: 34
                    font.family: theme.monoFont
                    font.pixelSize: theme.textSize - 2
                    accessibleLabel: qsTr("Extra Gamescope Flags")
                    placeholderText: "--force-grab-cursor"
                    enabled: root.upscaleOn
                    text: (root.game && root.game.gamescope_args) ? String(root.game.gamescope_args) : ""
                    onEditingFinished: {
                        if (!root.canCommitOverrides())
                            return
                        if (text.trim() !== String((root.game && root.game.gamescope_args) || "").trim()) {
                            if (!backend.setGamescopeArgs(text))
                                text = String((root.game && root.game.gamescope_args) || "")
                        }
                    }
                }
            }
        }
    }

    // --- Saves & Snapshots (E2) ---
    Rectangle {
        id: savesCard
        objectName: "savesCard"
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        implicitHeight: savesCol.implicitHeight + 20
        radius: theme.panelRadius
        color: theme.surface
        border.width: 1
        border.color: theme.borderSubtle

        ColumnLayout {
            id: savesCol
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.margins: 10
            spacing: 8

            RowLayout {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                spacing: 8
                Label {
                    Layout.fillWidth: true
                    text: qsTr("Saves & Snapshots")
                    font.pixelSize: theme.textSize
                    font.weight: Font.DemiBold
                    color: theme.foreground
                }
                AppButton {
                    compact: true
                    iconName: "refresh"
                    enabled: !backend.savesBusy
                    text: qsTr("Refresh")
                    onClicked: backend.refreshSaves()
                }
            }

            Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                font.pixelSize: theme.textSize - 2
                color: theme.muted
                text: backend.savesBusy
                      ? qsTr("Checking saves…")
                      : (Number(root.saves.total_files || 0) > 0
                         ? qsTr("%1 file(s) · %2 · %3 location(s)")
                               .arg(Number(root.saves.total_files || 0))
                               .arg(root.formatBytes(root.saves.total_bytes))
                               .arg(root.saveLocs.length)
                         : qsTr("No save files detected."))
            }

            Flow {
                Layout.fillWidth: true
                spacing: 6
                AppButton {
                    compact: true
                    iconName: "folder"
                    enabled: Boolean(root.saves.primary_dir)
                    text: qsTr("Open Folder")
                    onClicked: backend.openSaveFolder()
                }
                AppButton {
                    compact: true
                    text: qsTr("Set Save Folder…")
                    onClicked: backend.browseCustomSavePath()
                }
                AppButton {
                    compact: true
                    ghost: true
                    visible: Boolean(root.game && root.game.save_path)
                    text: qsTr("Clear")
                    onClicked: backend.clearCustomSavePath()
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 6
                AppTextField {
                    objectName: "snapshotLabelField"
                    Layout.fillWidth: true
                    implicitHeight: 32
                    accessibleLabel: qsTr("Snapshot label")
                    placeholderText: qsTr("Snapshot label (optional)")
                    text: root.snapLabelDraft
                    onTextEdited: root.snapLabelDraft = text
                }
                AppButton {
                    objectName: "createSnapshotBtn"
                    primary: true
                    compact: true
                    enabled: !backend.savesBusy && Number(root.saves.total_files || 0) > 0
                    text: qsTr("Create Snapshot")
                    onClicked: {
                        backend.createSaveSnapshot(root.snapLabelDraft)
                        root.snapLabelDraft = ""
                    }
                }
            }

            Label {
                Layout.fillWidth: true
                visible: root.saveSnaps.length === 0
                font.pixelSize: theme.textSize - 2
                color: theme.muted
                text: qsTr("No snapshots yet.")
            }

            ColumnLayout {
                Layout.fillWidth: true
                visible: root.saveSnaps.length > 0
                spacing: 4
                Repeater {
                    model: root.saveSnaps
                    Rectangle {
                        required property var modelData
                        Layout.fillWidth: true
                        implicitHeight: snapRow.implicitHeight + 10
                        radius: theme.controlRadius
                        color: theme.background
                        border.width: 1
                        border.color: theme.border
                        RowLayout {
                            id: snapRow
                            anchors.fill: parent
                            anchors.margins: 6
                            spacing: 8
                            ColumnLayout {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                spacing: 1
                                Label {
                                    Layout.fillWidth: true
                                    elide: Text.ElideRight
                                    font.pixelSize: theme.textSize - 2
                                    font.weight: Font.DemiBold
                                    color: theme.foreground
                                    text: String(modelData.label || modelData.id || "")
                                }
                                Label {
                                    Layout.fillWidth: true
                                    elide: Text.ElideRight
                                    font.pixelSize: Math.max(10, theme.textSize - 3)
                                    color: theme.muted
                                    text: qsTr("%1 · %2 file(s) · %3")
                                              .arg(String(modelData.created_at || "").replace("T", " ").replace("Z", ""))
                                              .arg(Number(modelData.total_files || 0))
                                              .arg(root.formatBytes(modelData.total_bytes))
                                }
                            }
                            AppButton {
                                compact: true
                                enabled: !backend.savesBusy && !(backend.running && backend.runningGid === (root.game ? root.game.gid : ""))
                                tooltip: (backend.running && backend.runningGid === (root.game ? root.game.gid : ""))
                                         ? qsTr("Stop the game before restoring saves.")
                                         : ""
                                text: qsTr("Restore")
                                onClicked: root.restoreSnapshotRequested(String(modelData.id || ""), String(modelData.label || modelData.id || ""))
                            }
                            AppButton {
                                compact: true
                                ghost: true
                                enabled: !backend.savesBusy
                                text: qsTr("Delete")
                                onClicked: root.deleteSnapshotRequested(String(modelData.id || ""), String(modelData.label || modelData.id || ""))
                            }
                        }
                    }
                }
            }
        }
    }
}

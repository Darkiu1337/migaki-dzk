import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts

// Real-time RPG Maker MV/MZ Live Editor & Trainer (MTool full parity)
// connected to Migaki_LiveEditor.js over ws://127.0.0.1:6678.
Dialog {
    id: root
    objectName: "rpgLiveEditorDialog"

    required property bool rightToLeft

    readonly property var ed: backend.rpgEditor
    readonly property var cheats: (ed && ed.cheats) ? ed.cheats : ({})

    // 0: Quick & Battle, 1: Party & Gold, 2: Inventory, 3: Switches & Vars,
    // 4: Teleport & Events, 5: Scene & Console
    property int activeTab: 0

    property string invKind: "item" // "item" | "weapon" | "armor"
    property bool invOwnedOnly: false
    property string invSearch: ""

    property string svMode: "switches" // "switches" | "variables" | "self"
    property bool svNamedOnly: true
    property string svSearch: ""

    property string mapSearch: ""
    property string ceSearch: ""
    property bool showRoster: false
    property int skillActorId: 0
    property string skillSearch: ""

    function filteredInventory() {
        if (!ed || !root.visible || root.activeTab !== 2) return []
        const src = invKind === "weapon" ? (ed.weapons || [])
                  : (invKind === "armor" ? (ed.armors || []) : (ed.items || []))
        const needle = invSearch.trim().toLowerCase()
        const out = []
        for (let i = 0; i < src.length; ++i) {
            const it = src[i]
            if (invOwnedOnly && (it.count || 0) <= 0)
                continue
            if (needle.length > 0) {
                const hay = (String(it.id) + " " + (it.name || "") + " " + (it.description || "")).toLowerCase()
                if (hay.indexOf(needle) === -1)
                    continue
            }
            out.push(it)
        }
        return out
    }

    function filteredSwitchesOrVars() {
        if (!ed || !root.visible || root.activeTab !== 3) return []
        const src = svMode === "variables" ? (ed.variables || [])
                  : (svMode === "self" ? (ed.selfSwitches || []) : (ed.switches || []))
        const needle = svSearch.trim().toLowerCase()
        const out = []
        for (let i = 0; i < src.length; ++i) {
            const row = src[i]
            if (svMode !== "self" && svNamedOnly && !(row.name && String(row.name).trim().length > 0))
                continue
            if (needle.length > 0) {
                const idStr = svMode === "self" ? String(row.eventId) : String(row.id)
                const hay = (idStr + " " + (row.name || "")).toLowerCase()
                if (hay.indexOf(needle) === -1)
                    continue
            }
            out.push(row)
        }
        return out
    }

    function filteredMaps() {
        if (!ed || !root.visible || root.activeTab !== 4) return []
        const src = ed.maps || []
        const needle = mapSearch.trim().toLowerCase()
        const out = []
        for (let i = 0; i < src.length; ++i) {
            const m = src[i]
            if (needle.length > 0) {
                const hay = (String(m.id) + " " + (m.name || "")).toLowerCase()
                if (hay.indexOf(needle) === -1)
                    continue
            }
            out.push(m)
        }
        return out
    }

    function filteredCommonEvents() {
        if (!ed || !root.visible || root.activeTab !== 4) return []
        const src = ed.commonEvents || []
        const needle = ceSearch.trim().toLowerCase()
        const out = []
        for (let i = 0; i < src.length; ++i) {
            const ce = src[i]
            if (!(ce.name && String(ce.name).trim().length > 0) && needle.length === 0)
                continue
            if (needle.length > 0) {
                const hay = (String(ce.id) + " " + (ce.name || "")).toLowerCase()
                if (hay.indexOf(needle) === -1)
                    continue
            }
            out.push(ce)
        }
        return out
    }

    function filteredActorSkills() {
        if (!ed || !root.visible || root.activeTab !== 1 || !ed.actorDetails || !ed.actorDetails.skills) return []
        const src = ed.actorDetails.skills
        const needle = skillSearch.trim().toLowerCase()
        const out = []
        for (let i = 0; i < src.length; ++i) {
            const sk = src[i]
            if (needle.length > 0) {
                const hay = (String(sk.id) + " " + (sk.name || "") + " " + (sk.description || "")).toLowerCase()
                if (hay.indexOf(needle) === -1)
                    continue
            }
            out.push(sk)
        }
        return out
    }

    function loadActiveTabData() {
        if (!ed || !ed.connected) return
        if (activeTab === 1 && showRoster) ed.loadAllActors()
        else if (activeTab === 2 && (ed.items || []).length === 0) ed.loadInventory()
        else if (activeTab === 3) {
            if (svMode === "switches" && (ed.switches || []).length === 0) ed.loadSwitches()
            else if (svMode === "variables" && (ed.variables || []).length === 0) ed.loadVariables()
            else if (svMode === "self") ed.loadSelfSwitches()
        } else if (activeTab === 4) {
            if ((ed.maps || []).length === 0) ed.loadMaps()
            if ((ed.commonEvents || []).length === 0) ed.loadCommonEvents()
        }
    }

    onOpened: {
        if (ed && ed.connected) {
            ed.refreshSnapshot()
            loadActiveTabData()
        }
    }
    onActiveTabChanged: loadActiveTabData()

    width: Math.min(960, parent ? parent.width - 36 : 940)
    height: Math.min(660, parent ? parent.height - 32 : 640)
    anchors.centerIn: Overlay.overlay
    modal: true
    focus: true
    padding: 18
    Material.roundedScale: theme.panelRadius
    Overlay.modal: Rectangle { color: theme.scrim }
    enter: Transition { NumberAnimation { property: "opacity"; from: 0.0; to: 1.0; duration: 80; easing.type: Easing.OutCubic } }
    exit: Transition { NumberAnimation { property: "opacity"; from: 1.0; to: 0.0; duration: 55 } }
    background: Rectangle {
        color: theme.surface
        border.width: 1
        border.color: theme.borderStrong
        radius: theme.panelRadius
        clip: true
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 10
        LayoutMirroring.enabled: root.rightToLeft
        LayoutMirroring.childrenInherit: true

        // =====================================================================
        // Header & Live Connection Bar
        // =====================================================================
        RowLayout {
            Layout.fillWidth: true
            spacing: 8

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 2

                RowLayout {
                    spacing: 8
                    Label {
                        text: qsTr("RPG Maker Live Editor")
                        font.pixelSize: theme.textSize + 3
                        font.weight: Font.DemiBold
                        color: theme.foreground
                    }
                    Rectangle {
                        implicitWidth: connRow.implicitWidth + 12
                        implicitHeight: 20
                        radius: Math.round(height / 2)
                        color: (ed && ed.connected)
                               ? Qt.rgba(theme.success.r, theme.success.g, theme.success.b, 0.16)
                               : theme.surface
                        border.width: 1
                        border.color: (ed && ed.connected) ? theme.success : theme.border

                        RowLayout {
                            id: connRow
                            anchors.centerIn: parent
                            spacing: 5
                            Rectangle {
                                Layout.preferredWidth: 6
                                Layout.preferredHeight: 6
                                radius: 3
                                color: (ed && ed.connected) ? theme.success : theme.muted
                            }
                            Label {
                                text: (ed && ed.connected)
                                      ? ((ed.gameTitle || "RPG Maker") + (ed.engine ? (" · " + ed.engine) : ""))
                                      : qsTr("Waiting for game (ws://127.0.0.1:6678)")
                                font.pixelSize: Math.max(10, theme.textSize - 2)
                                color: (ed && ed.connected) ? theme.success : theme.muted
                            }
                        }
                    }
                    Rectangle {
                        visible: Boolean(ed && ed.connected && ed.inBattle)
                        implicitWidth: btlLbl.implicitWidth + 10
                        implicitHeight: 20
                        radius: theme.controlRadius
                        color: Qt.rgba(theme.warning.r, theme.warning.g, theme.warning.b, 0.2)
                        border.width: 1
                        border.color: theme.warning
                        Label {
                            id: btlLbl
                            anchors.centerIn: parent
                            text: qsTr("IN BATTLE")
                            font.weight: Font.DemiBold
                            font.pixelSize: Math.max(9, theme.textSize - 3)
                            color: theme.warning
                        }
                    }
                }

                Label {
                    visible: Boolean(ed && ed.connected)
                    text: qsTr("Map #%1 %2 (%3, %4) · Gold: %5")
                              .arg(ed ? ed.mapId : 0)
                              .arg(ed ? (ed.mapName || "") : "")
                              .arg(ed ? ed.playerX : 0)
                              .arg(ed ? ed.playerY : 0)
                              .arg(ed ? ed.gold : 0)
                    font.pixelSize: theme.textSize - 2
                    color: theme.muted
                }
            }

            AppButton {
                text: qsTr("Refresh")
                enabled: Boolean(ed && ed.connected)
                onClicked: {
                    ed.refreshSnapshot()
                    if (root.activeTab === 1 && root.showRoster) ed.loadAllActors()
                    else if (root.activeTab === 2) ed.loadInventory()
                    else if (root.activeTab === 3) { ed.loadSwitches(); ed.loadVariables(); ed.loadSelfSwitches() }
                    else if (root.activeTab === 4) { ed.loadMaps(); ed.loadCommonEvents() }
                }
            }

            AppButton {
                text: qsTr("Close")
                onClicked: root.close()
            }
        }

        // Disconnected info banner
        Rectangle {
            Layout.fillWidth: true
            visible: !(ed && ed.connected)
            implicitHeight: hintLbl.implicitHeight + 14
            radius: theme.controlRadius
            color: Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.12)
            border.width: 1
            border.color: Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.4)

            Label {
                id: hintLbl
                anchors.fill: parent
                anchors.margins: 7
                wrapMode: Text.Wrap
                font.pixelSize: theme.textSize - 2
                color: theme.foreground
                text: qsTr("Enable \"Live Editor & Trainer (F7)\" under RPG Maker Plugins and launch the game. Migaki connects automatically — you can also press F7 in-game for the compact overlay.")
            }
        }

        // =====================================================================
        // Navigation Tabs (6 tabs — recessed segmented bar)
        // =====================================================================
        RowLayout {
            Layout.fillWidth: true
            spacing: 8

            Flickable {
                Layout.fillWidth: true
                implicitHeight: 32
                height: 32
                contentWidth: editorTabTrack.implicitWidth
                contentHeight: height
                clip: true
                interactive: contentWidth > width
                boundsBehavior: Flickable.StopAtBounds

                Rectangle {
                    id: editorTabTrack
                    implicitWidth: editorTabRow.implicitWidth + 6
                    width: implicitWidth
                    height: 32
                    radius: theme.controlRadius
                    color: theme.surfaceRecessed
                    border.width: 1
                    border.color: theme.borderSubtle

                    Row {
                        id: editorTabRow
                        anchors.verticalCenter: parent.verticalCenter
                        x: 3
                        spacing: 2

                        Repeater {
                            model: [
                                { idx: 0, title: qsTr("Quick & Battle") },
                                { idx: 1, title: qsTr("Party & Gold") },
                                { idx: 2, title: qsTr("Inventory") },
                                { idx: 3, title: qsTr("Switches & Vars") },
                                { idx: 4, title: qsTr("Teleport & Events") },
                                { idx: 5, title: qsTr("Scene & Console") }
                            ]
                            Rectangle {
                                id: editorTab
                                required property var modelData
                                readonly property bool active: root.activeTab === modelData.idx
                                implicitWidth: tLbl.implicitWidth + 14
                                width: implicitWidth
                                height: 26
                                radius: Math.max(3, theme.controlRadius - 2)
                                color: active
                                       ? theme.surfaceElevated
                                       : (thov.hovered ? theme.surfaceHover
                                                       : Qt.rgba(theme.foreground.r, theme.foreground.g, theme.foreground.b, 0))
                                border.width: editorTab.activeFocus ? 2 : (active ? 1 : 0)
                                border.color: editorTab.activeFocus ? theme.accent : theme.borderStrong
                                activeFocusOnTab: true
                                Accessible.role: Accessible.PageTab
                                Accessible.name: modelData.title
                                Accessible.selected: active
                                Accessible.focusable: true
                                Keys.onReturnPressed: function(event) {
                                    root.activeTab = modelData.idx
                                    event.accepted = true
                                }
                                Keys.onEnterPressed: function(event) {
                                    root.activeTab = modelData.idx
                                    event.accepted = true
                                }
                                Keys.onSpacePressed: function(event) {
                                    root.activeTab = modelData.idx
                                    event.accepted = true
                                }

                                HoverHandler { id: thov; cursorShape: Qt.PointingHandCursor }
                                TapHandler {
                                    onTapped: {
                                        root.activeTab = modelData.idx
                                        editorTab.forceActiveFocus()
                                    }
                                }

                                Label {
                                    id: tLbl
                                    anchors.centerIn: parent
                                    text: modelData.title
                                    font.pixelSize: theme.textSize - 2
                                    font.weight: active ? Font.DemiBold : Font.Medium
                                    color: active ? theme.accent : (thov.hovered ? theme.foreground : theme.textSecondary)
                                }
                            }
                        }
                    }
                }
            }
            Label {
                visible: Boolean(ed && ed.lastMessage)
                text: ed ? ed.lastMessage : ""
                font.pixelSize: theme.textSize - 2
                color: (ed && ed.lastError) ? theme.danger : theme.success
                elide: Text.ElideRight
                Layout.maximumWidth: 200
            }
        }

        // =====================================================================
        // Tab Pages
        // =====================================================================
        StackLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            currentIndex: root.activeTab

            // -----------------------------------------------------------------
            // TAB 0: Quick & Battle
            // -----------------------------------------------------------------
            Flickable {
                contentWidth: width
                contentHeight: tab0Col.implicitHeight + 8
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: AppScrollBar { id: tab0Sb }

                ColumnLayout {
                    id: tab0Col
                    width: Math.max(0, parent.width - tab0Sb.gutter)
                    spacing: 10

                    // Battle Controls & Live Enemies
                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: btlCol.implicitHeight + 18
                        radius: theme.panelRadius
                        color: theme.surface
                        border.width: 1
                        border.color: theme.border

                        ColumnLayout {
                            id: btlCol
                            anchors.fill: parent
                            anchors.margins: 9
                            spacing: 8

                            Label {
                                text: qsTr("Battle Controls")
                                font.weight: Font.DemiBold
                                font.pixelSize: theme.textSize - 1
                                color: theme.foreground
                            }

                            Flow {
                                Layout.fillWidth: true
                                spacing: 6
                                AppButton {
                                    primary: Boolean(ed && ed.inBattle)
                                    text: qsTr("Win Battle")
                                    enabled: Boolean(ed && ed.connected)
                                    onClicked: ed.sendAction("win_battle")
                                }
                                AppButton {
                                    danger: Boolean(ed && ed.inBattle)
                                    text: qsTr("Lose Battle")
                                    enabled: Boolean(ed && ed.connected)
                                    onClicked: ed.sendAction("lose_battle")
                                }
                                AppButton {
                                    text: qsTr("Escape Battle")
                                    enabled: Boolean(ed && ed.connected)
                                    onClicked: ed.sendAction("escape_battle")
                                }
                                AppButton {
                                    text: qsTr("Enemies 1 HP")
                                    enabled: Boolean(ed && ed.connected)
                                    onClicked: ed.sendAction("enemies_1hp")
                                }
                                AppButton {
                                    text: qsTr("Recover Party")
                                    enabled: Boolean(ed && ed.connected)
                                    onClicked: ed.sendAction("recover_party")
                                }
                            }

                            // Per-enemy live controls when in battle
                            ColumnLayout {
                                Layout.fillWidth: true
                                visible: Boolean(ed && ed.inBattle && ed.enemies && ed.enemies.length > 0)
                                spacing: 4

                                Label {
                                    text: qsTr("Active Enemies")
                                    font.weight: Font.DemiBold
                                    font.pixelSize: theme.textSize - 2
                                    color: theme.warning
                                }

                                Repeater {
                                    model: (root.visible && root.activeTab === 0 && ed) ? ed.enemies : []
                                    Rectangle {
                                        required property var modelData
                                        Layout.fillWidth: true
                                        implicitHeight: enRow.implicitHeight + 8
                                        radius: theme.controlRadius
                                        color: theme.background
                                        border.width: 1
                                        border.color: modelData.alive ? theme.border : Qt.rgba(theme.border.r, theme.border.g, theme.border.b, 0.4)

                                        RowLayout {
                                            id: enRow
                                            anchors.fill: parent
                                            anchors.leftMargin: 8
                                            anchors.rightMargin: 6
                                            anchors.topMargin: 4
                                            anchors.bottomMargin: 4
                                            spacing: 8
                                            Label {
                                                Layout.fillWidth: true
                                                text: modelData.name + "  —  HP " + modelData.hp + "/" + modelData.mhp
                                                font.pixelSize: theme.textSize - 2
                                                color: modelData.alive ? theme.foreground : theme.muted
                                            }
                                            AppButton {
                                                text: qsTr("1 HP")
                                                enabled: Boolean(ed && ed.connected && modelData.alive)
                                                onClicked: ed.sendAction("edit_enemy", { index: modelData.index, mode: "hp1" })
                                            }
                                            AppButton {
                                                danger: true
                                                text: qsTr("Kill")
                                                enabled: Boolean(ed && ed.connected && modelData.alive)
                                                onClicked: ed.sendAction("edit_enemy", { index: modelData.index, mode: "kill" })
                                            }
                                            AppButton {
                                                text: qsTr("Heal")
                                                enabled: Boolean(ed && ed.connected)
                                                onClicked: ed.sendAction("edit_enemy", { index: modelData.index, mode: "heal" })
                                            }
                                        }
                                    }
                                }
                            }

                            // Multipliers row
                            Flow {
                                Layout.fillWidth: true
                                spacing: 10

                                RowLayout {
                                    spacing: 4
                                    Label { text: qsTr("Damage"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                                    Repeater {
                                        model: [1, 2, 5, 10, 99]
                                        Rectangle {
                                            required property int modelData
                                            readonly property bool sel: Number(root.cheats.damageMult || 1) === modelData
                                            implicitWidth: dmLbl.implicitWidth + 10
                                            implicitHeight: 22
                                            radius: Math.max(3, theme.controlRadius - 2)
                                            color: sel ? theme.accent : theme.background
                                            border.width: 1
                                            border.color: sel ? theme.accent : theme.border
                                            MouseArea {
                                                anchors.fill: parent
                                                enabled: Boolean(ed && ed.connected)
                                                cursorShape: Qt.PointingHandCursor
                                                onClicked: ed.setCheat("damageMult", modelData)
                                            }
                                            Label {
                                                id: dmLbl
                                                anchors.centerIn: parent
                                                text: modelData + "x"
                                                font.pixelSize: theme.textSize - 2
                                                font.weight: sel ? Font.DemiBold : Font.Normal
                                                color: sel ? theme.accentForeground : theme.foreground
                                            }
                                        }
                                    }
                                }

                                RowLayout {
                                    spacing: 4
                                    Label { text: qsTr("EXP Mult"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                                    Repeater {
                                        model: [1, 2, 5, 10]
                                        Rectangle {
                                            required property int modelData
                                            readonly property bool sel: Number(root.cheats.expMult || 1) === modelData
                                            implicitWidth: exLbl.implicitWidth + 10
                                            implicitHeight: 22
                                            radius: Math.max(3, theme.controlRadius - 2)
                                            color: sel ? theme.accent : theme.background
                                            border.width: 1
                                            border.color: sel ? theme.accent : theme.border
                                            MouseArea {
                                                anchors.fill: parent
                                                enabled: Boolean(ed && ed.connected)
                                                cursorShape: Qt.PointingHandCursor
                                                onClicked: ed.setCheat("expMult", modelData)
                                            }
                                            Label {
                                                id: exLbl
                                                anchors.centerIn: parent
                                                text: modelData + "x"
                                                font.pixelSize: theme.textSize - 2
                                                font.weight: sel ? Font.DemiBold : Font.Normal
                                                color: sel ? theme.accentForeground : theme.foreground
                                            }
                                        }
                                    }
                                }

                                RowLayout {
                                    spacing: 4
                                    Label { text: qsTr("Gold Mult"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                                    Repeater {
                                        model: [1, 2, 5, 10]
                                        Rectangle {
                                            required property int modelData
                                            readonly property bool sel: Number(root.cheats.goldMult || 1) === modelData
                                            implicitWidth: gmLbl.implicitWidth + 10
                                            implicitHeight: 22
                                            radius: Math.max(3, theme.controlRadius - 2)
                                            color: sel ? theme.accent : theme.background
                                            border.width: 1
                                            border.color: sel ? theme.accent : theme.border
                                            MouseArea {
                                                anchors.fill: parent
                                                enabled: Boolean(ed && ed.connected)
                                                cursorShape: Qt.PointingHandCursor
                                                onClicked: ed.setCheat("goldMult", modelData)
                                            }
                                            Label {
                                                id: gmLbl
                                                anchors.centerIn: parent
                                                text: modelData + "x"
                                                font.pixelSize: theme.textSize - 2
                                                font.weight: sel ? Font.DemiBold : Font.Normal
                                                color: sel ? theme.accentForeground : theme.foreground
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }

                    // Granular God Mode & Combat/Exploration Cheats
                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: chCol.implicitHeight + 18
                        radius: theme.panelRadius
                        color: theme.surface
                        border.width: 1
                        border.color: theme.border

                        ColumnLayout {
                            id: chCol
                            anchors.fill: parent
                            anchors.margins: 9
                            spacing: 8

                            Label {
                                text: qsTr("God Mode, Speed & Exploration")
                                font.weight: Font.DemiBold
                                font.pixelSize: theme.textSize - 1
                                color: theme.foreground
                            }

                            // Granular God Mode strip
                            Flow {
                                Layout.fillWidth: true
                                spacing: 6
                                Repeater {
                                    model: [
                                        { key: "godMode", label: qsTr("God Mode (All)") },
                                        { key: "lockHp", label: qsTr("Lock HP") },
                                        { key: "lockMp", label: qsTr("Lock MP") },
                                        { key: "lockTp", label: qsTr("Lock TP") },
                                        { key: "noDebuffs", label: qsTr("No Debuffs") }
                                    ]
                                    Rectangle {
                                        required property var modelData
                                        readonly property bool on: Boolean(root.cheats[modelData.key])
                                        implicitWidth: gLbl.implicitWidth + 16
                                        implicitHeight: 26
                                        radius: theme.controlRadius
                                        color: on ? theme.accent : theme.background
                                        border.width: 1
                                        border.color: on ? theme.accent : theme.border
                                        MouseArea {
                                            anchors.fill: parent
                                            enabled: Boolean(ed && ed.connected)
                                            cursorShape: Qt.PointingHandCursor
                                            onClicked: ed.setCheat(modelData.key, !on)
                                        }
                                        Label {
                                            id: gLbl
                                            anchors.centerIn: parent
                                            text: modelData.label
                                            font.weight: on ? Font.DemiBold : Font.Normal
                                            font.pixelSize: theme.textSize - 2
                                            color: on ? theme.accentForeground : theme.foreground
                                        }
                                    }
                                }
                            }

                            GridLayout {
                                Layout.fillWidth: true
                                columns: 2
                                columnSpacing: 8
                                rowSpacing: 6

                                Repeater {
                                    model: [
                                        { key: "oneHitKill", title: qsTr("One-Hit Kill"), desc: qsTr("Party attacks defeat any enemy in one hit.") },
                                        { key: "autoWin", title: qsTr("Auto-Win Every Battle"), desc: qsTr("Instantly win every battle when it begins.") },
                                        { key: "drop100", title: qsTr("100% Item Drop Rate"), desc: qsTr("Guarantee enemy item drops after battle.") },
                                        { key: "infiniteItems", title: qsTr("Infinite Consumable Items"), desc: qsTr("Using items never decreases their inventory count.") },
                                        { key: "wallPass", title: qsTr("Wall Pass (NoClip)"), desc: qsTr("Walk freely through walls, water, and obstacles.") },
                                        { key: "noEncounter", title: qsTr("No Random Encounters"), desc: qsTr("Suppress random battles while exploring.") },
                                        { key: "clickTeleport", title: qsTr("Click to Teleport"), desc: qsTr("Clicking on the map warps directly to that tile.") },
                                        { key: "alwaysDash", title: qsTr("Always Dash"), desc: qsTr("Keep sprint active without holding Shift.") },
                                        { key: "unlockEquip", title: qsTr("Unlock Equipment Slots"), desc: qsTr("Allow changing locked equipment slots.") },
                                        { key: "unlockChoices", title: qsTr("Unlock Disabled Choices"), desc: qsTr("Force all dialogue/event choices to stay selectable.") }
                                    ]

                                    Rectangle {
                                        required property var modelData
                                        Layout.fillWidth: true
                                        implicitHeight: cRow.implicitHeight + 10
                                        radius: theme.controlRadius
                                        color: theme.background
                                        border.width: 1
                                        border.color: Boolean(root.cheats[modelData.key]) ? theme.accent : theme.border

                                        RowLayout {
                                            id: cRow
                                            anchors.fill: parent
                                            anchors.leftMargin: 8
                                            anchors.rightMargin: 8
                                            anchors.topMargin: 5
                                            anchors.bottomMargin: 5
                                            spacing: 8

                                            ColumnLayout {
                                                Layout.fillWidth: true
                                                spacing: 1
                                                Label {
                                                    text: modelData.title
                                                    font.weight: Font.DemiBold
                                                    font.pixelSize: theme.textSize - 2
                                                    color: theme.foreground
                                                }
                                                Label {
                                                    Layout.fillWidth: true
                                                    text: modelData.desc
                                                    wrapMode: Text.Wrap
                                                    font.pixelSize: Math.max(10, theme.textSize - 3)
                                                    color: theme.muted
                                                }
                                            }
                                            AppSwitch {
                                                label: modelData.title
                                                enabled: Boolean(ed && ed.connected)
                                                checked: Boolean(root.cheats[modelData.key])
                                                onToggled: function(val) { ed.setCheat(modelData.key, val) }
                                            }
                                        }
                                    }
                                }
                            }

                            // Game Speed + Hold-to-SpeedUp + Move Speed
                            Flow {
                                Layout.fillWidth: true
                                spacing: 10

                                RowLayout {
                                    spacing: 4
                                    Label { text: qsTr("Game Speed"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                                    Repeater {
                                        model: [1, 1.5, 2, 3, 5]
                                        Rectangle {
                                            required property real modelData
                                            readonly property bool sel: Math.abs(Number(root.cheats.gameSpeed || 1) - modelData) < 0.05
                                            implicitWidth: spLbl.implicitWidth + 10
                                            implicitHeight: 22
                                            radius: Math.max(3, theme.controlRadius - 2)
                                            color: sel ? theme.accent : theme.background
                                            border.width: 1
                                            border.color: sel ? theme.accent : theme.border
                                            MouseArea {
                                                anchors.fill: parent
                                                enabled: Boolean(ed && ed.connected)
                                                cursorShape: Qt.PointingHandCursor
                                                onClicked: ed.setCheat("gameSpeed", modelData)
                                            }
                                            Label {
                                                id: spLbl
                                                anchors.centerIn: parent
                                                text: modelData + "x"
                                                font.pixelSize: theme.textSize - 2
                                                font.weight: sel ? Font.DemiBold : Font.Normal
                                                color: sel ? theme.accentForeground : theme.foreground
                                            }
                                        }
                                    }
                                }

                                RowLayout {
                                    spacing: 6
                                    CheckBox {
                                        text: qsTr("Hold to speed up")
                                        font.pixelSize: theme.textSize - 2
                                        enabled: Boolean(ed && ed.connected)
                                        checked: Boolean(root.cheats.holdToSpeedUp)
                                        onToggled: ed.setCheat("holdToSpeedUp", checked)
                                    }
                                    Repeater {
                                        model: ["Shift", "Control", "Tab"]
                                        Rectangle {
                                            required property string modelData
                                            visible: Boolean(root.cheats.holdToSpeedUp)
                                            readonly property bool sel: (root.cheats.holdSpeedKey || "Shift") === modelData
                                            implicitWidth: hkLbl.implicitWidth + 10
                                            implicitHeight: 22
                                            radius: Math.max(3, theme.controlRadius - 2)
                                            color: sel ? theme.accent : theme.background
                                            border.width: 1
                                            border.color: sel ? theme.accent : theme.border
                                            MouseArea {
                                                anchors.fill: parent
                                                enabled: Boolean(ed && ed.connected)
                                                cursorShape: Qt.PointingHandCursor
                                                onClicked: ed.setCheat("holdSpeedKey", modelData)
                                            }
                                            Label {
                                                id: hkLbl
                                                anchors.centerIn: parent
                                                text: modelData === "Control" ? "Ctrl" : modelData
                                                font.pixelSize: theme.textSize - 2
                                                font.weight: sel ? Font.DemiBold : Font.Normal
                                                color: sel ? theme.accentForeground : theme.foreground
                                            }
                                        }
                                    }
                                }

                                RowLayout {
                                    spacing: 4
                                    Label { text: qsTr("Move Speed"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                                    Repeater {
                                        model: [0, 1, 2, 3]
                                        Rectangle {
                                            required property int modelData
                                            readonly property bool sel: Number(root.cheats.moveSpeedAdd || 0) === modelData
                                            implicitWidth: mvLbl.implicitWidth + 10
                                            implicitHeight: 22
                                            radius: Math.max(3, theme.controlRadius - 2)
                                            color: sel ? theme.accent : theme.background
                                            border.width: 1
                                            border.color: sel ? theme.accent : theme.border
                                            MouseArea {
                                                anchors.fill: parent
                                                enabled: Boolean(ed && ed.connected)
                                                cursorShape: Qt.PointingHandCursor
                                                onClicked: ed.setCheat("moveSpeedAdd", modelData)
                                            }
                                            Label {
                                                id: mvLbl
                                                anchors.centerIn: parent
                                                text: modelData === 0 ? qsTr("Normal") : ("+" + modelData)
                                                font.pixelSize: theme.textSize - 2
                                                font.weight: sel ? Font.DemiBold : Font.Normal
                                                color: sel ? theme.accentForeground : theme.foreground
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }

            // -----------------------------------------------------------------
            // TAB 1: Party, Gold, Roster & Skill Editor
            // -----------------------------------------------------------------
            Flickable {
                contentWidth: width
                contentHeight: tab1Col.implicitHeight + 8
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: AppScrollBar { id: tab1Sb }

                ColumnLayout {
                    id: tab1Col
                    width: Math.max(0, parent.width - tab1Sb.gutter)
                    spacing: 10

                    // Gold & Party Bar
                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: goldRow.implicitHeight + 16
                        radius: theme.panelRadius
                        color: theme.surface
                        border.width: 1
                        border.color: theme.border

                        Flow {
                            id: goldRow
                            anchors.fill: parent
                            anchors.margins: 8
                            spacing: 8

                            RowLayout {
                                spacing: 6
                                Label { text: qsTr("Gold"); font.weight: Font.DemiBold; font.pixelSize: theme.textSize; color: theme.foreground }
                                TextField {
                                    id: goldField
                                    Layout.preferredWidth: 115
                                    implicitHeight: 28
                                    topInset: 0; bottomInset: 0; topPadding: 3; bottomPadding: 3
                                    font.pixelSize: theme.textSize - 1
                                    text: ed ? String(ed.gold) : "0"
                                    onAccepted: ed.sendAction("set_gold", { amount: parseInt(text, 10) || 0 })
                                }
                                AppButton {
                                    primary: true
                                    text: qsTr("Set")
                                    enabled: Boolean(ed && ed.connected)
                                    onClicked: ed.sendAction("set_gold", { amount: parseInt(goldField.text, 10) || 0 })
                                }
                                AppButton {
                                    text: "+1k"
                                    enabled: Boolean(ed && ed.connected)
                                    onClicked: ed.sendAction("add_gold", { delta: 1000 })
                                }
                                AppButton {
                                    text: "+10k"
                                    enabled: Boolean(ed && ed.connected)
                                    onClicked: ed.sendAction("add_gold", { delta: 10000 })
                                }
                                AppButton {
                                    text: "+999k"
                                    enabled: Boolean(ed && ed.connected)
                                    onClicked: ed.sendAction("add_gold", { delta: 999999 })
                                }
                            }

                            CheckBox {
                                text: qsTr("Lock Gold")
                                font.pixelSize: theme.textSize - 2
                                enabled: Boolean(ed && ed.connected)
                                checked: Boolean(root.cheats.lockGold)
                                onToggled: ed.setCheat("lockGold", checked)
                            }

                            CheckBox {
                                text: qsTr("Show Followers")
                                font.pixelSize: theme.textSize - 2
                                enabled: Boolean(ed && ed.connected)
                                checked: root.cheats.followersVisible !== false
                                onToggled: ed.sendAction("set_followers", { visible: checked })
                            }

                            AppButton {
                                text: root.showRoster ? qsTr("Hide Roster") : qsTr("Form Party…")
                                enabled: Boolean(ed && ed.connected)
                                onClicked: {
                                    root.showRoster = !root.showRoster
                                    if (root.showRoster) ed.loadAllActors()
                                }
                            }
                        }
                    }

                    // Form Party (Add/Remove actors from $dataActors)
                    Rectangle {
                        Layout.fillWidth: true
                        visible: root.showRoster
                        implicitHeight: rosterCol.implicitHeight + 18
                        radius: theme.panelRadius
                        color: theme.surface
                        border.width: 1
                        border.color: theme.accent

                        ColumnLayout {
                            id: rosterCol
                            anchors.fill: parent
                            anchors.margins: 9
                            spacing: 6

                            RowLayout {
                                Layout.fillWidth: true
                                Label {
                                    text: qsTr("Party Roster (Add / Remove Actors)")
                                    font.weight: Font.DemiBold
                                    font.pixelSize: theme.textSize - 1
                                    color: theme.foreground
                                }
                                Item { Layout.fillWidth: true }
                                AppButton {
                                    text: qsTr("Reload")
                                    enabled: Boolean(ed && ed.connected)
                                    onClicked: ed.loadAllActors()
                                }
                            }

                            Flow {
                                Layout.fillWidth: true
                                spacing: 6
                                Repeater {
                                    model: ed ? ed.allActors : []
                                    Rectangle {
                                        required property var modelData
                                        implicitWidth: rRow.implicitWidth + 14
                                        implicitHeight: 28
                                        radius: theme.controlRadius
                                        color: modelData.inParty
                                               ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.16)
                                               : theme.background
                                        border.width: 1
                                        border.color: modelData.inParty ? theme.accent : theme.border

                                        MouseArea {
                                            anchors.fill: parent
                                            enabled: Boolean(ed && ed.connected)
                                            cursorShape: Qt.PointingHandCursor
                                            onClicked: ed.sendAction(
                                                modelData.inParty ? "remove_party_actor" : "add_party_actor",
                                                { id: modelData.id }
                                            )
                                        }
                                        RowLayout {
                                            id: rRow
                                            anchors.centerIn: parent
                                            spacing: 5
                                            Label {
                                                text: (modelData.inParty ? "✓ " : "+ ") + "#" + modelData.id + " " + modelData.name + " (Lv." + modelData.level + ")"
                                                font.pixelSize: theme.textSize - 2
                                                font.weight: modelData.inParty ? Font.DemiBold : Font.Normal
                                                color: modelData.inParty ? theme.accent : theme.foreground
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }

                    // Individual Skill Editor panel (when an actor's Skills… button is clicked)
                    Rectangle {
                        Layout.fillWidth: true
                        visible: root.skillActorId > 0
                        implicitHeight: 230
                        radius: theme.panelRadius
                        color: theme.surface
                        border.width: 1
                        border.color: theme.accent

                        ColumnLayout {
                            anchors.fill: parent
                            anchors.margins: 9
                            spacing: 6

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8
                                Label {
                                    text: qsTr("Skills — %1").arg((ed && ed.actorDetails && ed.actorDetails.name) ? ed.actorDetails.name : ("#" + root.skillActorId))
                                    font.weight: Font.DemiBold
                                    font.pixelSize: theme.textSize - 1
                                    color: theme.foreground
                                }
                                TextField {
                                    Layout.fillWidth: true
                                    implicitHeight: 26
                                    topInset: 0; bottomInset: 0; topPadding: 2; bottomPadding: 2
                                    font.pixelSize: theme.textSize - 2
                                    placeholderText: qsTr("Search skills…")
                                    text: root.skillSearch
                                    onTextEdited: root.skillSearch = text
                                }
                                AppButton {
                                    text: qsTr("Close")
                                    onClicked: root.skillActorId = 0
                                }
                            }

                            ListView {
                                Layout.fillWidth: true
                                Layout.fillHeight: true
                                clip: true
                                spacing: 4
                                boundsBehavior: Flickable.StopAtBounds
                                ScrollBar.vertical: AppScrollBar { id: skillsSb }
                                model: {
                                    const _d = ed ? ed.actorDetails : ({})
                                    return root.filteredActorSkills()
                                }
                                delegate: Rectangle {
                                    required property var modelData
                                    width: Math.max(0, ListView.view.width - skillsSb.gutter)
                                    height: 30
                                    radius: theme.controlRadius
                                    color: theme.background
                                    border.width: 1
                                    border.color: modelData.learned ? theme.accent : theme.border

                                    RowLayout {
                                        anchors.fill: parent
                                        anchors.leftMargin: 8
                                        anchors.rightMargin: 8
                                        spacing: 8
                                        Label {
                                            text: "#" + modelData.id
                                            font.family: theme.monoFont
                                            font.pixelSize: theme.textSize - 2
                                            color: theme.muted
                                            Layout.preferredWidth: 38
                                        }
                                        Label {
                                            Layout.fillWidth: true
                                            text: modelData.name + (modelData.mpCost > 0 ? (" (" + modelData.mpCost + " MP)") : "")
                                            elide: Text.ElideRight
                                            font.pixelSize: theme.textSize - 2
                                            color: theme.foreground
                                        }
                                        AppSwitch {
                                            label: modelData.name
                                            enabled: Boolean(ed && ed.connected)
                                            checked: Boolean(modelData.learned)
                                            onToggled: function(val) {
                                                ed.sendAction("toggle_actor_skill", {
                                                    actorId: root.skillActorId,
                                                    skillId: modelData.id,
                                                    learn: val
                                                })
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }

                    // Party Actors
                    Repeater {
                        model: (root.visible && root.activeTab === 1 && ed) ? ed.party : []

                        Rectangle {
                            id: actorCard
                            required property var modelData
                            Layout.fillWidth: true
                            implicitHeight: actCol.implicitHeight + 18
                            radius: theme.panelRadius
                            color: theme.surface
                            border.width: 1
                            border.color: theme.border

                            ColumnLayout {
                                id: actCol
                                anchors.fill: parent
                                anchors.margins: 9
                                spacing: 8

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 5
                                    Label {
                                        text: modelData.name + "  (Lv." + modelData.level + ")"
                                        font.weight: Font.DemiBold
                                        font.pixelSize: theme.textSize
                                        color: theme.foreground
                                    }
                                    Label {
                                        text: "HP " + modelData.hp + "/" + modelData.mhp + " · MP " + modelData.mp + "/" + modelData.mmp
                                        font.pixelSize: theme.textSize - 2
                                        color: theme.muted
                                    }
                                    Item { Layout.fillWidth: true }
                                    AppButton {
                                        text: qsTr("Heal")
                                        enabled: Boolean(ed && ed.connected)
                                        onClicked: ed.sendAction("heal_actor", { id: modelData.id })
                                    }
                                    AppButton {
                                        text: qsTr("Clear States")
                                        enabled: Boolean(ed && ed.connected)
                                        onClicked: ed.sendAction("clear_actor_states", { id: modelData.id })
                                    }
                                    AppButton {
                                        text: qsTr("+1 Lv")
                                        enabled: Boolean(ed && ed.connected)
                                        onClicked: ed.sendAction("level_up_actor", { id: modelData.id })
                                    }
                                    AppButton {
                                        text: qsTr("Max Stats")
                                        enabled: Boolean(ed && ed.connected)
                                        onClicked: ed.sendAction("max_actor_stats", { id: modelData.id, value: 999 })
                                    }
                                    AppButton {
                                        text: qsTr("Skills…")
                                        enabled: Boolean(ed && ed.connected)
                                        onClicked: {
                                            root.skillActorId = modelData.id
                                            ed.loadActorDetails(modelData.id)
                                        }
                                    }
                                    AppButton {
                                        text: qsTr("Learn Skills")
                                        enabled: Boolean(ed && ed.connected)
                                        onClicked: ed.sendAction("learn_all_skills", { id: modelData.id })
                                    }
                                }

                                GridLayout {
                                    Layout.fillWidth: true
                                    columns: 5
                                    columnSpacing: 8
                                    rowSpacing: 6

                                    Repeater {
                                        model: [
                                            { f: "level", lbl: "LV", v: modelData.level },
                                            { f: "exp", lbl: "EXP", v: modelData.exp },
                                            { f: "mhp", lbl: "MaxHP", v: modelData.mhp },
                                            { f: "mmp", lbl: "MaxMP", v: modelData.mmp },
                                            { f: "atk", lbl: "ATK", v: modelData.atk },
                                            { f: "def", lbl: "DEF", v: modelData.def },
                                            { f: "mat", lbl: "MAT", v: modelData.mat },
                                            { f: "mdf", lbl: "MDF", v: modelData.mdf },
                                            { f: "agi", lbl: "AGI", v: modelData.agi },
                                            { f: "luk", lbl: "LUK", v: modelData.luk }
                                        ]

                                        RowLayout {
                                            required property var modelData
                                            spacing: 4
                                            Label {
                                                text: modelData.lbl
                                                font.pixelSize: Math.max(10, theme.textSize - 3)
                                                color: theme.muted
                                                Layout.preferredWidth: 42
                                            }
                                            TextField {
                                                Layout.fillWidth: true
                                                implicitHeight: 26
                                                topInset: 0; bottomInset: 0; topPadding: 2; bottomPadding: 2
                                                font.pixelSize: theme.textSize - 2
                                                text: String(modelData.v)
                                                onEditingFinished: {
                                                    const n = parseInt(text, 10)
                                                    if (!isNaN(n) && n !== modelData.v && ed && ed.connected) {
                                                        ed.sendAction("edit_actor", { id: actorCard.modelData.id, field: modelData.f, value: n })
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }

            // -----------------------------------------------------------------
            // TAB 2: Inventory (Items / Weapons / Armors)
            // -----------------------------------------------------------------
            ColumnLayout {
                spacing: 8

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 6

                    Rectangle {
                        implicitWidth: invKindRow.implicitWidth + 6
                        implicitHeight: 28
                        radius: theme.controlRadius
                        color: theme.surfaceRecessed
                        border.width: 1
                        border.color: theme.borderSubtle

                        Row {
                            id: invKindRow
                            anchors.centerIn: parent
                            spacing: 2

                            Repeater {
                                model: [
                                    { k: "item", label: qsTr("Items") },
                                    { k: "weapon", label: qsTr("Weapons") },
                                    { k: "armor", label: qsTr("Armors") }
                                ]
                                Rectangle {
                                    required property var modelData
                                    readonly property bool sel: root.invKind === modelData.k
                                    implicitWidth: ikLbl.implicitWidth + 14
                                    implicitHeight: 22
                                    radius: Math.max(3, theme.controlRadius - 2)
                                    color: sel ? theme.accent
                                               : (ikHover.hovered ? theme.surfaceHover
                                                                  : Qt.rgba(theme.foreground.r, theme.foreground.g, theme.foreground.b, 0))
                                    HoverHandler { id: ikHover; cursorShape: Qt.PointingHandCursor }
                                    TapHandler { onTapped: root.invKind = modelData.k }
                                    Label {
                                        id: ikLbl
                                        anchors.centerIn: parent
                                        text: modelData.label
                                        font.pixelSize: theme.textSize - 2
                                        font.weight: sel ? Font.DemiBold : Font.Medium
                                        color: sel ? theme.accentForeground : (ikHover.hovered ? theme.foreground : theme.textSecondary)
                                    }
                                }
                            }
                        }
                    }

                    Timer {
                        id: invSearchDebounce
                        interval: 80
                        repeat: false
                        onTriggered: root.invSearch = invSearchField.text
                    }
                    TextField {
                        id: invSearchField
                        Layout.fillWidth: true
                        implicitHeight: 28
                        topInset: 0; bottomInset: 0; topPadding: 3; bottomPadding: 3
                        font.pixelSize: theme.textSize - 1
                        placeholderText: qsTr("Search by ID or name…")
                        text: root.invSearch
                        onTextEdited: invSearchDebounce.restart()
                    }

                    CheckBox {
                        text: qsTr("Owned only")
                        font.pixelSize: theme.textSize - 2
                        checked: root.invOwnedOnly
                        onToggled: root.invOwnedOnly = checked
                    }

                    AppButton {
                        text: qsTr("Give All (+10)")
                        enabled: Boolean(ed && ed.connected)
                        onClicked: ed.sendAction("give_all_items", { kind: root.invKind, amount: 10 })
                    }
                    AppButton {
                        text: qsTr("Load")
                        enabled: Boolean(ed && ed.connected)
                        onClicked: ed.loadInventory()
                    }
                }

                Rectangle {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    radius: theme.panelRadius
                    color: theme.surface
                    border.width: 1
                    border.color: theme.border
                    clip: true

                    ListView {
                        anchors.fill: parent
                        anchors.margins: 6
                        clip: true
                        spacing: 4
                        boundsBehavior: Flickable.StopAtBounds
                        ScrollBar.vertical: AppScrollBar { id: invSb }
                        model: {
                            const _a = ed ? ed.items : []
                            const _b = ed ? ed.weapons : []
                            const _c = ed ? ed.armors : []
                            return root.filteredInventory()
                        }

                        delegate: Rectangle {
                            required property var modelData
                            width: Math.max(0, ListView.view.width - invSb.gutter)
                            height: invRow.implicitHeight + 10
                            radius: theme.controlRadius
                            color: theme.background
                            border.width: 1
                            border.color: (modelData.count || 0) > 0 ? theme.border : Qt.rgba(theme.border.r, theme.border.g, theme.border.b, 0.5)

                            RowLayout {
                                id: invRow
                                anchors.fill: parent
                                anchors.leftMargin: 8
                                anchors.rightMargin: 8
                                anchors.topMargin: 5
                                anchors.bottomMargin: 5
                                spacing: 8

                                Label {
                                    text: "#" + modelData.id
                                    font.family: theme.monoFont
                                    font.pixelSize: theme.textSize - 2
                                    color: theme.muted
                                    Layout.preferredWidth: 40
                                }

                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 1
                                    Label {
                                        Layout.fillWidth: true
                                        text: modelData.name
                                        elide: Text.ElideRight
                                        font.weight: Font.DemiBold
                                        font.pixelSize: theme.textSize - 1
                                        color: theme.foreground
                                    }
                                    Label {
                                        Layout.fillWidth: true
                                        visible: Boolean(modelData.description)
                                        text: modelData.description || ""
                                        elide: Text.ElideRight
                                        font.pixelSize: Math.max(10, theme.textSize - 3)
                                        color: theme.muted
                                    }
                                }

                                AppButton {
                                    text: "-10"
                                    enabled: Boolean(ed && ed.connected) && (modelData.count || 0) > 0
                                    onClicked: ed.sendAction("gain_item", { kind: modelData.kind, id: modelData.id, delta: -10 })
                                }
                                AppButton {
                                    text: "-1"
                                    enabled: Boolean(ed && ed.connected) && (modelData.count || 0) > 0
                                    onClicked: ed.sendAction("gain_item", { kind: modelData.kind, id: modelData.id, delta: -1 })
                                }
                                Label {
                                    text: String(modelData.count || 0)
                                    horizontalAlignment: Text.AlignHCenter
                                    Layout.preferredWidth: 34
                                    font.weight: Font.DemiBold
                                    font.pixelSize: theme.textSize - 1
                                    color: (modelData.count || 0) > 0 ? theme.accent : theme.muted
                                }
                                AppButton {
                                    text: "+1"
                                    enabled: Boolean(ed && ed.connected)
                                    onClicked: ed.sendAction("gain_item", { kind: modelData.kind, id: modelData.id, delta: 1 })
                                }
                                AppButton {
                                    text: "+10"
                                    enabled: Boolean(ed && ed.connected)
                                    onClicked: ed.sendAction("gain_item", { kind: modelData.kind, id: modelData.id, delta: 10 })
                                }
                                AppButton {
                                    text: "+99"
                                    enabled: Boolean(ed && ed.connected)
                                    onClicked: ed.sendAction("gain_item", { kind: modelData.kind, id: modelData.id, delta: 99 })
                                }
                            }
                        }
                    }
                }
            }

            // -----------------------------------------------------------------
            // TAB 3: Switches, Variables & Self Switches (with Value Lock!)
            // -----------------------------------------------------------------
            ColumnLayout {
                spacing: 8

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 6

                    Rectangle {
                        implicitWidth: svModeRow.implicitWidth + 6
                        implicitHeight: 28
                        radius: theme.controlRadius
                        color: theme.surfaceRecessed
                        border.width: 1
                        border.color: theme.borderSubtle

                        Row {
                            id: svModeRow
                            anchors.centerIn: parent
                            spacing: 2

                            Repeater {
                                model: [
                                    { k: "switches", label: qsTr("Switches") },
                                    { k: "variables", label: qsTr("Variables") },
                                    { k: "self", label: qsTr("Self Switches") }
                                ]
                                Rectangle {
                                    required property var modelData
                                    readonly property bool sel: root.svMode === modelData.k
                                    implicitWidth: svLbl.implicitWidth + 14
                                    implicitHeight: 22
                                    radius: Math.max(3, theme.controlRadius - 2)
                                    color: sel ? theme.accent
                                               : (svHover.hovered ? theme.surfaceHover
                                                                  : Qt.rgba(theme.foreground.r, theme.foreground.g, theme.foreground.b, 0))
                                    HoverHandler { id: svHover; cursorShape: Qt.PointingHandCursor }
                                    TapHandler {
                                        onTapped: {
                                            root.svMode = modelData.k
                                            if (ed && ed.connected) {
                                                if (modelData.k === "switches") ed.loadSwitches()
                                                else if (modelData.k === "variables") ed.loadVariables()
                                                else ed.loadSelfSwitches()
                                            }
                                        }
                                    }
                                    Label {
                                        id: svLbl
                                        anchors.centerIn: parent
                                        text: modelData.label
                                        font.pixelSize: theme.textSize - 2
                                        font.weight: sel ? Font.DemiBold : Font.Medium
                                        color: sel ? theme.accentForeground : (svHover.hovered ? theme.foreground : theme.textSecondary)
                                    }
                                }
                            }
                        }
                    }

                    Timer {
                        id: svSearchDebounce
                        interval: 80
                        repeat: false
                        onTriggered: root.svSearch = svSearchField.text
                    }
                    TextField {
                        id: svSearchField
                        Layout.fillWidth: true
                        implicitHeight: 28
                        topInset: 0; bottomInset: 0; topPadding: 3; bottomPadding: 3
                        font.pixelSize: theme.textSize - 1
                        placeholderText: qsTr("Search by ID or name…")
                        text: root.svSearch
                        onTextEdited: svSearchDebounce.restart()
                    }

                    CheckBox {
                        visible: root.svMode !== "self"
                        text: qsTr("Named only")
                        font.pixelSize: theme.textSize - 2
                        checked: root.svNamedOnly
                        onToggled: root.svNamedOnly = checked
                    }

                    AppButton {
                        visible: (Number(root.cheats.lockedSwitchCount || 0) + Number(root.cheats.lockedVarCount || 0)) > 0
                        text: qsTr("Clear Locks")
                        enabled: Boolean(ed && ed.connected)
                        onClicked: ed.sendAction("clear_locks")
                    }

                    AppButton {
                        text: qsTr("Load")
                        enabled: Boolean(ed && ed.connected)
                        onClicked: {
                            if (root.svMode === "switches") ed.loadSwitches()
                            else if (root.svMode === "variables") ed.loadVariables()
                            else ed.loadSelfSwitches()
                        }
                    }
                }

                Rectangle {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    radius: theme.panelRadius
                    color: theme.surface
                    border.width: 1
                    border.color: theme.border
                    clip: true

                    ListView {
                        anchors.fill: parent
                        anchors.margins: 6
                        clip: true
                        spacing: 4
                        boundsBehavior: Flickable.StopAtBounds
                        ScrollBar.vertical: AppScrollBar { id: svSb }
                        model: {
                            if (ed) {
                                if (root.svMode === "variables") { const _v = ed.variables }
                                else if (root.svMode === "self") { const _ss = ed.selfSwitches }
                                else { const _s = ed.switches }
                            }
                            return root.filteredSwitchesOrVars()
                        }

                        delegate: Rectangle {
                            id: svCard
                            required property var modelData
                            width: Math.max(0, ListView.view.width - svSb.gutter)
                            height: svRow.implicitHeight + 8
                            radius: theme.controlRadius
                            color: theme.background
                            border.width: 1
                            border.color: modelData.locked ? theme.warning : theme.border

                            RowLayout {
                                id: svRow
                                anchors.fill: parent
                                anchors.leftMargin: 8
                                anchors.rightMargin: 8
                                anchors.topMargin: 4
                                anchors.bottomMargin: 4
                                spacing: 8

                                Label {
                                    text: "#" + (root.svMode === "self" ? modelData.eventId : modelData.id)
                                    font.family: theme.monoFont
                                    font.pixelSize: theme.textSize - 2
                                    color: theme.muted
                                    Layout.preferredWidth: 46
                                }

                                Label {
                                    Layout.fillWidth: true
                                    text: modelData.name || qsTr("(unnamed)")
                                    elide: Text.ElideRight
                                    font.pixelSize: theme.textSize - 1
                                    color: modelData.name ? theme.foreground : theme.muted
                                }

                                // Switch toggle + lock
                                RowLayout {
                                    visible: root.svMode === "switches"
                                    spacing: 6
                                    AppButton {
                                        primary: Boolean(modelData.locked)
                                        text: modelData.locked ? qsTr("Locked") : qsTr("Lock")
                                        enabled: Boolean(ed && ed.connected)
                                        onClicked: ed.sendAction("lock_switch", {
                                            id: modelData.id,
                                            locked: !modelData.locked,
                                            value: Boolean(modelData.value)
                                        })
                                    }
                                    AppSwitch {
                                        label: modelData.name
                                        enabled: Boolean(ed && ed.connected)
                                        checked: Boolean(modelData.value)
                                        onToggled: function(val) {
                                            ed.sendAction("set_switch", { id: modelData.id, value: val })
                                        }
                                    }
                                }

                                // Variable editor + lock
                                RowLayout {
                                    visible: root.svMode === "variables"
                                    spacing: 6
                                    TextField {
                                        id: varInput
                                        Layout.preferredWidth: 110
                                        implicitHeight: 26
                                        topInset: 0; bottomInset: 0; topPadding: 2; bottomPadding: 2
                                        font.pixelSize: theme.textSize - 2
                                        text: String(modelData.value !== undefined ? modelData.value : 0)
                                        onAccepted: ed.sendAction("set_variable", { id: modelData.id, value: text })
                                    }
                                    AppButton {
                                        text: qsTr("Set")
                                        enabled: Boolean(ed && ed.connected)
                                        onClicked: ed.sendAction("set_variable", { id: modelData.id, value: varInput.text })
                                    }
                                    AppButton {
                                        primary: Boolean(modelData.locked)
                                        text: modelData.locked ? qsTr("Locked") : qsTr("Lock")
                                        enabled: Boolean(ed && ed.connected)
                                        onClicked: ed.sendAction("lock_variable", {
                                            id: modelData.id,
                                            locked: !modelData.locked,
                                            value: varInput.text
                                        })
                                    }
                                }

                                // Self-switch A/B/C/D toggles + batch All ON/OFF
                                RowLayout {
                                    visible: root.svMode === "self"
                                    spacing: 4
                                    Repeater {
                                        model: ["A", "B", "C", "D"]
                                        Rectangle {
                                            required property string modelData
                                            readonly property var parentRow: svCard.modelData
                                            readonly property bool on: Boolean(parentRow[modelData])
                                            implicitWidth: 26
                                            implicitHeight: 24
                                            radius: Math.max(3, theme.controlRadius - 2)
                                            color: on ? theme.accent : theme.surface
                                            border.width: 1
                                            border.color: on ? theme.accent : theme.border
                                            MouseArea {
                                                anchors.fill: parent
                                                enabled: Boolean(ed && ed.connected)
                                                cursorShape: Qt.PointingHandCursor
                                                onClicked: ed.sendAction("set_self_switch", {
                                                    mapId: parentRow.mapId,
                                                    eventId: parentRow.eventId,
                                                    key: modelData,
                                                    value: !on
                                                })
                                            }
                                            Label {
                                                anchors.centerIn: parent
                                                text: modelData
                                                font.weight: Font.DemiBold
                                                font.pixelSize: theme.textSize - 2
                                                color: on ? theme.accentForeground : theme.foreground
                                            }
                                        }
                                    }
                                    AppButton {
                                        text: qsTr("All ON")
                                        enabled: Boolean(ed && ed.connected)
                                        onClicked: ed.sendAction("toggle_all_self_switches", {
                                            mapId: svCard.modelData.mapId,
                                            eventId: svCard.modelData.eventId,
                                            value: true
                                        })
                                    }
                                    AppButton {
                                        text: qsTr("All OFF")
                                        enabled: Boolean(ed && ed.connected)
                                        onClicked: ed.sendAction("toggle_all_self_switches", {
                                            mapId: svCard.modelData.mapId,
                                            eventId: svCard.modelData.eventId,
                                            value: false
                                        })
                                    }
                                }
                            }
                        }
                    }
                }
            }

            // -----------------------------------------------------------------
            // TAB 4: Teleport, Map Events & Common Events
            // -----------------------------------------------------------------
            ColumnLayout {
                spacing: 8

                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: tpBar.implicitHeight + 14
                    radius: theme.panelRadius
                    color: theme.surface
                    border.width: 1
                    border.color: theme.border

                    RowLayout {
                        id: tpBar
                        anchors.fill: parent
                        anchors.margins: 7
                        spacing: 8

                        Label { text: qsTr("Map ID"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                        TextField {
                            id: tpMapId
                            Layout.preferredWidth: 64
                            implicitHeight: 28
                            topInset: 0; bottomInset: 0; topPadding: 3; bottomPadding: 3
                            font.pixelSize: theme.textSize - 1
                            text: ed ? String(ed.mapId || 1) : "1"
                        }
                        Label { text: "X"; font.pixelSize: theme.textSize - 2; color: theme.muted }
                        TextField {
                            id: tpX
                            Layout.preferredWidth: 56
                            implicitHeight: 28
                            topInset: 0; bottomInset: 0; topPadding: 3; bottomPadding: 3
                            font.pixelSize: theme.textSize - 1
                            text: ed ? String(ed.playerX || 0) : "0"
                        }
                        Label { text: "Y"; font.pixelSize: theme.textSize - 2; color: theme.muted }
                        TextField {
                            id: tpY
                            Layout.preferredWidth: 56
                            implicitHeight: 28
                            topInset: 0; bottomInset: 0; topPadding: 3; bottomPadding: 3
                            font.pixelSize: theme.textSize - 1
                            text: ed ? String(ed.playerY || 0) : "0"
                        }
                        AppButton {
                            primary: true
                            text: qsTr("Teleport")
                            enabled: Boolean(ed && ed.connected)
                            onClicked: ed.sendAction("teleport", {
                                mapId: parseInt(tpMapId.text, 10) || 1,
                                x: parseInt(tpX.text, 10) || 0,
                                y: parseInt(tpY.text, 10) || 0
                            })
                        }
                        Item { Layout.fillWidth: true }
                        AppButton {
                            text: qsTr("Load Maps")
                            enabled: Boolean(ed && ed.connected)
                            onClicked: { ed.loadMaps(); ed.loadCommonEvents() }
                        }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    spacing: 8

                    // Maps list
                    Rectangle {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        radius: theme.panelRadius
                        color: theme.surface
                        border.width: 1
                        border.color: theme.border

                        ColumnLayout {
                            anchors.fill: parent
                            anchors.margins: 8
                            spacing: 6

                            RowLayout {
                                Layout.fillWidth: true
                                Label { text: qsTr("Game Maps"); font.weight: Font.DemiBold; font.pixelSize: theme.textSize - 1; color: theme.foreground }
                                TextField {
                                    Layout.fillWidth: true
                                    implicitHeight: 26
                                    topInset: 0; bottomInset: 0; topPadding: 2; bottomPadding: 2
                                    font.pixelSize: theme.textSize - 2
                                    placeholderText: qsTr("Filter maps…")
                                    text: root.mapSearch
                                    onTextEdited: root.mapSearch = text
                                }
                            }

                            ListView {
                                Layout.fillWidth: true
                                Layout.fillHeight: true
                                clip: true
                                spacing: 4
                                boundsBehavior: Flickable.StopAtBounds
                                ScrollBar.vertical: AppScrollBar { id: mapsSb }
                                model: {
                                    const _m = ed ? ed.maps : []
                                    return root.filteredMaps()
                                }
                                delegate: Rectangle {
                                    required property var modelData
                                    width: Math.max(0, ListView.view.width - mapsSb.gutter)
                                    height: 30
                                    radius: theme.controlRadius
                                    color: (ed && ed.mapId === modelData.id)
                                           ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.16)
                                           : theme.background
                                    border.width: 1
                                    border.color: (ed && ed.mapId === modelData.id) ? theme.accent : theme.border

                                    RowLayout {
                                        anchors.fill: parent
                                        anchors.leftMargin: 8
                                        anchors.rightMargin: 6
                                        spacing: 6
                                        Label { text: "#" + modelData.id; font.family: theme.monoFont; font.pixelSize: theme.textSize - 2; color: theme.muted; Layout.preferredWidth: 34 }
                                        Label { Layout.fillWidth: true; text: modelData.name; elide: Text.ElideRight; font.pixelSize: theme.textSize - 2; color: theme.foreground }
                                        AppButton {
                                            text: qsTr("Go")
                                            enabled: Boolean(ed && ed.connected)
                                            onClicked: {
                                                tpMapId.text = String(modelData.id)
                                                tpX.text = "1"
                                                tpY.text = "1"
                                                ed.sendAction("teleport", { mapId: modelData.id, x: 1, y: 1 })
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }

                    // Current Map Events
                    Rectangle {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        radius: theme.panelRadius
                        color: theme.surface
                        border.width: 1
                        border.color: theme.border

                        ColumnLayout {
                            anchors.fill: parent
                            anchors.margins: 8
                            spacing: 6

                            Label { text: qsTr("Current Map Events"); font.weight: Font.DemiBold; font.pixelSize: theme.textSize - 1; color: theme.foreground }

                            ListView {
                                Layout.fillWidth: true
                                Layout.fillHeight: true
                                clip: true
                                spacing: 4
                                boundsBehavior: Flickable.StopAtBounds
                                ScrollBar.vertical: AppScrollBar { id: eventsSb }
                                model: ed ? ed.mapEvents : []
                                delegate: Rectangle {
                                    required property var modelData
                                    width: Math.max(0, ListView.view.width - eventsSb.gutter)
                                    height: 30
                                    radius: theme.controlRadius
                                    color: theme.background
                                    border.width: 1
                                    border.color: theme.border

                                    RowLayout {
                                        anchors.fill: parent
                                        anchors.leftMargin: 8
                                        anchors.rightMargin: 6
                                        spacing: 6
                                        Label { text: "#" + modelData.id; font.family: theme.monoFont; font.pixelSize: theme.textSize - 2; color: theme.muted; Layout.preferredWidth: 32 }
                                        Label { Layout.fillWidth: true; text: modelData.name + " (" + modelData.x + "," + modelData.y + ")"; elide: Text.ElideRight; font.pixelSize: theme.textSize - 2; color: theme.foreground }
                                        AppButton {
                                            text: qsTr("Warp")
                                            enabled: Boolean(ed && ed.connected)
                                            onClicked: ed.sendAction("teleport", { mapId: ed.mapId, x: modelData.x, y: modelData.y })
                                        }
                                    }
                                }
                            }
                        }
                    }

                    // Common Events Runner
                    Rectangle {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        radius: theme.panelRadius
                        color: theme.surface
                        border.width: 1
                        border.color: theme.border

                        ColumnLayout {
                            anchors.fill: parent
                            anchors.margins: 8
                            spacing: 6

                            RowLayout {
                                Layout.fillWidth: true
                                Label { text: qsTr("Common Events"); font.weight: Font.DemiBold; font.pixelSize: theme.textSize - 1; color: theme.foreground }
                                TextField {
                                    Layout.fillWidth: true
                                    implicitHeight: 26
                                    topInset: 0; bottomInset: 0; topPadding: 2; bottomPadding: 2
                                    font.pixelSize: theme.textSize - 2
                                    placeholderText: qsTr("Filter events…")
                                    text: root.ceSearch
                                    onTextEdited: root.ceSearch = text
                                }
                            }

                            ListView {
                                Layout.fillWidth: true
                                Layout.fillHeight: true
                                clip: true
                                spacing: 4
                                boundsBehavior: Flickable.StopAtBounds
                                ScrollBar.vertical: AppScrollBar { id: ceSb }
                                model: {
                                    const _ce = ed ? ed.commonEvents : []
                                    return root.filteredCommonEvents()
                                }
                                delegate: Rectangle {
                                    required property var modelData
                                    width: Math.max(0, ListView.view.width - ceSb.gutter)
                                    height: 30
                                    radius: theme.controlRadius
                                    color: theme.background
                                    border.width: 1
                                    border.color: theme.border

                                    RowLayout {
                                        anchors.fill: parent
                                        anchors.leftMargin: 8
                                        anchors.rightMargin: 6
                                        spacing: 6
                                        Label { text: "#" + modelData.id; font.family: theme.monoFont; font.pixelSize: theme.textSize - 2; color: theme.muted; Layout.preferredWidth: 32 }
                                        Label { Layout.fillWidth: true; text: modelData.name; elide: Text.ElideRight; font.pixelSize: theme.textSize - 2; color: theme.foreground }
                                        AppButton {
                                            text: qsTr("Run")
                                            enabled: Boolean(ed && ed.connected)
                                            onClicked: ed.sendAction("run_common_event", { id: modelData.id })
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }

            // -----------------------------------------------------------------
            // TAB 5: Scene Manager, Permissions, Recovery & Live JS Console
            // -----------------------------------------------------------------
            ColumnLayout {
                spacing: 8

                // Scene Manager
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: smCol.implicitHeight + 16
                    radius: theme.panelRadius
                    color: theme.surface
                    border.width: 1
                    border.color: theme.border

                    ColumnLayout {
                        id: smCol
                        anchors.fill: parent
                        anchors.margins: 8
                        spacing: 6

                        Label { text: qsTr("Scene Manager"); font.weight: Font.DemiBold; font.pixelSize: theme.textSize - 1; color: theme.foreground }

                        Flow {
                            Layout.fillWidth: true
                            spacing: 6
                            Repeater {
                                model: [
                                    { n: "save", label: qsTr("Save") },
                                    { n: "load", label: qsTr("Load") },
                                    { n: "menu", label: qsTr("Menu") },
                                    { n: "options", label: qsTr("Options") },
                                    { n: "status", label: qsTr("Status") },
                                    { n: "equip", label: qsTr("Equip") },
                                    { n: "skill", label: qsTr("Skill") },
                                    { n: "item", label: qsTr("Item") },
                                    { n: "debug", label: qsTr("Debug (F9)") },
                                    { n: "map", label: qsTr("Go To Map") },
                                    { n: "title", label: qsTr("Go To Title") }
                                ]
                                AppButton {
                                    required property var modelData
                                    text: modelData.label
                                    enabled: Boolean(ed && ed.connected)
                                    onClicked: ed.sendAction("open_scene", { name: modelData.n })
                                }
                            }
                            AppButton {
                                text: qsTr("Pop Scene")
                                enabled: Boolean(ed && ed.connected)
                                onClicked: ed.sendAction("scene_pop")
                            }
                        }
                    }
                }

                // Permissions & Recovery / Unstuck
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: recCol.implicitHeight + 16
                    radius: theme.panelRadius
                    color: theme.surface
                    border.width: 1
                    border.color: theme.border

                    ColumnLayout {
                        id: recCol
                        anchors.fill: parent
                        anchors.margins: 8
                        spacing: 6

                        Label { text: qsTr("Permissions & Error Recovery"); font.weight: Font.DemiBold; font.pixelSize: theme.textSize - 1; color: theme.foreground }

                        Flow {
                            Layout.fillWidth: true
                            spacing: 12
                            CheckBox {
                                text: qsTr("Force Enable Save")
                                font.pixelSize: theme.textSize - 2
                                enabled: Boolean(ed && ed.connected)
                                checked: Boolean(root.cheats.forceEnableSave)
                                onToggled: ed.setCheat("forceEnableSave", checked)
                            }
                            CheckBox {
                                text: qsTr("Force Enable Menu")
                                font.pixelSize: theme.textSize - 2
                                enabled: Boolean(ed && ed.connected)
                                checked: Boolean(root.cheats.forceEnableMenu)
                                onToggled: ed.setCheat("forceEnableMenu", checked)
                            }
                            CheckBox {
                                text: qsTr("Force Enable Formation")
                                font.pixelSize: theme.textSize - 2
                                enabled: Boolean(ed && ed.connected)
                                checked: Boolean(root.cheats.forceEnableFormation)
                                onToggled: ed.setCheat("forceEnableFormation", checked)
                            }
                            CheckBox {
                                text: qsTr("Suppress Resource / Script Errors")
                                font.pixelSize: theme.textSize - 2
                                enabled: Boolean(ed && ed.connected)
                                checked: Boolean(root.cheats.fixResourceErrors)
                                onToggled: ed.setCheat("fixResourceErrors", checked)
                            }
                        }

                        Flow {
                            Layout.fillWidth: true
                            spacing: 6
                            AppButton {
                                primary: true
                                text: qsTr("Fix Freeze / Unstuck")
                                enabled: Boolean(ed && ed.connected)
                                onClicked: ed.sendAction("fix_freeze")
                            }
                            AppButton {
                                text: qsTr("Clear Current Event")
                                enabled: Boolean(ed && ed.connected)
                                onClicked: ed.sendAction("clear_event")
                            }
                            AppButton {
                                text: qsTr("Clear Move Route")
                                enabled: Boolean(ed && ed.connected)
                                onClicked: ed.sendAction("clear_move_route")
                            }
                            AppButton {
                                text: qsTr("Clear All Pictures")
                                enabled: Boolean(ed && ed.connected)
                                onClicked: ed.sendAction("erase_pictures")
                            }
                            AppButton {
                                text: qsTr("Fade-in Screen")
                                enabled: Boolean(ed && ed.connected)
                                onClicked: ed.sendAction("fade_in_screen")
                            }
                            AppButton {
                                text: qsTr("Close Windows")
                                enabled: Boolean(ed && ed.connected)
                                onClicked: ed.sendAction("close_all_windows")
                            }
                        }
                    }
                }

                // Live JS Console
                Rectangle {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    radius: theme.panelRadius
                    color: theme.surface
                    border.width: 1
                    border.color: theme.border

                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: 8
                        spacing: 6

                        RowLayout {
                            Layout.fillWidth: true
                            Label { text: qsTr("Live JS Console (Eval in Game)"); font.weight: Font.DemiBold; font.pixelSize: theme.textSize - 1; color: theme.foreground }
                            Item { Layout.fillWidth: true }
                            AppButton {
                                text: qsTr("Clear")
                                onClicked: ed.clearEvalLog()
                            }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 6
                            TextField {
                                id: jsInput
                                Layout.fillWidth: true
                                implicitHeight: 30
                                topInset: 0; bottomInset: 0; topPadding: 4; bottomPadding: 4
                                font.family: theme.monoFont
                                font.pixelSize: theme.textSize - 2
                                placeholderText: qsTr("e.g. $gameParty.gainGold(5000) or $gameVariables.value(1)")
                                onAccepted: {
                                    if (ed && ed.connected && text.trim().length > 0) {
                                        ed.evalJs(text)
                                        text = ""
                                    }
                                }
                            }
                            AppButton {
                                primary: true
                                text: qsTr("Run JS")
                                enabled: Boolean(ed && ed.connected && jsInput.text.trim().length > 0)
                                onClicked: {
                                    ed.evalJs(jsInput.text)
                                    jsInput.text = ""
                                }
                            }
                        }

                        Flickable {
                            id: jsLogFlick
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            clip: true
                            contentWidth: width
                            contentHeight: Math.max(height, jsLogArea.implicitHeight)
                            boundsBehavior: Flickable.StopAtBounds
                            ScrollBar.vertical: AppScrollBar { id: jsLogSb }
                            TextArea {
                                id: jsLogArea
                                width: Math.max(0, jsLogFlick.width - jsLogSb.gutter)
                                height: implicitHeight
                                readOnly: true
                                wrapMode: TextEdit.Wrap
                                padding: 0
                                font.family: theme.monoFont
                                font.pixelSize: Math.max(10, theme.textSize - 3)
                                color: theme.foreground
                                background: null
                                text: (ed && ed.evalLog) ? ed.evalLog : qsTr("Run any JavaScript expression directly inside the RPG Maker runtime.")
                            }
                        }
                    }
                }
            }
        }
    }
}

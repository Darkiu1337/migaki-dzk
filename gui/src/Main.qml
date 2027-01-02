import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts
import QtQuick.Window

ApplicationWindow {
    id: win
    width: 1060
    height: 700
    minimumWidth: 680
    minimumHeight: 500
    visible: true
    title: "Migaki"
    color: theme.background
    font.family: theme.uiFont

    Material.theme: theme.light ? Material.Light : Material.Dark
    Material.accent: theme.accent
    Material.background: theme.background
    Material.foreground: theme.foreground

    readonly property bool rightToLeft: Qt.application.layoutDirection === Qt.RightToLeft
    // 0: Visuals, 1: Runner Tools, 2: System, 3: Logs, 4: Memory, 5: Catalog
    property int activeTab: 0
    property bool filtersExpanded: false
    property bool memoryPopoutOpen: false
    property var memoryPopoutWindow: null
    property bool preloadTabs: false
    property bool memoryTabVisited: false
    property string logSearch: ""
    property bool comboPopupOpen: false
    property var comboPopupOwner: null

    function filteredLogText() {
        const raw = backend.logText || ""
        if (logSearch.trim().length === 0)
            return raw.length > 0 ? raw : qsTr("No logs yet.")
        const q = logSearch.trim().toLowerCase()
        const kept = raw.split("\n").filter(function(line) { return line.toLowerCase().indexOf(q) !== -1 })
        return kept.length > 0 ? kept.join("\n") : qsTr("No matching lines.")
    }

    function openMemoryPopout() {
        if (!memoryPopoutWindow) {
            memoryPopoutWindow = memoryPopoutComp.createObject(win)
        }
        memoryPopoutOpen = true
        if (memoryPopoutWindow) {
            memoryPopoutWindow.show()
            memoryPopoutWindow.raise()
            memoryPopoutWindow.requestActivate()
        }
        if (backend.memoryScanner)
            backend.memoryScanner.refreshActive = true
    }

    function closeMemoryPopout() {
        memoryPopoutOpen = false
        if (memoryPopoutWindow) {
            memoryPopoutWindow.destroy()
            memoryPopoutWindow = null
        }
        if (backend.memoryScanner) {
            backend.memoryScanner.refreshActive = (activeTab === 4)
            if (activeTab !== 4)
                backend.memoryScanner.hexViewVisible = false
        }
    }

    onActiveTabChanged: {
        if (activeTab === 4)
            memoryTabVisited = true
        backend.activeTab = activeTab
        backend.previewActive = (activeTab === 3)
        if (backend.memoryScanner) {
            backend.memoryScanner.refreshActive = (activeTab === 4 || memoryPopoutOpen)
            if (activeTab !== 4 && !memoryPopoutOpen)
                backend.memoryScanner.hexViewVisible = false
        }
        Qt.callLater(function() {
            if (!tabStripFlick || !tabRow || tabStripFlick.contentWidth <= tabStripFlick.width)
                return
            const items = tabRow.children
            for (let i = 0; i < items.length; ++i) {
                const it = items[i]
                if (it && it.objectName === "detailTab_" + win.activeTab) {
                    const left = it.x
                    const right = it.x + it.width + 6
                    if (left < tabStripFlick.contentX)
                        tabStripFlick.contentX = Math.max(0, left - 4)
                    else if (right > tabStripFlick.contentX + tabStripFlick.width)
                        tabStripFlick.contentX = Math.min(tabStripFlick.contentWidth - tabStripFlick.width, right - tabStripFlick.width)
                    break
                }
            }
        })
    }
    Component.onCompleted: {
        backend.activeTab = activeTab
        backend.previewActive = (activeTab === 3)
        if (backend.memoryScanner) {
            backend.memoryScanner.refreshActive = (activeTab === 4 || memoryPopoutOpen)
            if (activeTab !== 4 && !memoryPopoutOpen)
                backend.memoryScanner.hexViewVisible = false
        }
    }

    // Preload secondary tabs asynchronously after first frame so tab switching
    // is instant while startup stays light.
    Timer {
        interval: 300
        running: true
        repeat: false
        onTriggered: win.preloadTabs = true
    }

    readonly property bool textInputFocused: {
        const item = win.activeFocusItem
        return Boolean(item && (item instanceof TextInput || item instanceof TextEdit))
    }
    readonly property Item focusedControl: {
        let item = win.activeFocusItem
        while (item) {
            if (item.activeFocusOnTab === true)
                return item
            item = item.parent
        }
        return null
    }
    readonly property bool focusedInteractive: focusedControl !== null
    // Single-letter shortcuts stay available after focusing a control (unless
    // typing in a field/dialog); activation keys yield to the focused control.
    readonly property bool shortcutsEnabled: !win.typing
    readonly property bool activationShortcutsEnabled: shortcutsEnabled && !win.focusedInteractive
    readonly property bool typing: dialogs.anyOpen || textInputFocused || win.comboPopupOpen
    readonly property var curGame: backend.selectedGame
    readonly property bool hasSelection: Boolean(backend.selectedGid && curGame && curGame.gid)
    readonly property bool curArchived: Boolean(curGame && curGame.catalog && curGame.catalog.archived === "1")

    // Intercept WM close requests (e.g. Hyprland Mod+Q) when a submenu/dialog is open
    // so only the active dialog closes instead of terminating the whole launcher.
    onClosing: function(close) {
        if (dialogs.anyOpen) {
            close.accepted = false
            dialogs.closeActive()
        }
    }

    // Keyboard-first shortcuts (Omarchy standard). Single-key shortcuts are
    // suppressed whenever an interactive control has focus so Space/Enter/etc.
    // activate that control instead of launching/stopping a game.
    Shortcut { sequence: "?"; enabled: win.shortcutsEnabled; onActivated: dialogs.toggleHelp() }
    Shortcut { sequence: "Q"; enabled: win.shortcutsEnabled; onActivated: Qt.quit() }
    Shortcut { sequence: "N"; enabled: win.shortcutsEnabled; onActivated: dialogs.openAdd() }
    Shortcut { sequence: "S"; enabled: win.shortcutsEnabled; onActivated: dialogs.openFolderScan() }
    Shortcut { sequence: "D"; enabled: win.shortcutsEnabled; onActivated: dialogs.openDoctor() }
    Shortcut { sequence: ","; enabled: win.shortcutsEnabled; onActivated: dialogs.openSettings() }
    Shortcut { sequence: "Ctrl+,"; enabled: win.shortcutsEnabled; onActivated: dialogs.openSettings() }
    Shortcut { sequence: "/"; enabled: win.shortcutsEnabled; onActivated: searchField.forceActiveFocus() }
    Shortcut { sequence: "Up"; enabled: win.activationShortcutsEnabled; onActivated: backend.selectRelative(-1) }
    Shortcut { sequence: "Down"; enabled: win.activationShortcutsEnabled; onActivated: backend.selectRelative(1) }
    Shortcut { sequence: "1"; enabled: win.shortcutsEnabled; onActivated: win.activeTab = 0 }
    Shortcut { sequence: "2"; enabled: win.shortcutsEnabled; onActivated: win.activeTab = 1 }
    Shortcut { sequence: "3"; enabled: win.shortcutsEnabled; onActivated: win.activeTab = 2 }
    Shortcut { sequence: "4"; enabled: win.shortcutsEnabled; onActivated: win.activeTab = 3 }
    Shortcut { sequence: "5"; enabled: win.shortcutsEnabled; onActivated: win.activeTab = 4 }
    Shortcut { sequence: "6"; enabled: win.shortcutsEnabled; onActivated: win.activeTab = 5 }
    Shortcut {
        sequence: "Space"
        enabled: win.activationShortcutsEnabled && win.hasSelection && !win.curArchived && (!backend.running || backend.runningGid === backend.selectedGid)
        onActivated: (backend.running && backend.runningGid === backend.selectedGid)
                     ? backend.stopGame() : backend.launchSelected("normal")
    }
    Shortcut {
        sequence: "U"
        enabled: win.activationShortcutsEnabled && win.hasSelection && !win.curArchived && !backend.running
        onActivated: backend.launchSelected("unfiltered")
    }

    Item {
        anchors.fill: parent
        LayoutMirroring.enabled: win.rightToLeft
        LayoutMirroring.childrenInherit: true

        // =================================================================
        // Master-Detail Split
        // =================================================================
        RowLayout {
            anchors.fill: parent
            spacing: 0

            // --- Left Sidebar: Library (responsive width for tiling WMs) ---
                Rectangle {
                    id: sidebarPanel
                    Layout.preferredWidth: Math.round(Math.max(176, Math.min(264, win.width * 0.23)))
                    Layout.minimumWidth: 176
                    Layout.fillHeight: true
                    color: theme.sidebar

                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: 12
                        spacing: 10

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            Timer {
                                id: searchDebounce
                                interval: 85
                                repeat: false
                                onTriggered: backend.searchQuery = searchField.text
                            }
                            AppTextField {
                                id: searchField
                                objectName: "searchField"
                                Layout.fillWidth: true
                                implicitHeight: 34
                                searchStyle: true
                                showClear: true
                                placeholderText: sidebarPanel.width < 200 ? qsTr("Search…") : qsTr("Search library… (/)")
                                text: backend.searchQuery
                                onTextEdited: {
                                    if (text.length === 0) {
                                        searchDebounce.stop()
                                        backend.searchQuery = ""
                                    } else {
                                        searchDebounce.restart()
                                    }
                                }
                                Keys.onEscapePressed: {
                                    searchDebounce.stop()
                                    backend.searchQuery = ""
                                    searchField.focus = false
                                }
                            }
                            AppButton {
                                objectName: "sidebarFilterToggle"
                                compact: true
                                implicitHeight: 34
                                implicitWidth: backend.activeFilterCount > 0 ? 44 : 34
                                ghost: !win.filtersExpanded && backend.activeFilterCount === 0
                                iconName: "filter"
                                text: backend.activeFilterCount > 0 ? String(backend.activeFilterCount) : ""
                                tooltip: qsTr("Filters & sort")
                                onClicked: win.filtersExpanded = !win.filtersExpanded
                            }
                        }

                        // Compact full-width availability segmented filter
                        Rectangle {
                            Layout.fillWidth: true
                            implicitHeight: 26
                            radius: Math.max(4, theme.controlRadius - 1)
                            color: theme.surfaceRecessed
                            border.width: 1
                            border.color: theme.borderSubtle

                            RowLayout {
                                anchors.fill: parent
                                anchors.margins: 2
                                spacing: 1
                                Repeater {
                                    model: [
                                        { val: "all", lbl: qsTr("All"), shortLbl: qsTr("All") },
                                        { val: "installed", lbl: qsTr("Installed"), shortLbl: qsTr("Inst.") },
                                        { val: "archived", lbl: qsTr("Archived"), shortLbl: qsTr("Arch.") }
                                    ]
                                    Rectangle {
                                        required property var modelData
                                        readonly property bool act: backend.availabilityFilter === modelData.val
                                        Layout.fillWidth: true
                                        Layout.fillHeight: true
                                        radius: Math.max(3, theme.controlRadius - 2)
                                        color: act ? theme.surfaceElevated : (avHov.hovered ? theme.surfaceHover : "transparent")
                                        border.width: act ? 1 : 0
                                        border.color: theme.borderStrong
                                        ToolTip.visible: avHov.hovered && sidebarPanel.width < 205
                                        ToolTip.delay: 300
                                        ToolTip.text: modelData.lbl
                                        Label {
                                            anchors.centerIn: parent
                                            width: parent.width - 2
                                            horizontalAlignment: Text.AlignHCenter
                                            elide: Text.ElideRight
                                            text: sidebarPanel.width < 205 ? modelData.shortLbl : modelData.lbl
                                            font.pixelSize: Math.max(9.5, theme.textSize - 3.5)
                                            font.weight: act ? Font.DemiBold : Font.Medium
                                            color: act ? theme.foreground : theme.muted
                                        }
                                        HoverHandler { id: avHov; cursorShape: Qt.PointingHandCursor }
                                        TapHandler { onTapped: backend.availabilityFilter = modelData.val }
                                    }
                                }
                            }
                        }

                        // Collapsible filter/sort controls
                        ColumnLayout {
                            Layout.fillWidth: true
                            visible: win.filtersExpanded
                            spacing: 6

                            AppComboBox {
                                Layout.fillWidth: true
                                implicitHeight: 28
                                fontSize: Math.max(10, theme.textSize - 3)
                                accessibleLabel: qsTr("Filter by my status")
                                readonly property var items: [
                                    { value: "all", label: qsTr("My status: All") },
                                    { value: "playing", label: qsTr("Playing") },
                                    { value: "waiting_update", label: qsTr("Waiting for Update") },
                                    { value: "backlog", label: qsTr("Backlog") },
                                    { value: "on_hold", label: qsTr("On Hold") },
                                    { value: "completed", label: qsTr("Completed") },
                                    { value: "dropped", label: qsTr("Dropped") }
                                ]
                                model: items
                                textRole: "label"
                                currentIndex: {
                                    for (let i = 0; i < items.length; ++i)
                                        if (items[i].value === backend.userStatusFilter) return i
                                    return 0
                                }
                                onActivated: function(idx) {
                                    if (idx >= 0 && idx < items.length)
                                        backend.userStatusFilter = items[idx].value
                                }
                            }

                            AppComboBox {
                                Layout.fillWidth: true
                                implicitHeight: 28
                                fontSize: Math.max(10, theme.textSize - 3)
                                accessibleLabel: qsTr("Filter by game status")
                                readonly property var items: [
                                    { value: "all", label: qsTr("Game status: All") },
                                    { value: "ongoing", label: qsTr("Ongoing") },
                                    { value: "completed", label: qsTr("Completed") },
                                    { value: "on_hold", label: qsTr("On Hold") },
                                    { value: "abandoned", label: qsTr("Abandoned") }
                                ]
                                model: items
                                textRole: "label"
                                currentIndex: {
                                    for (let i = 0; i < items.length; ++i)
                                        if (items[i].value === backend.devStatusFilter) return i
                                    return 0
                                }
                                onActivated: function(idx) {
                                    if (idx >= 0 && idx < items.length)
                                        backend.devStatusFilter = items[idx].value
                                }
                            }

                            AppComboBox {
                                objectName: "sidebarRunnerFilterCombo"
                                Layout.fillWidth: true
                                implicitHeight: 28
                                fontSize: Math.max(10, theme.textSize - 3)
                                accessibleLabel: qsTr("Filter by runner")
                                readonly property var items: [
                                    { value: "all", label: qsTr("Runner: All") },
                                    { value: "proton", label: "Proton" },
                                    { value: "rpgmaker", label: "RPG Maker" },
                                    { value: "native", label: "Native" }
                                ]
                                model: items
                                textRole: "label"
                                currentIndex: {
                                    for (let i = 0; i < items.length; ++i)
                                        if (items[i].value === backend.runnerFilter) return i
                                    return 0
                                }
                                onActivated: function(idx) {
                                    if (idx >= 0 && idx < items.length)
                                        backend.runnerFilter = items[idx].value
                                }
                            }

                            AppComboBox {
                                objectName: "sidebarTagFilterCombo"
                                Layout.fillWidth: true
                                visible: backend.availableTags.length > 0
                                implicitHeight: 28
                                fontSize: Math.max(10, theme.textSize - 3)
                                accessibleLabel: qsTr("Filter by tag")
                                readonly property var items: {
                                    void translator.language
                                    const out = [{ value: "", label: qsTr("Tag: All") }]
                                    const list = backend.availableTags || []
                                    for (let i = 0; i < list.length; ++i) {
                                        out.push({
                                            value: String(list[i].tag || ""),
                                            label: String(list[i].tag || "") + " (" + Number(list[i].count || 0) + ")"
                                        })
                                    }
                                    return out
                                }
                                model: items
                                textRole: "label"
                                currentIndex: {
                                    const cur = backend.tagFilter.toLowerCase()
                                    for (let i = 0; i < items.length; ++i)
                                        if (items[i].value.toLowerCase() === cur) return i
                                    return 0
                                }
                                onActivated: function(idx) {
                                    if (idx >= 0 && idx < items.length)
                                        backend.tagFilter = items[idx].value
                                }
                            }

                            AppComboBox {
                                Layout.fillWidth: true
                                implicitHeight: 28
                                fontSize: Math.max(10, theme.textSize - 3)
                                accessibleLabel: qsTr("Sort library")
                                readonly property var items: [
                                    { value: "name", label: qsTr("Sort: Name") },
                                    { value: "user_status", label: qsTr("Sort: My Status") },
                                    { value: "rating", label: qsTr("Sort: Rating") },
                                    { value: "updates", label: qsTr("Sort: Updates") },
                                    { value: "recent", label: qsTr("Sort: Recently Added") }
                                ]
                                model: items
                                textRole: "label"
                                currentIndex: {
                                    for (let i = 0; i < items.length; ++i)
                                        if (items[i].value === backend.sortBy) return i
                                    return 0
                                }
                                onActivated: function(idx) {
                                    if (idx >= 0 && idx < items.length)
                                        backend.sortBy = items[idx].value
                                }
                            }

                            Flow {
                                Layout.fillWidth: true
                                spacing: 4
                                AppButton {
                                    compact: true
                                    ghost: !backend.favoriteOnly
                                    iconName: backend.favoriteOnly ? "star-filled" : "star"
                                    text: qsTr("Fav")
                                    onClicked: backend.favoriteOnly = !backend.favoriteOnly
                                }
                                AppButton {
                                    compact: true
                                    ghost: !backend.updatesOnly
                                    iconName: "arrow-up-circle"
                                    text: backend.updatesAvailableCount > 0
                                          ? qsTr("Updates (%1)").arg(backend.updatesAvailableCount)
                                          : qsTr("Updates")
                                    onClicked: backend.updatesOnly = !backend.updatesOnly
                                }
                                AppButton {
                                    objectName: "batchModeToggleBtn"
                                    compact: true
                                    ghost: !backend.batchMode
                                    text: backend.batchMode ? qsTr("Done") : qsTr("Select")
                                    onClicked: backend.setBatchMode(!backend.batchMode)
                                }
                                AppButton {
                                    compact: true
                                    ghost: true
                                    visible: backend.activeFilterCount > 0 || backend.searchQuery.length > 0
                                    text: qsTr("Clear Filters")
                                    onClicked: backend.clearCatalogFilters()
                                }
                            }

                            AppButton {
                                Layout.fillWidth: true
                                compact: true
                                iconName: "refresh"
                                enabled: !backend.catalogUpdatesBusy
                                text: backend.catalogUpdatesBusy ? qsTr("Checking…") : qsTr("Check Updates")
                                onClicked: backend.checkCatalogUpdates("")
                            }

                            AppButton {
                                objectName: "sidebarAutoEnrichBtn"
                                Layout.fillWidth: true
                                compact: true
                                iconName: "sparkles"
                                enabled: !backend.catalogEnrichBusy
                                text: backend.catalogEnrichBusy ? qsTr("Enriching…") : qsTr("Auto-fill Metadata")
                                onClicked: backend.autoEnrichLibrary(false)
                            }
                        }

                        Item {
                            Layout.fillWidth: true
                            Layout.fillHeight: true

                            ListView {
                                id: gameList
                                objectName: "gameList"
                                anchors.fill: parent
                                clip: true
                                pixelAligned: true
                                spacing: 4
                                cacheBuffer: 300
                                model: backend.gamesModel

                                contentWidth: width
                                ScrollBar.vertical: AppScrollBar { id: gameListSb }

                                delegate: Item {
                                    id: rowDelegate
                                    objectName: "gameRow_" + gid
                                    required property int index
                                    required property string gid
                                    required property string name
                                    required property string runnerLabel
                                    required property string modeTag
                                    required property string icon
                                    required property bool shadersOn
                                    required property bool upscaleOn
                                    required property bool running
                                    required property bool missing
                                    required property bool archived
                                    required property string userStatus
                                    required property bool favorite
                                    required property bool updateAvailable
                                    required property string path
                                    required property bool batchSelected
                                    readonly property bool isSelected: gid === backend.selectedGid

                                    width: ListView.view.width - gameListSb.gutter
                                    height: 60
                                    activeFocusOnTab: true
                                    Accessible.role: Accessible.ListItem
                                    Accessible.name: rowDelegate.name + " — " + rowDelegate.runnerLabel
                                                    + (rowDelegate.modeTag.length > 0 ? " · " + rowDelegate.modeTag : "")
                                                    + (rowDelegate.favorite ? " · " + qsTr("Favorite") : "")
                                                    + (rowDelegate.updateAvailable ? " · " + qsTr("Update Available") : "")
                                                    + (rowDelegate.missing ? " · " + qsTr("Missing") : "")
                                    Accessible.description: rowDelegate.path
                                    Accessible.selected: rowDelegate.isSelected
                                    Accessible.focusable: true
                                    Keys.onReturnPressed: function(event) {
                                        backend.selectGame(rowDelegate.gid)
                                        event.accepted = true
                                    }
                                    Keys.onEnterPressed: function(event) {
                                        backend.selectGame(rowDelegate.gid)
                                        event.accepted = true
                                    }
                                    Keys.onSpacePressed: function(event) {
                                        backend.selectGame(rowDelegate.gid)
                                        event.accepted = true
                                    }

                                    HoverHandler {
                                        id: rowHover
                                        cursorShape: Qt.PointingHandCursor
                                    }
                                    TapHandler {
                                        onTapped: {
                                            if (backend.batchMode)
                                                backend.toggleBatchSelect(rowDelegate.gid)
                                            else
                                                backend.selectGame(rowDelegate.gid)
                                        }
                                    }

                                    Rectangle {
                                        anchors.fill: parent
                                        radius: theme.controlRadius
                                        color: rowDelegate.isSelected
                                               ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, theme.light ? 0.13 : 0.12)
                                               : (rowHover.hovered ? theme.surfaceHover
                                                                   : Qt.rgba(theme.foreground.r, theme.foreground.g, theme.foreground.b, 0))
                                        border.width: (rowDelegate.activeFocus || rowDelegate.isSelected) ? (rowDelegate.activeFocus ? 2 : 1) : 1
                                        border.color: rowDelegate.activeFocus
                                                      ? theme.accent
                                                      : (rowDelegate.isSelected
                                                         ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.45)
                                                         : (rowHover.hovered ? theme.borderSubtle : "transparent"))

                                        // Signature accent active indicator pill
                                        Rectangle {
                                            visible: rowDelegate.isSelected
                                            width: 3
                                            height: parent.height - 16
                                            anchors.verticalCenter: parent.verticalCenter
                                            anchors.left: parent.left
                                            anchors.leftMargin: 3
                                            radius: 1.5
                                            color: theme.accent
                                        }

                                        // Batch selection indicator (visible only in batch mode)
                                        Rectangle {
                                            visible: backend.batchMode
                                            width: 16
                                            height: 16
                                            radius: 4
                                            anchors.left: parent.left
                                            anchors.leftMargin: 8
                                            anchors.verticalCenter: parent.verticalCenter
                                            color: rowDelegate.batchSelected ? theme.accent : theme.surfaceRecessed
                                            border.width: 1
                                            border.color: rowDelegate.batchSelected ? theme.accent : theme.borderStrong
                                            AppIcon {
                                                anchors.centerIn: parent
                                                visible: rowDelegate.batchSelected
                                                name: "check"
                                                size: 11
                                                color: theme.accentForeground
                                            }
                                        }

                                        Rectangle {
                                            id: rowIconBox
                                            width: 34
                                            height: 34
                                            anchors.left: parent.left
                                            anchors.leftMargin: backend.batchMode ? 30 : 11
                                            anchors.verticalCenter: parent.verticalCenter
                                            radius: theme.controlRadius
                                            color: rowDelegate.isSelected ? theme.surfaceElevated : theme.surface
                                            border.width: 1
                                            border.color: rowDelegate.isSelected
                                                          ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.45)
                                                          : theme.borderSubtle

                                            Image {
                                                anchors.fill: parent
                                                anchors.margins: 3
                                                source: rowDelegate.icon
                                                sourceSize.width: 64
                                                sourceSize.height: 64
                                                smooth: true
                                                mipmap: true
                                                asynchronous: true
                                                cache: true
                                                fillMode: Image.PreserveAspectFit
                                                visible: status === Image.Ready
                                            }
                                            Label {
                                                anchors.centerIn: parent
                                                visible: rowDelegate.icon.length === 0
                                                text: (rowDelegate.name || "M").substring(0, 1).toUpperCase()
                                                font.weight: Font.DemiBold
                                                font.pixelSize: theme.textSize + 1
                                                color: rowDelegate.isSelected ? theme.accent : theme.accentSecondary
                                            }
                                        }

                                        Item {
                                            anchors.left: rowIconBox.right
                                            anchors.leftMargin: 10
                                            anchors.right: parent.right
                                            anchors.rightMargin: 10
                                            anchors.verticalCenter: parent.verticalCenter
                                            height: rowTitleLbl.implicitHeight + rowSubItem.implicitHeight + 2

                                            RowLayout {
                                                id: rowTitleLbl
                                                anchors.left: parent.left
                                                anchors.right: parent.right
                                                anchors.top: parent.top
                                                spacing: 4

                                                Label {
                                                    Layout.fillWidth: true
                                                    text: rowDelegate.name
                                                    elide: Text.ElideRight
                                                    font.pixelSize: theme.textSize - 1
                                                    font.weight: rowDelegate.isSelected ? Font.DemiBold : Font.Medium
                                                    color: rowDelegate.archived ? theme.textSecondary : theme.foreground
                                                }
                                                AppIcon {
                                                    visible: rowDelegate.updateAvailable
                                                    Layout.preferredWidth: 13
                                                    Layout.preferredHeight: 13
                                                    name: "arrow-up-circle"
                                                    size: 13
                                                    color: theme.warning
                                                }
                                                AppIcon {
                                                    visible: rowDelegate.favorite
                                                    Layout.preferredWidth: 12
                                                    Layout.preferredHeight: 12
                                                    name: "star-filled"
                                                    size: 12
                                                    color: theme.warning
                                                }
                                            }

                                            Item {
                                                id: rowSubItem
                                                anchors.left: parent.left
                                                anchors.right: parent.right
                                                anchors.top: rowTitleLbl.bottom
                                                anchors.topMargin: 2
                                                implicitHeight: Math.max(rowRunnerLbl.implicitHeight, rowModeLbl.implicitHeight)
                                                height: implicitHeight

                                                Label {
                                                    id: rowRunnerLbl
                                                    anchors.left: parent.left
                                                    anchors.verticalCenter: parent.verticalCenter
                                                    text: rowDelegate.runnerLabel
                                                    font.pixelSize: Math.max(10, theme.textSize - 3)
                                                    color: theme.muted
                                                }

                                                Label {
                                                    id: rowDotSep
                                                    anchors.left: rowRunnerLbl.right
                                                    anchors.leftMargin: 5
                                                    anchors.verticalCenter: parent.verticalCenter
                                                    text: "·"
                                                    font.pixelSize: Math.max(10, theme.textSize - 3)
                                                    color: theme.muted
                                                }

                                                Label {
                                                    id: rowModeLbl
                                                    anchors.left: rowDotSep.right
                                                    anchors.leftMargin: 5
                                                    anchors.right: rowRunDot.visible ? rowRunDot.left : parent.right
                                                    anchors.rightMargin: rowRunDot.visible ? 5 : 0
                                                    anchors.verticalCenter: parent.verticalCenter
                                                    text: rowDelegate.modeTag
                                                          + (rowDelegate.missing ? " · " + qsTr("Missing") : "")
                                                    elide: Text.ElideRight
                                                    font.pixelSize: Math.max(10, theme.textSize - 3)
                                                    font.weight: Font.Medium
                                                    color: rowDelegate.missing
                                                           ? theme.danger
                                                           : (rowDelegate.archived
                                                              ? theme.muted
                                                              : (rowDelegate.upscaleOn
                                                                 ? theme.accentSecondary
                                                                 : (rowDelegate.shadersOn ? theme.accent : theme.muted)))
                                                }

                                                Rectangle {
                                                    id: rowRunDot
                                                    visible: rowDelegate.running
                                                    width: 7
                                                    height: 7
                                                    radius: 4
                                                    anchors.right: parent.right
                                                    anchors.verticalCenter: parent.verticalCenter
                                                    color: theme.success
                                                }
                                            }
                                        }
                                    }
                                }
                            }

                            ColumnLayout {
                                anchors.centerIn: parent
                                width: parent.width - 16
                                visible: gameList.count === 0
                                spacing: 8
                                Label {
                                    Layout.fillWidth: true
                                    horizontalAlignment: Text.AlignHCenter
                                    wrapMode: Text.Wrap
                                    text: backend.totalGameCount === 0
                                          ? qsTr("Press N to add a game")
                                          : qsTr("No games match the current filters.")
                                    color: theme.muted
                                    font.pixelSize: theme.textSize - 2
                                }
                                AppButton {
                                    Layout.alignment: Qt.AlignHCenter
                                    compact: true
                                    visible: backend.totalGameCount > 0 && (backend.activeFilterCount > 0 || backend.searchQuery.length > 0)
                                    text: qsTr("Clear Filters")
                                    onClicked: backend.clearCatalogFilters()
                                }
                            }
                        }

                        Rectangle {
                            Layout.fillWidth: true
                            Layout.preferredHeight: 1
                            color: theme.border
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            visible: backend.batchMode
                            spacing: 4
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 4
                                Label {
                                    Layout.fillWidth: true
                                    font.pixelSize: Math.max(10, theme.textSize - 3)
                                    color: theme.foreground
                                    text: backend.batchSelectedCount > 0
                                          ? qsTr("%Ln selected", "", backend.batchSelectedCount)
                                          : qsTr("Select games to edit")
                                }
                                AppButton {
                                    compact: true
                                    ghost: true
                                    text: qsTr("All")
                                    onClicked: backend.selectAllFiltered()
                                }
                                AppButton {
                                    compact: true
                                    ghost: true
                                    enabled: backend.batchSelectedCount > 0
                                    text: qsTr("Clear")
                                    onClicked: backend.clearBatchSelection()
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 4
                                AppButton {
                                    Layout.fillWidth: true
                                    primary: true
                                    compact: true
                                    enabled: backend.batchSelectedCount > 0
                                    text: qsTr("Apply…")
                                    onClicked: dialogs.openBatchEdit()
                                }
                                AppButton {
                                    compact: true
                                    text: qsTr("Cancel")
                                    onClicked: backend.setBatchMode(false)
                                }
                            }
                        }

                        Label {
                            Layout.fillWidth: true
                            visible: !backend.batchMode
                            text: (backend.activeFilterCount > 0 || backend.searchQuery.length > 0)
                                  ? qsTr("%1 / %2 games").arg(gameList.count).arg(backend.totalGameCount)
                                  : qsTr("%Ln game(s) · N Add · Space Play", "", backend.totalGameCount)
                            font.pixelSize: Math.max(10, theme.textSize - 3)
                            color: theme.muted
                            elide: Text.ElideRight
                        }
                    }
                }

                // Vertical divider
                Rectangle {
                    Layout.preferredWidth: 1
                    Layout.fillHeight: true
                    color: theme.border
                }

                // --- Right Column: Action Bar + Detail Workspace ---
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.minimumWidth: 0
                    spacing: 0

                    // Top Action Bar
                    Rectangle {
                        objectName: "topActionBar"
                        Layout.fillWidth: true
                        Layout.preferredHeight: 42
                        color: theme.sidebar
                        clip: true

                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: win.width < 840 ? 12 : 16
                            anchors.rightMargin: win.width < 840 ? 12 : 16
                            spacing: win.width < 840 ? 6 : 10

                            Item {
                                Layout.fillWidth: !backend.running
                                Layout.minimumWidth: 0
                                Layout.preferredWidth: 0
                            }

                            Label {
                                id: sessionLabel
                                objectName: "sessionIndicator"
                                visible: backend.running
                                Layout.fillWidth: backend.running
                                Layout.minimumWidth: 0
                                Layout.preferredWidth: 0
                                text: backend.running
                                      ? (backend.runningModeLabel
                                         ? qsTr("Running: %1 — %2").arg(backend.runningName || backend.runningGid).arg(backend.runningModeLabel)
                                         : qsTr("Running: %1").arg(backend.runningName || backend.runningGid))
                                      : ""
                                elide: Text.ElideRight
                                maximumLineCount: 1
                                font.pixelSize: theme.textSize - 2
                                font.weight: Font.DemiBold
                                color: theme.success
                                Accessible.role: Accessible.StaticText
                                Accessible.name: text
                                HoverHandler { id: sessionHover }
                                ToolTip.visible: sessionHover.hovered && sessionLabel.truncated
                                ToolTip.delay: 300
                                ToolTip.text: sessionLabel.text
                            }

                            AppButton {
                                objectName: "bgUpdateStatusPill"
                                visible: Boolean(backend.updateJobsState && Number(backend.updateJobsState.activeCount || 0) > 0)
                                compact: true
                                ghost: true
                                iconName: "download"
                                text: String((backend.updateJobsState && backend.updateJobsState.summaryText) || "")
                                onClicked: {
                                    const g = backend.firstBusyUpdateGid()
                                    if (g.length > 0) {
                                        backend.selectGame(g)
                                        dialogs.openUpdateGame()
                                    }
                                }
                            }

                            AppButton {
                                visible: Boolean(backend.rpgEditor && backend.rpgEditor.connected)
                                compact: win.width < 940
                                iconName: "sliders"
                                text: detailPane.width < 520 ? "" : qsTr("Live Editor")
                                tooltip: qsTr("Live Editor")
                                onClicked: dialogs.openLiveEditor()
                            }

                            AppButton {
                                objectName: "scanFolderButton"
                                ghost: true
                                compact: win.width < 940
                                iconName: "folder"
                                text: detailPane.width < 520 ? "" : qsTr("Scan Folder")
                                tooltip: qsTr("Scan a parent folder for games")
                                onClicked: dialogs.openFolderScan()
                            }

                            AppButton {
                                objectName: "addGameButton"
                                primary: true
                                compact: win.width < 940
                                iconName: "plus"
                                text: qsTr("Add Game")
                                onClicked: dialogs.openAdd()
                            }

                            AppButton {
                                ghost: true
                                compact: win.width < 940
                                iconName: "wrench"
                                text: detailPane.width < 520 ? "" : qsTr("Doctor")
                                tooltip: qsTr("Doctor")
                                onClicked: dialogs.openDoctor()
                            }

                            AppButton {
                                ghost: true
                                compact: win.width < 940
                                iconName: "settings"
                                text: detailPane.width < 520 ? "" : qsTr("Settings")
                                tooltip: qsTr("Settings")
                                onClicked: dialogs.openSettings()
                            }

                            AppButton {
                                ghost: true
                                compact: win.width < 940
                                iconName: "help"
                                accessibleName: qsTr("Keyboard Shortcuts")
                                tooltip: qsTr("Show or hide shortcuts")
                                onClicked: dialogs.toggleHelp()
                            }
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 1
                        color: theme.border
                    }

                    // Detail Workspace
                    Item {
                        id: detailPane
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    Layout.fillHeight: true

                    // Minimal empty state (no filler paragraphs)
                    ColumnLayout {
                        anchors.centerIn: parent
                        visible: !win.hasSelection
                        spacing: 12

                        Image {
                            Layout.alignment: Qt.AlignHCenter
                            source: "qrc:/migaki.svg"
                            readonly property int renderPx: Math.round(44 * Math.max(2, Screen.devicePixelRatio || 1))
                            sourceSize.width: renderPx
                            sourceSize.height: renderPx
                            smooth: true
                            mipmap: true
                            Layout.preferredWidth: 44
                            Layout.preferredHeight: 44
                        }
                        Label {
                            Layout.alignment: Qt.AlignHCenter
                            text: "Migaki"
                            font.pixelSize: theme.textSize + 5
                            font.weight: Font.DemiBold
                            color: theme.foreground
                        }
                        RowLayout {
                            Layout.alignment: Qt.AlignHCenter
                            spacing: 8
                            AppButton {
                                primary: true
                                iconName: "plus"
                                text: qsTr("Add Game")
                                onClicked: dialogs.openAdd()
                            }
                            AppButton {
                                iconName: "folder"
                                text: qsTr("Scan Folder")
                                onClicked: dialogs.openFolderScan()
                            }
                        }
                    }

                    // Active Game Workspace
                    ColumnLayout {
                        anchors.fill: parent
                        visible: win.hasSelection
                        spacing: 0

                        // --- Compact Responsive Game Hero Header & Underline Tabs ---
                        Rectangle {
                            Layout.fillWidth: true
                            implicitHeight: heroCol.implicitHeight
                            color: theme.background

                            ColumnLayout {
                                id: heroCol
                                anchors.fill: parent
                                spacing: 0

                                // Action buttons always have priority: keep inline when there is
                                // room for both buttons and a readable title, and dynamically stack
                                // onto a second row on narrow/tiled windows so no button ever clips.
                                readonly property bool stacked: detailPane.width < (heroActionsRow.implicitWidth + 290)
                                readonly property bool compactTabs: detailPane.width < 560

                                GridLayout {
                                    id: heroGrid
                                    Layout.fillWidth: true
                                    Layout.leftMargin: detailPane.width < 560 ? 14 : 20
                                    Layout.rightMargin: detailPane.width < 560 ? 14 : 20
                                    Layout.topMargin: 12
                                    Layout.bottomMargin: 10
                                    columns: heroCol.stacked ? 1 : 2
                                    columnSpacing: 12
                                    rowSpacing: 10

                                    // Game identity (shrinks/elides gracefully so buttons never disappear)
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 0
                                        spacing: 12

                                        Rectangle {
                                            Layout.preferredWidth: heroCol.stacked ? 38 : 44
                                            Layout.preferredHeight: heroCol.stacked ? 38 : 44
                                            radius: theme.controlRadius
                                            color: theme.surfaceElevated
                                            border.width: 1
                                            border.color: theme.borderStrong

                                            Image {
                                                anchors.fill: parent
                                                anchors.margins: 4
                                                source: win.curGame.icon || ""
                                                sourceSize.width: 80
                                                sourceSize.height: 80
                                                smooth: true
                                                mipmap: true
                                                asynchronous: true
                                                cache: true
                                                fillMode: Image.PreserveAspectFit
                                                visible: status === Image.Ready
                                            }
                                            Label {
                                                anchors.centerIn: parent
                                                visible: !win.curGame.icon
                                                text: (win.curGame.name || "M").substring(0, 1).toUpperCase()
                                                font.weight: Font.DemiBold
                                                font.pixelSize: theme.textSize + 5
                                                color: theme.accent
                                            }
                                        }

                                        ColumnLayout {
                                            id: heroInfoCol
                                            Layout.fillWidth: true
                                            Layout.minimumWidth: 0
                                            spacing: 3

                                            RowLayout {
                                                Layout.fillWidth: true
                                                Layout.minimumWidth: 0
                                                spacing: 8

                                                Label {
                                                    id: heroTitleLbl
                                                    Layout.fillWidth: true
                                                    Layout.minimumWidth: 40
                                                    Layout.maximumWidth: implicitWidth
                                                    text: win.curGame.name || ""
                                                    font.pixelSize: heroCol.stacked ? (theme.textSize + 3) : (theme.textSize + 5)
                                                    font.weight: Font.DemiBold
                                                    font.letterSpacing: -0.2
                                                    color: theme.foreground
                                                    elide: Text.ElideRight
                                                }

                                                Rectangle {
                                                    id: engineBadge
                                                    readonly property string detText: (backend.selectedTools && backend.selectedTools.detect)
                                                                                      ? (backend.selectedTools.detect.detail || "")
                                                                                      : ""
                                                    visible: detText.length > 0 && heroInfoCol.width >= 170
                                                    Layout.fillWidth: false
                                                    Layout.minimumWidth: 0
                                                    Layout.maximumWidth: Math.max(72, Math.min(200, heroInfoCol.width * 0.44))
                                                    implicitWidth: engLbl.implicitWidth + 14
                                                    implicitHeight: 20
                                                    radius: 10
                                                    color: Qt.rgba(theme.accentSecondary.r, theme.accentSecondary.g, theme.accentSecondary.b, 0.16)
                                                    border.width: 1
                                                    border.color: Qt.rgba(theme.accentSecondary.r, theme.accentSecondary.g, theme.accentSecondary.b, 0.35)

                                                    HoverHandler { id: badgeHover }
                                                    ToolTip.visible: badgeHover.hovered && engLbl.truncated
                                                    ToolTip.delay: 300
                                                    ToolTip.text: engineBadge.detText

                                                    Label {
                                                        id: engLbl
                                                        anchors.verticalCenter: parent.verticalCenter
                                                        anchors.left: parent.left
                                                        anchors.right: parent.right
                                                        anchors.leftMargin: 7
                                                        anchors.rightMargin: 7
                                                        horizontalAlignment: Text.AlignHCenter
                                                        text: engineBadge.detText
                                                        elide: Text.ElideRight
                                                        font.pixelSize: Math.max(9, theme.textSize - 3)
                                                        font.weight: Font.Medium
                                                        color: theme.accentSecondary
                                                    }
                                                }

                                                Item { Layout.fillWidth: true; Layout.minimumWidth: 0 }
                                            }

                                            Label {
                                                Layout.fillWidth: true
                                                Layout.minimumWidth: 0
                                                text: win.curGame.path || ""
                                                elide: Text.ElideMiddle
                                                font.family: theme.monoFont
                                                font.pixelSize: Math.max(10, theme.textSize - 3)
                                                color: theme.muted
                                            }
                                        }
                                    }

                                    // Priority Action Buttons (never clipped or hidden on narrow widths)
                                    Flow {
                                        id: heroActionsRow
                                        objectName: "heroActionsRow"
                                        Layout.fillWidth: heroCol.stacked
                                        Layout.minimumWidth: 0
                                        Layout.alignment: heroCol.stacked ? Qt.AlignLeft : Qt.AlignVCenter
                                        spacing: 6

                                        AppButton {
                                            objectName: "playButton"
                                            readonly property bool thisRunning: backend.running && backend.runningGid === win.curGame.gid
                                            primary: !thisRunning
                                            danger: thisRunning
                                            enabled: !win.curArchived && (!backend.running || thisRunning)
                                            iconName: thisRunning ? "square" : "play"
                                            text: thisRunning ? qsTr("Stop") : qsTr("Play")
                                            tooltip: win.curArchived
                                                     ? qsTr("Archived — link a local folder first.")
                                                     : (backend.running && !thisRunning
                                                        ? qsTr("Another game is running.")
                                                        : (thisRunning ? qsTr("Stop the running game") : ""))
                                            onClicked: thisRunning ? backend.stopGame() : backend.launchSelected("normal")
                                        }

                                        AppButton {
                                            objectName: "abButton"
                                            enabled: !win.curArchived && !backend.running
                                            iconName: "split"
                                            text: qsTr("A/B")
                                            tooltip: win.curArchived
                                                     ? qsTr("Archived — link a local folder first.")
                                                     : (backend.running
                                                        ? qsTr("Stop the running game first.")
                                                        : qsTr("Launch unfiltered baseline"))
                                            onClicked: backend.launchSelected("unfiltered")
                                        }

                                        AppButton {
                                            objectName: "folderButton"
                                            enabled: !win.curArchived
                                            iconName: "folder"
                                            text: qsTr("Folder")
                                            onClicked: backend.openGameFolder()
                                        }

                                        AppButton {
                                            objectName: "removeButton"
                                            iconName: "trash"
                                            text: qsTr("Remove")
                                            onClicked: dialogs.openDeleteConfirm()
                                        }
                                    }
                                }

                                // Archived info banner (neutral, not error)
                                Rectangle {
                                    visible: win.curArchived
                                    Layout.fillWidth: true
                                    Layout.leftMargin: detailPane.width < 560 ? 14 : 20
                                    Layout.rightMargin: detailPane.width < 560 ? 14 : 20
                                    Layout.bottomMargin: 8
                                    implicitHeight: archRow.implicitHeight + 16
                                    radius: theme.controlRadius
                                    color: theme.surfaceRaised
                                    border.width: 1
                                    border.color: theme.border

                                    RowLayout {
                                        id: archRow
                                        anchors.fill: parent
                                        anchors.margins: 8
                                        spacing: 8
                                        AppIcon { name: "archive"; size: 15; Layout.preferredWidth: 15; Layout.preferredHeight: 15; color: theme.muted }
                                        Label {
                                            Layout.fillWidth: true
                                            text: qsTr("Archived — no local folder.")
                                            wrapMode: Text.Wrap
                                            font.pixelSize: theme.textSize - 2
                                            font.weight: Font.Medium
                                            color: theme.textSecondary
                                        }
                                        AppButton { text: qsTr("Link Folder…"); onClicked: backend.linkFolderToSelected() }
                                    }
                                }

                                // Missing path warning with repair actions
                                Rectangle {
                                    visible: !win.curArchived && Boolean(win.curGame.pathMissing)
                                    Layout.fillWidth: true
                                    Layout.leftMargin: detailPane.width < 560 ? 14 : 20
                                    Layout.rightMargin: detailPane.width < 560 ? 14 : 20
                                    Layout.bottomMargin: 8
                                    implicitHeight: missRow.implicitHeight + 16
                                    radius: theme.controlRadius
                                    color: Qt.rgba(theme.danger.r, theme.danger.g, theme.danger.b, 0.12)
                                    border.width: 1
                                    border.color: Qt.rgba(theme.danger.r, theme.danger.g, theme.danger.b, 0.45)

                                    ColumnLayout {
                                        id: missRow
                                        anchors.fill: parent
                                        anchors.margins: 8
                                        spacing: 6
                                        Label {
                                            Layout.fillWidth: true
                                            Layout.minimumWidth: 0
                                            text: qsTr("Path not found.")
                                            wrapMode: Text.Wrap
                                            font.pixelSize: theme.textSize - 2
                                            font.weight: Font.DemiBold
                                            color: theme.foreground
                                        }
                                        Flow {
                                            Layout.fillWidth: true
                                            Layout.minimumWidth: 0
                                            spacing: 6
                                            AppButton { compact: true; text: qsTr("Relocate…"); onClicked: backend.relocateSelected() }
                                            AppButton { compact: true; text: qsTr("Archive"); onClicked: backend.archiveSelectedGame(true, false) }
                                            AppButton { compact: true; text: qsTr("Re-detect"); onClicked: backend.redetectSelected() }
                                            AppButton { compact: true; text: qsTr("Remove"); onClicked: dialogs.openDeleteConfirm() }
                                        }
                                    }
                                }

                                // --- Recessed Segmented Tab Strip (horizontally scrollable when narrow) ---
                                Item {
                                    id: tabStripWrap
                                    Layout.fillWidth: true
                                    Layout.leftMargin: detailPane.width < 560 ? 14 : 20
                                    Layout.rightMargin: detailPane.width < 560 ? 14 : 20
                                    Layout.bottomMargin: 10
                                    implicitHeight: 34
                                    height: 34

                                    Flickable {
                                        id: tabStripFlick
                                        anchors.fill: parent
                                        contentWidth: tabTrack.implicitWidth
                                        contentHeight: height
                                        clip: true
                                        interactive: contentWidth > width
                                        boundsBehavior: Flickable.StopAtBounds

                                        Rectangle {
                                            id: tabTrack
                                            implicitWidth: tabRow.implicitWidth + 6
                                            width: implicitWidth
                                            height: 34
                                            radius: theme.controlRadius
                                            color: theme.surfaceRecessed
                                            border.width: 1
                                            border.color: theme.borderSubtle

                                            Row {
                                                id: tabRow
                                                anchors.verticalCenter: parent.verticalCenter
                                                x: 3
                                                spacing: 2

                                                Repeater {
                                                    model: [
                                                        { idx: 0, title: qsTr("Shaders & Upscale") },
                                                        { idx: 1, title: qsTr("Runner Tools") },
                                                        { idx: 2, title: qsTr("System") },
                                                        { idx: 3, title: qsTr("Logs & Command") },
                                                        { idx: 4, title: qsTr("Memory") },
                                                        { idx: 5, title: qsTr("Catalog") }
                                                    ]
                                                    Item {
                                                        objectName: "detailTab_" + modelData.idx
                                                        required property var modelData
                                                        readonly property bool active: win.activeTab === modelData.idx
                                                        width: tabLbl.implicitWidth + (heroCol.compactTabs ? 16 : 22)
                                                        height: 28
                                                        activeFocusOnTab: true
                                                        Accessible.role: Accessible.PageTab
                                                        Accessible.name: modelData.title
                                                        Accessible.selected: active
                                                        Accessible.focusable: true
                                                        Keys.onReturnPressed: function(event) {
                                                            win.activeTab = modelData.idx
                                                            event.accepted = true
                                                        }
                                                        Keys.onEnterPressed: function(event) {
                                                            win.activeTab = modelData.idx
                                                            event.accepted = true
                                                        }
                                                        Keys.onSpacePressed: function(event) {
                                                            win.activeTab = modelData.idx
                                                            event.accepted = true
                                                        }

                                                        Rectangle {
                                                            anchors.fill: parent
                                                            radius: Math.max(4, theme.controlRadius - 2)
                                                            color: active
                                                                   ? theme.surfaceElevated
                                                                   : (tabHover.hovered ? theme.surfaceHover
                                                                                       : Qt.rgba(theme.foreground.r, theme.foreground.g, theme.foreground.b, 0))
                                                            border.width: activeFocus ? 2 : (active ? 1 : 0)
                                                            border.color: activeFocus ? theme.accent : theme.borderStrong

                                                            Rectangle {
                                                                visible: active
                                                                anchors.horizontalCenter: parent.horizontalCenter
                                                                anchors.bottom: parent.bottom
                                                                anchors.bottomMargin: 2
                                                                width: Math.max(14, parent.width - 20)
                                                                height: 2
                                                                radius: 1
                                                                color: theme.accent
                                                            }
                                                        }

                                                        Label {
                                                            id: tabLbl
                                                            anchors.centerIn: parent
                                                            anchors.verticalCenterOffset: active ? -1 : 0
                                                            text: modelData.title
                                                            font.pixelSize: heroCol.compactTabs ? (theme.textSize - 2) : (theme.textSize - 1)
                                                            font.weight: active ? Font.DemiBold : Font.Medium
                                                            color: active ? theme.foreground : (tabHover.hovered ? theme.foreground : theme.textSecondary)
                                                        }

                                                        HoverHandler {
                                                            id: tabHover
                                                            cursorShape: Qt.PointingHandCursor
                                                        }
                                                        TapHandler {
                                                            onTapped: {
                                                                win.activeTab = modelData.idx
                                                            }
                                                        }
                                                    }
                                                }
                                            }
                                        }
                                    }

                                    // Overflow fade + scroll buttons when tabs exceed narrow viewport width
                                    Rectangle {
                                        objectName: "tabOverflowLeft"
                                        anchors.left: parent.left
                                        anchors.top: parent.top
                                        anchors.bottom: parent.bottom
                                        width: 28
                                        visible: tabStripFlick.contentWidth > tabStripFlick.width && tabStripFlick.contentX > 1
                                        gradient: Gradient {
                                            orientation: Gradient.Horizontal
                                            GradientStop { position: 0.0; color: theme.background }
                                            GradientStop { position: 1.0; color: Qt.rgba(theme.background.r, theme.background.g, theme.background.b, 0) }
                                        }
                                        Label {
                                            anchors.left: parent.left
                                            anchors.leftMargin: 4
                                            anchors.verticalCenter: parent.verticalCenter
                                            text: "‹"
                                            font.pixelSize: theme.textSize + 4
                                            font.weight: Font.DemiBold
                                            color: theme.foreground
                                        }
                                        HoverHandler { cursorShape: Qt.PointingHandCursor }
                                        TapHandler {
                                            onTapped: tabStripFlick.contentX = Math.max(0, tabStripFlick.contentX - 120)
                                        }
                                    }
                                    Rectangle {
                                        objectName: "tabOverflowRight"
                                        anchors.right: parent.right
                                        anchors.top: parent.top
                                        anchors.bottom: parent.bottom
                                        width: 28
                                        visible: tabStripFlick.contentWidth > tabStripFlick.width
                                                 && tabStripFlick.contentX + tabStripFlick.width < tabStripFlick.contentWidth - 1
                                        gradient: Gradient {
                                            orientation: Gradient.Horizontal
                                            GradientStop { position: 0.0; color: Qt.rgba(theme.background.r, theme.background.g, theme.background.b, 0) }
                                            GradientStop { position: 1.0; color: theme.background }
                                        }
                                        Label {
                                            anchors.right: parent.right
                                            anchors.rightMargin: 4
                                            anchors.verticalCenter: parent.verticalCenter
                                            text: "›"
                                            font.pixelSize: theme.textSize + 4
                                            font.weight: Font.DemiBold
                                            color: theme.foreground
                                        }
                                        HoverHandler { cursorShape: Qt.PointingHandCursor }
                                        TapHandler {
                                            onTapped: tabStripFlick.contentX = Math.min(
                                                          tabStripFlick.contentWidth - tabStripFlick.width,
                                                          tabStripFlick.contentX + 120)
                                        }
                                    }
                                }
                            }
                        }

                        Rectangle {
                            Layout.fillWidth: true
                            Layout.preferredHeight: 1
                            color: theme.border
                        }

                        // --- Tab Pages ---
                        StackLayout {
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            currentIndex: win.activeTab

                            // =================================================
                            // TAB 0: Visuals & Upscaling (Split Shaders | Upscale)
                            // =================================================
                            Item {
                                id: visTab
                                readonly property bool shadersOn: win.curGame.shaders !== "0"
                                readonly property bool upscaleOn: win.curGame.upscale === "1"
                                readonly property var upProf: win.curGame.upscale_profile || ({})

                                function groupByFamily(list) {
                                    const order = []
                                    const byFam = {}
                                    const arr = list || []
                                    for (let i = 0; i < arr.length; ++i) {
                                        const item = arr[i]
                                        const fam = (item && item.family) ? String(item.family) : "other"
                                        if (!byFam[fam]) {
                                            byFam[fam] = []
                                            order.push(fam)
                                        }
                                        byFam[fam].push(item)
                                    }
                                    const out = []
                                    for (let j = 0; j < order.length; ++j) {
                                        out.push({ family: order[j], items: byFam[order[j]] })
                                    }
                                    return out
                                }

                                function prettyFamilyKey(fam) {
                                    const s = String(fam || "").replace(/[_-]+/g, " ").trim()
                                    return s ? (s.charAt(0).toUpperCase() + s.slice(1)) : qsTr("Other")
                                }

                                function shaderFamilyLabel(fam) {
                                    void translator.language
                                    switch (fam) {
                                    case "cnn": return qsTr("Anime4K Restore")
                                    case "soft": return qsTr("Anime4K Restore Soft")
                                    case "clear": return qsTr("3D")
                                    default: return prettyFamilyKey(fam)
                                    }
                                }

                                function upscaleFamilyLabel(fam) {
                                    void translator.language
                                    switch (fam) {
                                    case "cunny": return "CuNNy"
                                    case "fsrcnnx": return qsTr("FSRCNNX (3D / CGI)")
                                    case "anime4k_3d": return qsTr("Anime4K 3D")
                                    case "artcnn": return qsTr("ArtCNN (Stylized)")
                                    case "anime4k": return "Anime4K"
                                    case "spatial": return qsTr("Spatial")
                                    case "classic": return qsTr("Classic")
                                    default: return prettyFamilyKey(fam)
                                    }
                                }

                                function localizedUpscaleOption(val, fallback) {
                                    void translator.language
                                    switch (val) {
                                    case "cunny-4x12": return qsTr("4x12-NVL (Light)")
                                    case "cunny": return qsTr("4x16-NVL (Balanced)")
                                    case "cunny-4x24": return qsTr("4x24-NVL (Sharp)")
                                    case "cunny-8x32": return qsTr("8x32-NVL (Ultra)")
                                    case "fsrcnnx-8": return qsTr("8-0-4-1 (Balanced 3D)")
                                    case "fsrcnnx-16": return qsTr("16-0-4-1 (Sharp 3D)")
                                    case "anime4k-3d": return qsTr("3D US (Fast)")
                                    case "anime4k-3d-aa": return qsTr("3D AA US (Anti-Aliasing)")
                                    case "artcnn-c4f16": return qsTr("C4F16 (Balanced)")
                                    case "artcnn-c4f16-ds": return qsTr("C4F16 DS (Denoise + Sharp)")
                                    case "artcnn-c4f32-ds": return qsTr("C4F32 DS (Ultra)")
                                    case "anime4k": return "CNN UL"
                                    case "linear": return qsTr("Bilinear")
                                    case "nearest": return qsTr("Nearest Neighbor")
                                    case "pixel": return qsTr("Pixel (Integer)")
                                    default: return fallback || val
                                    }
                                }

                                function shortUpscaleBadge(val, fallback) {
                                    void translator.language
                                    switch (val) {
                                    case "cunny-4x12": return "4x12"
                                    case "cunny": return "4x16"
                                    case "cunny-4x24": return "4x24"
                                    case "cunny-8x32": return "8x32"
                                    case "fsrcnnx-8": return "FSRCNNX 8"
                                    case "fsrcnnx-16": return "FSRCNNX 16"
                                    case "anime4k-3d": return "3D US"
                                    case "anime4k-3d-aa": return "3D AA"
                                    case "artcnn-c4f16": return "C4F16"
                                    case "artcnn-c4f16-ds": return "C4F16 DS"
                                    case "artcnn-c4f32-ds": return "C4F32 DS"
                                    case "anime4k": return "CNN UL"
                                    case "fsr": return "FSR 1.0"
                                    case "nis": return "NIS"
                                    case "pixel": return qsTr("Pixel")
                                    case "linear": return qsTr("Bilinear")
                                    case "nearest": return qsTr("Nearest")
                                    default: return fallback || val
                                    }
                                }

                                readonly property var shaderGroups: groupByFamily(backend.variants)
                                readonly property var upscaleGroups: groupByFamily(backend.upscaleFilters)

                                ColumnLayout {
                                    anchors.fill: parent
                                    anchors.margins: 14
                                    spacing: 10

                                    // --- Split Grid: Shaders | Upscale (stacks vertically when narrow) ---
                                    GridLayout {
                                        id: visSplit
                                        readonly property bool verticalStack: detailPane.width < 720
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 0
                                        Layout.fillHeight: true
                                        columns: verticalStack ? 1 : 2
                                        columnSpacing: 12
                                        rowSpacing: 10

                                        // LEFT / TOP: Shaders
                                        Rectangle {
                                            Layout.fillWidth: true
                                            Layout.minimumWidth: 0
                                            Layout.fillHeight: true
                                            Layout.preferredWidth: visSplit.verticalStack
                                                                   ? -1
                                                                   : (visTab.shadersOn
                                                                      ? (visTab.upscaleOn ? 52 : 68)
                                                                      : (visTab.upscaleOn ? 32 : 50))
                                            Layout.preferredHeight: visSplit.verticalStack
                                                                    ? (visTab.shadersOn ? 56 : 22)
                                                                    : -1
                                            Layout.minimumHeight: visSplit.verticalStack
                                                                  ? (visTab.shadersOn ? 140 : 68)
                                                                  : 0
                                            radius: theme.panelRadius
                                            color: theme.surface
                                            border.width: 1
                                            border.color: visTab.shadersOn
                                                          ? Qt.tint(theme.surface, Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.38))
                                                          : Qt.tint(theme.surface, theme.borderSubtle)

                                            Behavior on border.color { ColorAnimation { duration: 95 } }

                                            ColumnLayout {
                                                anchors.fill: parent
                                                anchors.margins: 14
                                                spacing: 10

                                                RowLayout {
                                                    Layout.fillWidth: true
                                                    spacing: 8
                                                    Rectangle {
                                                        Layout.preferredWidth: 8
                                                        Layout.preferredHeight: 8
                                                        radius: 4
                                                        color: visTab.shadersOn ? theme.accent : theme.borderStrong
                                                        Behavior on color { ColorAnimation { duration: 85 } }
                                                    }
                                                    Label {
                                                        text: qsTr("Shaders")
                                                        font.pixelSize: theme.textSize + 1
                                                        font.weight: Font.DemiBold
                                                        color: theme.foreground
                                                        Layout.fillWidth: true
                                                    }
                                                    AppSwitch {
                                                        objectName: "shadersSwitch"
                                                        label: qsTr("Shaders")
                                                        checked: win.curGame.shaders !== "0"
                                                        onToggled: function(val) {
                                                            backend.updateField("shaders", val ? "1" : "0")
                                                        }
                                                    }
                                                }

                                                // Scrollable shader family dropdowns (when On)
                                                Flickable {
                                                    Layout.fillWidth: true
                                                    Layout.fillHeight: true
                                                    visible: win.curGame.shaders !== "0"
                                                    contentWidth: width
                                                    contentHeight: variantCol.implicitHeight + 4
                                                    clip: true
                                                    boundsBehavior: Flickable.StopAtBounds
                                                    ScrollBar.vertical: AppScrollBar { id: shaderSb }

                                                    ColumnLayout {
                                                        id: variantCol
                                                        width: Math.max(0, parent.width - shaderSb.gutter)
                                                        spacing: 8

                                                        Repeater {
                                                            model: visTab.shaderGroups

                                                            Rectangle {
                                                                id: shaderFamilyBox
                                                                required property var modelData
                                                                readonly property string famKey: modelData.family || ""
                                                                readonly property var famItems: modelData.items || []
                                                                property bool isOpen: false
                                                                property bool everOpened: false
                                                                readonly property string activeVariant: win.curGame.variant || "L"
                                                                readonly property bool containsActive: {
                                                                    for (let i = 0; i < famItems.length; ++i) {
                                                                        if (famItems[i].id === activeVariant)
                                                                            return true
                                                                    }
                                                                    return false
                                                                }
                                                                function toggleOpen() {
                                                                    isOpen = !isOpen
                                                                    if (isOpen)
                                                                        everOpened = true
                                                                }

                                                                Layout.fillWidth: true
                                                                implicitHeight: sfCol.implicitHeight
                                                                radius: theme.controlRadius
                                                                color: theme.background
                                                                border.width: sfHeader.activeFocus ? 2 : 1
                                                                border.color: sfHeader.activeFocus
                                                                              ? theme.accent
                                                                              : (containsActive
                                                                                 ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.5)
                                                                                 : theme.borderSubtle)

                                                                ColumnLayout {
                                                                    id: sfCol
                                                                    width: parent.width
                                                                    spacing: 0

                                                                    Rectangle {
                                                                        id: sfHeader
                                                                        objectName: "shaderFamilyHeader_" + (shaderFamilyBox.famKey || "")
                                                                        Layout.fillWidth: true
                                                                        Layout.leftMargin: 1
                                                                        Layout.rightMargin: 1
                                                                        Layout.topMargin: 1
                                                                        Layout.bottomMargin: shaderFamilyBox.isOpen ? 0 : 1
                                                                        implicitHeight: 38
                                                                        topLeftRadius: Math.max(0, theme.controlRadius - 1)
                                                                        topRightRadius: Math.max(0, theme.controlRadius - 1)
                                                                        bottomLeftRadius: shaderFamilyBox.isOpen ? 0 : Math.max(0, theme.controlRadius - 1)
                                                                        bottomRightRadius: shaderFamilyBox.isOpen ? 0 : Math.max(0, theme.controlRadius - 1)
                                                                        color: sfHeaderHover.hovered
                                                                               ? theme.surfaceHover
                                                                               : Qt.rgba(theme.foreground.r, theme.foreground.g, theme.foreground.b, 0)
                                                                        activeFocusOnTab: true
                                                                        Accessible.role: Accessible.Button
                                                                        Accessible.name: visTab.shaderFamilyLabel(shaderFamilyBox.famKey)
                                                                        Accessible.description: shaderFamilyBox.isOpen ? qsTr("Expanded") : qsTr("Collapsed")
                                                                        Accessible.focusable: true
                                                                        Keys.onReturnPressed: function(event) {
                                                                            shaderFamilyBox.toggleOpen()
                                                                            event.accepted = true
                                                                        }
                                                                        Keys.onEnterPressed: function(event) {
                                                                            shaderFamilyBox.toggleOpen()
                                                                            event.accepted = true
                                                                        }
                                                                        Keys.onSpacePressed: function(event) {
                                                                            shaderFamilyBox.toggleOpen()
                                                                            event.accepted = true
                                                                        }

                                                                        HoverHandler {
                                                                            id: sfHeaderHover
                                                                            cursorShape: Qt.PointingHandCursor
                                                                        }
                                                                        TapHandler {
                                                                            onTapped: {
                                                                                shaderFamilyBox.toggleOpen()
                                                                            }
                                                                        }

                                                                        RowLayout {
                                                                            anchors.fill: parent
                                                                            anchors.leftMargin: 11
                                                                            anchors.rightMargin: 11
                                                                            spacing: 9

                                                                            AppIcon {
                                                                                name: "chevron-right"
                                                                                size: 13
                                                                                Layout.preferredWidth: 13
                                                                                Layout.preferredHeight: 13
                                                                                rotation: shaderFamilyBox.isOpen ? 90 : 0
                                                                                Behavior on rotation { NumberAnimation { duration: 110; easing.type: Easing.OutCubic } }
                                                                                color: shaderFamilyBox.containsActive ? theme.accent : theme.textMuted
                                                                            }

                                                                            Label {
                                                                                text: visTab.shaderFamilyLabel(shaderFamilyBox.famKey)
                                                                                font.pixelSize: theme.textSize - 1
                                                                                font.weight: Font.DemiBold
                                                                                color: theme.foreground
                                                                            }

                                                                            Rectangle {
                                                                                visible: shaderFamilyBox.containsActive
                                                                                implicitWidth: sfActiveLbl.implicitWidth + 12
                                                                                implicitHeight: 20
                                                                                radius: 10
                                                                                color: Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.16)
                                                                                border.width: 1
                                                                                border.color: Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.35)
                                                                                Label {
                                                                                    id: sfActiveLbl
                                                                                    anchors.centerIn: parent
                                                                                    text: shaderFamilyBox.activeVariant.replace(/_/g, " ")
                                                                                    font.pixelSize: Math.max(9, theme.textSize - 3)
                                                                                    font.weight: Font.DemiBold
                                                                                    color: theme.accent
                                                                                }
                                                                            }

                                                                            Item { Layout.fillWidth: true }

                                                                            Rectangle {
                                                                                implicitWidth: sfCountLbl.implicitWidth + 10
                                                                                implicitHeight: 20
                                                                                radius: 10
                                                                                color: theme.surfaceRaised
                                                                                Label {
                                                                                    id: sfCountLbl
                                                                                    anchors.centerIn: parent
                                                                                    text: String(shaderFamilyBox.famItems.length)
                                                                                    font.pixelSize: Math.max(10, theme.textSize - 3)
                                                                                    font.weight: Font.Medium
                                                                                    color: theme.muted
                                                                                }
                                                                            }
                                                                        }
                                                                    }

                                                                    ColumnLayout {
                                                                        Layout.fillWidth: true
                                                                        Layout.leftMargin: 8
                                                                        Layout.rightMargin: 8
                                                                        Layout.topMargin: 2
                                                                        Layout.bottomMargin: 8
                                                                        visible: shaderFamilyBox.isOpen
                                                                        spacing: 6

                                                                        Repeater {
                                                                            model: shaderFamilyBox.everOpened ? shaderFamilyBox.famItems : []
                                                                            VariantCard {
                                                                                required property var modelData
                                                                                objectName: "variantCard_" + (modelData.id || "")
                                                                                Layout.fillWidth: true
                                                                                variantId: modelData.id || ""
                                                                                badge: modelData.badge || "CNN"
                                                                                tier: modelData.tier || ""
                                                                                resolution: modelData.res || ""
                                                                                cost: modelData.cost || 1
                                                                                note: modelData.note || ""
                                                                                selected: (win.curGame.variant || "L") === modelData.id
                                                                                onClicked: backend.updateField("variant", modelData.id)
                                                                            }
                                                                        }
                                                                    }
                                                                }
                                                            }
                                                        }
                                                    }
                                                }

                                                // Compact off placeholder
                                                Item {
                                                    Layout.fillWidth: true
                                                    Layout.fillHeight: true
                                                    visible: win.curGame.shaders === "0"
                                                    Rectangle {
                                                        anchors.centerIn: parent
                                                        implicitWidth: shOffLbl.implicitWidth + 24
                                                        implicitHeight: 30
                                                        radius: theme.controlRadius
                                                        color: theme.surfaceRecessed
                                                        border.width: 1
                                                        border.color: theme.borderSubtle
                                                        Label {
                                                            id: shOffLbl
                                                            anchors.centerIn: parent
                                                            text: qsTr("Disabled")
                                                            font.pixelSize: theme.textSize - 2
                                                            font.weight: Font.Medium
                                                            color: theme.muted
                                                        }
                                                    }
                                                }
                                            }
                                        }

                                        // RIGHT / BOTTOM: Upscale
                                        Rectangle {
                                            Layout.fillWidth: true
                                            Layout.minimumWidth: 0
                                            Layout.fillHeight: true
                                            Layout.preferredWidth: visSplit.verticalStack
                                                                   ? -1
                                                                   : (visTab.upscaleOn
                                                                      ? (visTab.shadersOn ? 48 : 68)
                                                                      : (visTab.shadersOn ? 32 : 50))
                                            Layout.preferredHeight: visSplit.verticalStack
                                                                    ? (visTab.upscaleOn ? 56 : 22)
                                                                    : -1
                                            Layout.minimumHeight: visSplit.verticalStack
                                                                  ? (visTab.upscaleOn ? 140 : 68)
                                                                  : 0
                                            radius: theme.panelRadius
                                            color: theme.surface
                                            border.width: 1
                                            border.color: visTab.upscaleOn
                                                          ? Qt.tint(theme.surface, Qt.rgba(theme.accentSecondary.r, theme.accentSecondary.g, theme.accentSecondary.b, 0.42))
                                                          : Qt.tint(theme.surface, theme.borderSubtle)

                                            Behavior on border.color { ColorAnimation { duration: 95 } }

                                            ColumnLayout {
                                                anchors.fill: parent
                                                anchors.margins: 14
                                                spacing: 10

                                                readonly property var prof: win.curGame.upscale_profile || ({})

                                                RowLayout {
                                                    Layout.fillWidth: true
                                                    spacing: 8
                                                    Rectangle {
                                                        Layout.preferredWidth: 8
                                                        Layout.preferredHeight: 8
                                                        radius: 4
                                                        color: visTab.upscaleOn ? theme.accentSecondary : theme.borderStrong
                                                        Behavior on color { ColorAnimation { duration: 85 } }
                                                    }
                                                    Label {
                                                        text: qsTr("Upscale")
                                                        font.pixelSize: theme.textSize + 1
                                                        font.weight: Font.DemiBold
                                                        color: theme.foreground
                                                        Layout.fillWidth: true
                                                    }
                                                    AppSwitch {
                                                        objectName: "upscaleSwitch"
                                                        label: qsTr("Upscale")
                                                        accentColor: theme.accentSecondary
                                                        checked: win.curGame.upscale === "1"
                                                        onToggled: function(val) {
                                                            backend.updateField("upscale", val ? "1" : "0")
                                                        }
                                                    }
                                                }

                                                Rectangle {
                                                    Layout.fillWidth: true
                                                    visible: !backend.gamescopeInstalled
                                                    implicitHeight: gsWarn.implicitHeight + 12
                                                    radius: theme.controlRadius
                                                    color: Qt.rgba(theme.warning.r, theme.warning.g, theme.warning.b, 0.14)
                                                    border.width: 1
                                                    border.color: Qt.rgba(theme.warning.r, theme.warning.g, theme.warning.b, 0.5)
                                                    Label {
                                                        id: gsWarn
                                                        anchors.fill: parent
                                                        anchors.margins: 6
                                                        wrapMode: Text.Wrap
                                                        color: theme.warning
                                                        font.pixelSize: theme.textSize - 2
                                                        text: qsTr("Upscaler runtime not installed. Run ./install.sh.")
                                                    }
                                                }

                                                // Upscale controls (revealed when Upscale is On)
                                                Flickable {
                                                    Layout.fillWidth: true
                                                    Layout.fillHeight: true
                                                    visible: win.curGame.upscale === "1"
                                                    contentWidth: width
                                                    contentHeight: upOptCol.implicitHeight + 4
                                                    clip: true
                                                    boundsBehavior: Flickable.StopAtBounds
                                                    ScrollBar.vertical: AppScrollBar { id: upSb }

                                                    ColumnLayout {
                                                        id: upOptCol
                                                        width: Math.max(0, parent.width - upSb.gutter)
                                                        spacing: 10

                                                        readonly property var prof: win.curGame.upscale_profile || ({})
                                                        readonly property string activeFilter: prof.filter || "cunny"

                                                        function localizedVerdict(v) {
                                                            void translator.language
                                                            switch (v) {
                                                            case "exact": return qsTr("EXACT")
                                                            case "downscale": return qsTr("DOWNSCALE")
                                                            case "upscale": return qsTr("UPSCALE")
                                                            case "supersample": return qsTr("SUPERSAMPLE")
                                                            default: return qsTr("DISABLED")
                                                            }
                                                        }

                                                        function localizedUpscaleNote(note, prof) {
                                                            void translator.language
                                                            const code = (prof && prof.reason_code) ? String(prof.reason_code) : ""
                                                            const args = (prof && prof.reason_args) ? prof.reason_args : ({})
                                                            if (code === "not_measured")
                                                                return qsTr("Launch once with upscale enabled to measure.")
                                                            if (code === "exact" && args.output)
                                                                return qsTr("Output matches %1").arg(args.output)
                                                            if (code === "supersampling" && args.render && args.output && args.scale)
                                                                return qsTr("Supersampling %1 -> %2 (%3x 3D downsampling)").arg(args.render).arg(args.output).arg(args.scale)
                                                            if (!note) return ""
                                                            if (note === "Launch once with upscale enabled to measure."
                                                                || note === "Launch once with 2x upscale enabled to measure."
                                                                || note === "not measured yet: launch once with 2x upscale enabled"
                                                                || note === "not measured yet: launch once with upscale enabled")
                                                                return qsTr("Launch once with upscale enabled to measure.")
                                                            const m = note.match(/^(?:2x lands exactly on|Output matches) (.+)$/)
                                                            if (m) return qsTr("Output matches %1").arg(m[1])
                                                            const ms = note.match(/^supersampling (.+) -> (.+) \(([0-9.]+)x 3D downsampling\)$/)
                                                            if (ms) return qsTr("Supersampling %1 -> %2 (%3x 3D downsampling)").arg(ms[1]).arg(ms[2]).arg(ms[3])
                                                            return note.replace(/\b2x\s+/gi, "")
                                                        }

                                                        // Upscaler family dropdowns
                                                        ColumnLayout {
                                                            Layout.fillWidth: true
                                                            spacing: 8

                                                            Repeater {
                                                                model: visTab.upscaleGroups

                                                                Rectangle {
                                                                    id: upFamilyBox
                                                                    required property var modelData
                                                                    readonly property string famKey: modelData.family || ""
                                                                    readonly property var famItems: modelData.items || []
                                                                    property bool isOpen: false
                                                                    property bool everOpened: false
                                                                    readonly property var activeItem: {
                                                                        for (let i = 0; i < famItems.length; ++i) {
                                                                            if (famItems[i].value === upOptCol.activeFilter)
                                                                                return famItems[i]
                                                                        }
                                                                        return null
                                                                    }
                                                                    readonly property bool containsActive: Boolean(activeItem)
                                                                    function toggleOpen() {
                                                                        isOpen = !isOpen
                                                                        if (isOpen)
                                                                            everOpened = true
                                                                    }

                                                                    Layout.fillWidth: true
                                                                    implicitHeight: ufCol.implicitHeight
                                                                    radius: theme.controlRadius
                                                                    color: theme.background
                                                                    border.width: ufHeader.activeFocus ? 2 : 1
                                                                    border.color: ufHeader.activeFocus
                                                                                  ? theme.accentSecondary
                                                                                  : (containsActive
                                                                                     ? Qt.rgba(theme.accentSecondary.r, theme.accentSecondary.g, theme.accentSecondary.b, 0.55)
                                                                                     : theme.borderSubtle)

                                                                    ColumnLayout {
                                                                        id: ufCol
                                                                        width: parent.width
                                                                        spacing: 0

                                                                        Rectangle {
                                                                            id: ufHeader
                                                                            Layout.fillWidth: true
                                                                            Layout.leftMargin: 1
                                                                            Layout.rightMargin: 1
                                                                            Layout.topMargin: 1
                                                                            Layout.bottomMargin: upFamilyBox.isOpen ? 0 : 1
                                                                            implicitHeight: 38
                                                                            topLeftRadius: Math.max(0, theme.controlRadius - 1)
                                                                            topRightRadius: Math.max(0, theme.controlRadius - 1)
                                                                            bottomLeftRadius: upFamilyBox.isOpen ? 0 : Math.max(0, theme.controlRadius - 1)
                                                                            bottomRightRadius: upFamilyBox.isOpen ? 0 : Math.max(0, theme.controlRadius - 1)
                                                                            color: ufHeaderHover.hovered
                                                                                   ? theme.surfaceHover
                                                                                   : Qt.rgba(theme.foreground.r, theme.foreground.g, theme.foreground.b, 0)
                                                                            activeFocusOnTab: true
                                                                            Accessible.role: Accessible.Button
                                                                            Accessible.name: visTab.upscaleFamilyLabel(upFamilyBox.famKey)
                                                                            Accessible.description: upFamilyBox.isOpen ? qsTr("Expanded") : qsTr("Collapsed")
                                                                            Accessible.focusable: true
                                                                            Keys.onReturnPressed: function(event) {
                                                                                upFamilyBox.toggleOpen()
                                                                                event.accepted = true
                                                                            }
                                                                            Keys.onEnterPressed: function(event) {
                                                                                upFamilyBox.toggleOpen()
                                                                                event.accepted = true
                                                                            }
                                                                            Keys.onSpacePressed: function(event) {
                                                                                upFamilyBox.toggleOpen()
                                                                                event.accepted = true
                                                                            }

                                                                            HoverHandler {
                                                                                id: ufHeaderHover
                                                                                cursorShape: Qt.PointingHandCursor
                                                                            }
                                                                            TapHandler {
                                                                                onTapped: {
                                                                                    upFamilyBox.toggleOpen()
                                                                                }
                                                                            }

                                                                            RowLayout {
                                                                                anchors.fill: parent
                                                                                anchors.leftMargin: 11
                                                                                anchors.rightMargin: 11
                                                                                spacing: 9

                                                                                AppIcon {
                                                                                    name: "chevron-right"
                                                                                    size: 13
                                                                                    Layout.preferredWidth: 13
                                                                                    Layout.preferredHeight: 13
                                                                                    rotation: upFamilyBox.isOpen ? 90 : 0
                                                                                    Behavior on rotation { NumberAnimation { duration: 110; easing.type: Easing.OutCubic } }
                                                                                    color: upFamilyBox.containsActive ? theme.accentSecondary : theme.textMuted
                                                                                }

                                                                                Label {
                                                                                    text: visTab.upscaleFamilyLabel(upFamilyBox.famKey)
                                                                                    font.pixelSize: theme.textSize - 1
                                                                                    font.weight: Font.DemiBold
                                                                                    color: theme.foreground
                                                                                }

                                                                                Rectangle {
                                                                                    visible: upFamilyBox.containsActive
                                                                                    implicitWidth: ufActiveLbl.implicitWidth + 12
                                                                                    implicitHeight: 20
                                                                                    radius: 10
                                                                                    color: Qt.rgba(theme.accentSecondary.r, theme.accentSecondary.g, theme.accentSecondary.b, 0.16)
                                                                                    border.width: 1
                                                                                    border.color: Qt.rgba(theme.accentSecondary.r, theme.accentSecondary.g, theme.accentSecondary.b, 0.35)
                                                                                    Label {
                                                                                        id: ufActiveLbl
                                                                                        anchors.centerIn: parent
                                                                                        text: upFamilyBox.activeItem
                                                                                              ? visTab.shortUpscaleBadge(upFamilyBox.activeItem.value, upFamilyBox.activeItem.label)
                                                                                              : ""
                                                                                        font.pixelSize: Math.max(9, theme.textSize - 3)
                                                                                        font.weight: Font.DemiBold
                                                                                        color: theme.accentSecondary
                                                                                    }
                                                                                }

                                                                                Item { Layout.fillWidth: true }

                                                                                Rectangle {
                                                                                    implicitWidth: ufCountLbl.implicitWidth + 10
                                                                                    implicitHeight: 20
                                                                                    radius: 10
                                                                                    color: theme.surfaceRaised
                                                                                    Label {
                                                                                        id: ufCountLbl
                                                                                        anchors.centerIn: parent
                                                                                        text: String(upFamilyBox.famItems.length)
                                                                                        font.pixelSize: Math.max(10, theme.textSize - 3)
                                                                                        font.weight: Font.Medium
                                                                                        color: theme.muted
                                                                                    }
                                                                                }
                                                                            }
                                                                        }

                                                                        ColumnLayout {
                                                                            Layout.fillWidth: true
                                                                            Layout.leftMargin: 8
                                                                            Layout.rightMargin: 8
                                                                            Layout.topMargin: 2
                                                                            Layout.bottomMargin: 8
                                                                            visible: upFamilyBox.isOpen
                                                                            spacing: 5

                                                                            Repeater {
                                                                                model: upFamilyBox.everOpened ? upFamilyBox.famItems : []

                                                                                Rectangle {
                                                                                    id: upOptRow
                                                                                    required property var modelData
                                                                                    readonly property bool sel: upOptCol.activeFilter === modelData.value

                                                                                    Layout.fillWidth: true
                                                                                    implicitHeight: 34
                                                                                    radius: theme.controlRadius
                                                                                    color: sel
                                                                                           ? Qt.rgba(theme.accentSecondary.r, theme.accentSecondary.g, theme.accentSecondary.b, theme.light ? 0.14 : 0.16)
                                                                                           : (upOptHover.hovered ? theme.surfaceElevatedHover : theme.surfaceElevated)
                                                                                    border.width: upOptRow.activeFocus ? 2 : 1
                                                                                    border.color: upOptRow.activeFocus
                                                                                                  ? theme.accentSecondary
                                                                                                  : (sel
                                                                                                     ? Qt.rgba(theme.accentSecondary.r, theme.accentSecondary.g, theme.accentSecondary.b, 0.65)
                                                                                                     : (upOptHover.hovered ? theme.borderStrong : theme.borderSubtle))
                                                                                    activeFocusOnTab: true
                                                                                    Accessible.role: Accessible.RadioButton
                                                                                    Accessible.name: visTab.localizedUpscaleOption(modelData.value, modelData.label)
                                                                                    Accessible.checked: sel
                                                                                    Accessible.focusable: true
                                                                                    Keys.onReturnPressed: function(event) {
                                                                                        backend.updateUpscaleFilter(modelData.value)
                                                                                        event.accepted = true
                                                                                    }
                                                                                    Keys.onEnterPressed: function(event) {
                                                                                        backend.updateUpscaleFilter(modelData.value)
                                                                                        event.accepted = true
                                                                                    }
                                                                                    Keys.onSpacePressed: function(event) {
                                                                                        backend.updateUpscaleFilter(modelData.value)
                                                                                        event.accepted = true
                                                                                    }

                                                                                    HoverHandler {
                                                                                        id: upOptHover
                                                                                        cursorShape: Qt.PointingHandCursor
                                                                                    }
                                                                                    TapHandler {
                                                                                        onTapped: {
                                                                                            backend.updateUpscaleFilter(modelData.value)
                                                                                        }
                                                                                    }

                                                                                    RowLayout {
                                                                                        anchors.fill: parent
                                                                                        anchors.leftMargin: 10
                                                                                        anchors.rightMargin: 10
                                                                                        spacing: 8

                                                                                        Rectangle {
                                                                                            Layout.preferredWidth: 7
                                                                                            Layout.preferredHeight: 7
                                                                                            radius: 4
                                                                                            color: sel ? theme.accentSecondary : "transparent"
                                                                                            border.width: 1.5
                                                                                            border.color: sel ? theme.accentSecondary : theme.muted
                                                                                        }

                                                                                        Label {
                                                                                            Layout.fillWidth: true
                                                                                            text: visTab.localizedUpscaleOption(modelData.value, modelData.label)
                                                                                            font.pixelSize: theme.textSize - 1
                                                                                            font.weight: sel ? Font.DemiBold : Font.Normal
                                                                                            color: theme.foreground
                                                                                            elide: Text.ElideRight
                                                                                        }
                                                                                    }
                                                                                }
                                                                            }
                                                                        }
                                                                    }
                                                                }
                                                            }
                                                        }

                                                        ColumnLayout {
                                                            Layout.fillWidth: true
                                                            spacing: 5
                                                            Label {
                                                                text: qsTr("Render Resolution")
                                                                font.weight: Font.DemiBold
                                                                font.pixelSize: theme.textSize - 1
                                                                color: theme.foreground
                                                            }
                                                            RowLayout {
                                                                Layout.fillWidth: true
                                                                spacing: 6
                                                                AppTextField {
                                                                    id: renderField
                                                                    Layout.fillWidth: true
                                                                    implicitHeight: 34
                                                                    placeholderText: upOptCol.prof.render || "1280x720"
                                                                    text: upOptCol.prof.render_set ? (upOptCol.prof.render || "") : ""
                                                                    onEditingFinished: {
                                                                        if (!backend.updateUpscaleRender(text))
                                                                            text = upOptCol.prof.render_set ? (upOptCol.prof.render || "") : ""
                                                                    }
                                                                }
                                                                AppButton {
                                                                    text: qsTr("Auto")
                                                                    enabled: Boolean(upOptCol.prof.render_set)
                                                                    tooltip: enabled ? "" : qsTr("Upscale render is already automatic.")
                                                                    onClicked: {
                                                                        renderField.text = ""
                                                                        backend.updateUpscaleRender("")
                                                                    }
                                                                }
                                                            }
                                                            Flow {
                                                                Layout.fillWidth: true
                                                                spacing: 6
                                                                readonly property var outParts: String(upOptCol.prof.output || "1920x1080").split("x")
                                                                readonly property int outW: Math.max(640, parseInt(outParts[0], 10) || 1920)
                                                                readonly property int outH: Math.max(360, parseInt(outParts[1], 10) || 1080)
                                                                function isNeural2xFilter(flt) {
                                                                    const arr = backend.upscaleFilters || []
                                                                    for (let i = 0; i < arr.length; ++i) {
                                                                        if (arr[i].value === flt)
                                                                            return Boolean(arr[i].neural2x)
                                                                    }
                                                                    return false
                                                                }
                                                                function applyScalePreset(mult, forceLinear) {
                                                                    const rw = Math.round(outW * mult / 2) * 2
                                                                    const rh = Math.round(outH * mult / 2) * 2
                                                                    const spec = rw + "x" + rh
                                                                    renderField.text = spec
                                                                    backend.updateUpscaleRender(spec)
                                                                    if (forceLinear && isNeural2xFilter(upOptCol.activeFilter))
                                                                        backend.updateUpscaleFilter("linear")
                                                                }
                                                                AppButton {
                                                                    compact: true
                                                                    text: qsTr("0.67x")
                                                                    tooltip: qsTr("High-quality 2x upscale base (e.g. 720p -> 1440p -> 1080p).")
                                                                    onClicked: parent.applyScalePreset(2.0 / 3.0, false)
                                                                }
                                                                AppButton {
                                                                    compact: true
                                                                    text: qsTr("0.83x")
                                                                    tooltip: qsTr("Near-native 2x upscale base (e.g. 900p -> 1800p -> 1080p).")
                                                                    onClicked: parent.applyScalePreset(5.0 / 6.0, false)
                                                                }
                                                                AppButton {
                                                                    compact: true
                                                                    text: qsTr("1.5x SS")
                                                                    tooltip: qsTr("3D supersampling (renders at 1.5x and downsamples).")
                                                                    onClicked: parent.applyScalePreset(1.5, true)
                                                                }
                                                                AppButton {
                                                                    compact: true
                                                                    text: qsTr("2x SS")
                                                                    tooltip: qsTr("3D supersampling (renders at 2x and downsamples).")
                                                                    onClicked: parent.applyScalePreset(2.0, true)
                                                                }
                                                            }
                                                            Label {
                                                                Layout.fillWidth: true
                                                                wrapMode: Text.Wrap
                                                                font.pixelSize: theme.textSize - 2
                                                                color: theme.muted
                                                                text: {
                                                                    const r = upOptCol.prof.render || "1280x720"
                                                                    const o = upOptCol.prof.output || "1920x1080"
                                                                    const src = upOptCol.prof.render_source || "auto"
                                                                    if (src === "manual")
                                                                        return qsTr("Manual: %1 -> Output %2").arg(r).arg(o)
                                                                    if (src === "engine")
                                                                        return qsTr("Auto (engine): %1 -> Output %2").arg(r).arg(o)
                                                                    return qsTr("Auto: %1 -> Output %2").arg(r).arg(o)
                                                                }
                                                            }
                                                        }

                                                        Rectangle {
                                                            Layout.fillWidth: true
                                                            implicitHeight: obsCol.implicitHeight + 16
                                                            radius: theme.controlRadius
                                                            color: theme.surfaceRecessed
                                                            border.width: 1
                                                            border.color: theme.borderSubtle

                                                            ColumnLayout {
                                                                id: obsCol
                                                                anchors.fill: parent
                                                                anchors.margins: 8
                                                                spacing: 4
                                                                RowLayout {
                                                                    Layout.fillWidth: true
                                                                    spacing: 6
                                                                    Label {
                                                                        text: qsTr("Verdict:")
                                                                        font.weight: Font.DemiBold
                                                                        font.pixelSize: theme.textSize - 2
                                                                        color: theme.muted
                                                                    }
                                                                    Label {
                                                                        text: upOptCol.localizedVerdict(upOptCol.prof.verdict || "disabled")
                                                                        font.weight: Font.DemiBold
                                                                        font.pixelSize: theme.textSize - 2
                                                                        color: (upOptCol.prof.verdict === "exact" || upOptCol.prof.verdict === "supersample" || upOptCol.prof.verdict === "downscale") ? theme.success
                                                                               : (upOptCol.prof.verdict === "disabled" ? theme.muted : theme.warning)
                                                                    }
                                                                    Item { Layout.fillWidth: true }
                                                                }
                                                                Label {
                                                                    Layout.fillWidth: true
                                                                    visible: Boolean(upOptCol.prof.observed_input)
                                                                    text: qsTr("Input %1 -> Scaled %2 -> Output %3")
                                                                              .arg(upOptCol.prof.observed_input || "-")
                                                                              .arg(upOptCol.prof.observed_cnn || "-")
                                                                              .arg(upOptCol.prof.output || "-")
                                                                    wrapMode: Text.Wrap
                                                                    font.pixelSize: theme.textSize - 2
                                                                    color: theme.foreground
                                                                }
                                                                Label {
                                                                    Layout.fillWidth: true
                                                                    text: upOptCol.localizedUpscaleNote(upOptCol.prof.note || "", upOptCol.prof)
                                                                    wrapMode: Text.Wrap
                                                                    font.pixelSize: theme.textSize - 2
                                                                    color: theme.muted
                                                                }
                                                            }
                                                        }
                                                    }
                                                }

                                                // Compact off placeholder
                                                Item {
                                                    Layout.fillWidth: true
                                                    Layout.fillHeight: true
                                                    visible: win.curGame.upscale !== "1"
                                                    Rectangle {
                                                        anchors.centerIn: parent
                                                        implicitWidth: upOffLbl.implicitWidth + 24
                                                        implicitHeight: 30
                                                        radius: theme.controlRadius
                                                        color: theme.surfaceRecessed
                                                        border.width: 1
                                                        border.color: theme.borderSubtle
                                                        Label {
                                                            id: upOffLbl
                                                            anchors.centerIn: parent
                                                            text: qsTr("Disabled")
                                                            font.pixelSize: theme.textSize - 2
                                                            font.weight: Font.Medium
                                                            color: theme.muted
                                                        }
                                                    }
                                                }
                                            }
                                        }
                                    }

                                    // --- Frame Cap (Off by default) ---
                                    // MangoHud moved to Runner Tools; the cap control is
                                    // centered here and wraps cleanly when narrow.
                                    Rectangle {
                                        id: perfCard
                                        Layout.fillWidth: true
                                        implicitHeight: perfCol.implicitHeight + 18
                                        radius: theme.panelRadius
                                        color: theme.surface
                                        border.width: 1
                                        border.color: theme.borderSubtle
                                        clip: true

                                        readonly property bool compactPills: detailPane.width < 660
                                        readonly property bool stacked: detailPane.width < (fpsTrack.implicitWidth + (customFpsBox.visible ? 66 : 0) + 170)

                                        ColumnLayout {
                                            id: perfCol
                                            anchors.fill: parent
                                            anchors.leftMargin: 14
                                            anchors.rightMargin: 14
                                            anchors.topMargin: 9
                                            anchors.bottomMargin: 9
                                            spacing: 8

                                        GridLayout {
                                            id: perfGrid
                                            objectName: "fpsRow"
                                            Layout.fillWidth: true
                                            columns: perfCard.stacked ? 1 : 3
                                            columnSpacing: 8
                                            rowSpacing: 6

                                            Item { Layout.fillWidth: true; Layout.minimumWidth: 0; visible: !perfCard.stacked }

                                            readonly property var fpsPresets: ["off", "vsync", "30", "60", "90", "120", "144"]
                                            readonly property string curFps: win.curGame.fps || "off"
                                            readonly property bool isCustomFps: fpsPresets.indexOf(curFps) === -1
                                            property bool customFpsEditing: false

                                            Connections {
                                                target: backend
                                                function onSelectionChanged() {
                                                    perfGrid.customFpsEditing = false
                                                }
                                            }

                                            function commitCustomFps() {
                                                const raw = customFpsField.text.trim()
                                                const n = parseInt(raw, 10)
                                                if (!isNaN(n) && n >= 1 && n <= 999 && String(n) === raw) {
                                                    perfGrid.customFpsEditing = false
                                                    if (perfGrid.curFps !== String(n))
                                                        backend.updateField("fps", String(n))
                                                } else if (perfGrid.isCustomFps) {
                                                    customFpsField.text = perfGrid.curFps
                                                    perfGrid.customFpsEditing = false
                                                } else {
                                                    customFpsField.text = ""
                                                    perfGrid.customFpsEditing = false
                                                }
                                            }

                                            // Keep the controls centered when wide and stacked vertically when narrow.
                                            GridLayout {
                                                Layout.fillWidth: perfCard.stacked
                                                Layout.alignment: Qt.AlignHCenter | Qt.AlignVCenter
                                                columns: perfCard.stacked ? 1 : 2
                                                columnSpacing: 8
                                                rowSpacing: 6

                                                Label {
                                                    Layout.alignment: perfCard.stacked ? Qt.AlignHCenter : Qt.AlignVCenter
                                                    text: qsTr("FPS Cap")
                                                    font.weight: Font.DemiBold
                                                    font.pixelSize: theme.textSize - 1
                                                    color: theme.foreground
                                                }

                                                RowLayout {
                                                    Layout.alignment: Qt.AlignHCenter | Qt.AlignVCenter
                                                    Layout.maximumWidth: Math.max(180, perfGrid.width)
                                                    spacing: 6

                                                // Segmented pill track for FPS options (horizontally scrollable when narrow)
                                                Flickable {
                                                    id: fpsFlick
                                                    Layout.fillWidth: fpsTrack.implicitWidth > Math.max(120, perfGrid.width - (customFpsBox.visible ? 68 : 0))
                                                    Layout.preferredWidth: fpsTrack.implicitWidth
                                                    Layout.maximumWidth: Math.max(120, perfGrid.width - (customFpsBox.visible ? 68 : 0))
                                                    implicitHeight: 30
                                                    height: 30
                                                    contentWidth: fpsTrack.implicitWidth
                                                    contentHeight: 30
                                                    clip: true
                                                    interactive: contentWidth > width
                                                    boundsBehavior: Flickable.StopAtBounds

                                                Rectangle {
                                                    id: fpsTrack
                                                    implicitWidth: fpsTrackRow.implicitWidth + 6
                                                    implicitHeight: 30
                                                    width: implicitWidth
                                                    height: 30
                                                    radius: theme.controlRadius
                                                    color: theme.surfaceRecessed
                                                    border.width: 1
                                                    border.color: theme.borderSubtle

                                                    RowLayout {
                                                        id: fpsTrackRow
                                                        anchors.centerIn: parent
                                                        spacing: 2

                                                        Repeater {
                                                            model: perfGrid.fpsPresets
                                                            Rectangle {
                                                                id: fpsPill
                                                                required property string modelData
                                                                readonly property bool sel: !perfGrid.customFpsEditing && perfGrid.curFps === modelData
                                                                implicitWidth: fpsLbl.implicitWidth + (perfCard.compactPills ? 8 : 14)
                                                                implicitHeight: 24
                                                                radius: Math.max(3, theme.controlRadius - 2)
                                                                color: sel
                                                                       ? theme.accent
                                                                       : (fpsHover.hovered ? theme.surfaceHover
                                                                                           : Qt.rgba(theme.foreground.r, theme.foreground.g, theme.foreground.b, 0))
                                                                border.width: fpsPill.activeFocus ? 1 : 0
                                                                border.color: theme.accent
                                                                activeFocusOnTab: true
                                                                Accessible.role: Accessible.RadioButton
                                                                Accessible.name: fpsLbl.text
                                                                Accessible.checked: sel
                                                                Accessible.focusable: true
                                                                Keys.onReturnPressed: function(event) {
                                                                    perfGrid.customFpsEditing = false
                                                                    backend.updateField("fps", modelData)
                                                                    event.accepted = true
                                                                }
                                                                Keys.onEnterPressed: function(event) {
                                                                    perfGrid.customFpsEditing = false
                                                                    backend.updateField("fps", modelData)
                                                                    event.accepted = true
                                                                }
                                                                Keys.onSpacePressed: function(event) {
                                                                    perfGrid.customFpsEditing = false
                                                                    backend.updateField("fps", modelData)
                                                                    event.accepted = true
                                                                }
                                                                HoverHandler { id: fpsHover; cursorShape: Qt.PointingHandCursor }
                                                                TapHandler {
                                                                    onTapped: {
                                                                        perfGrid.customFpsEditing = false
                                                                        backend.updateField("fps", modelData)
                                                                    }
                                                                }
                                                                Label {
                                                                    id: fpsLbl
                                                                    anchors.centerIn: parent
                                                                    text: modelData === "off"
                                                                          ? qsTr("Off")
                                                                          : (modelData === "vsync" ? qsTr("VSync") : modelData)
                                                                    font.pixelSize: theme.textSize - 2
                                                                    font.weight: sel ? Font.DemiBold : Font.Medium
                                                                    color: sel ? theme.accentForeground : (fpsHover.hovered ? theme.foreground : theme.textSecondary)
                                                                }
                                                            }
                                                        }

                                                        // Custom FPS pill inside track
                                                        Rectangle {
                                                            id: customFpsPill
                                                            readonly property bool sel: perfGrid.isCustomFps || perfGrid.customFpsEditing
                                                            function beginEdit() {
                                                                perfGrid.customFpsEditing = true
                                                                if (perfGrid.isCustomFps)
                                                                    customFpsField.text = perfGrid.curFps
                                                                Qt.callLater(function() {
                                                                    customFpsField.forceActiveFocus()
                                                                    customFpsField.selectAll()
                                                                })
                                                            }
                                                            implicitWidth: customFpsLbl.implicitWidth + (perfCard.compactPills ? 8 : 14)
                                                            implicitHeight: 24
                                                            radius: Math.max(3, theme.controlRadius - 2)
                                                            color: sel
                                                                   ? theme.accent
                                                                   : (customFpsHover.hovered ? theme.surfaceHover
                                                                                             : Qt.rgba(theme.foreground.r, theme.foreground.g, theme.foreground.b, 0))
                                                            border.width: customFpsPill.activeFocus ? 1 : 0
                                                            border.color: theme.accent
                                                            activeFocusOnTab: true
                                                            Accessible.role: Accessible.Button
                                                            Accessible.name: qsTr("Custom")
                                                            Accessible.focusable: true
                                                            Keys.onReturnPressed: function(event) {
                                                                customFpsPill.beginEdit()
                                                                event.accepted = true
                                                            }
                                                            Keys.onEnterPressed: function(event) {
                                                                customFpsPill.beginEdit()
                                                                event.accepted = true
                                                            }
                                                            Keys.onSpacePressed: function(event) {
                                                                customFpsPill.beginEdit()
                                                                event.accepted = true
                                                            }
                                                            HoverHandler { id: customFpsHover; cursorShape: Qt.PointingHandCursor }
                                                            TapHandler {
                                                                onTapped: customFpsPill.beginEdit()
                                                            }
                                                            Label {
                                                                id: customFpsLbl
                                                                anchors.centerIn: parent
                                                                text: qsTr("Custom")
                                                                font.pixelSize: theme.textSize - 2
                                                                font.weight: customFpsPill.sel ? Font.DemiBold : Font.Medium
                                                                color: customFpsPill.sel ? theme.accentForeground : (customFpsHover.hovered ? theme.foreground : theme.textSecondary)
                                                            }
                                                        }
                                                    }
                                                }
                                                }

                                                Rectangle {
                                                    id: customFpsBox
                                                    visible: perfGrid.isCustomFps || perfGrid.customFpsEditing
                                                    Layout.preferredWidth: 58
                                                    implicitHeight: 28
                                                    radius: theme.controlRadius
                                                    color: theme.surfaceRecessed
                                                    border.width: 1
                                                    border.color: customFpsField.activeFocus ? theme.accent : theme.borderStrong

                                                    Label {
                                                        anchors.centerIn: parent
                                                        visible: customFpsField.text.length === 0
                                                        text: "FPS"
                                                        font.pixelSize: theme.textSize - 2
                                                        color: theme.muted
                                                    }

                                                    TextInput {
                                                        id: customFpsField
                                                        objectName: "customFpsField"
                                                        anchors.fill: parent
                                                        anchors.leftMargin: 6
                                                        anchors.rightMargin: 6
                                                        verticalAlignment: TextInput.AlignVCenter
                                                        horizontalAlignment: TextInput.AlignHCenter
                                                        font.pixelSize: theme.textSize - 2
                                                        color: theme.foreground
                                                        selectionColor: theme.accent
                                                        selectedTextColor: theme.accentForeground
                                                        clip: true
                                                        text: perfGrid.isCustomFps ? perfGrid.curFps : ""
                                                        validator: IntValidator { bottom: 1; top: 999 }
                                                        onAccepted: {
                                                            perfGrid.commitCustomFps()
                                                            focus = false
                                                        }
                                                        onEditingFinished: perfGrid.commitCustomFps()
                                                        Keys.onEscapePressed: {
                                                            text = perfGrid.isCustomFps ? perfGrid.curFps : ""
                                                            perfGrid.customFpsEditing = false
                                                            focus = false
                                                        }
                                                    }
                                                }
                                                }
                                            }

                                            Item { Layout.fillWidth: true; Layout.minimumWidth: 0; visible: !perfCard.stacked }
                                        }

                                        Flow {
                                            id: perfExtrasFlow
                                            Layout.fillWidth: true
                                            spacing: 12
                                            readonly property bool isProton: (win.curGame.runner || "proton") === "proton"
                                            readonly property bool showLimiter: perfGrid.curFps !== "off" && perfGrid.curFps !== "vsync"

                                            RowLayout {
                                                visible: perfExtrasFlow.showLimiter
                                                spacing: 6
                                                Label {
                                                    id: fpsLimiterLabel
                                                    text: qsTr("Limiter")
                                                    font.weight: Font.DemiBold
                                                    font.pixelSize: theme.textSize - 2
                                                    color: theme.muted
                                                }
                                                AppComboBox {
                                                    objectName: "fpsMethodCombo"
                                                    implicitHeight: 28
                                                    implicitWidth: perfExtrasFlow.width > 0 ? Math.min(fitWidth, Math.max(140, Math.floor(perfExtrasFlow.width - fpsLimiterLabel.implicitWidth - 10))) : fitWidth
                                                    readonly property var items: {
                                                        void translator.language
                                                        if (perfExtrasFlow.isProton) {
                                                            return [
                                                                { value: "auto", label: qsTr("DXVK (Default)") },
                                                                { value: "late", label: qsTr("MangoHud · Late (Low Latency)") },
                                                                { value: "early", label: qsTr("MangoHud · Early (Smooth)") }
                                                            ]
                                                        }
                                                        return [
                                                            { value: "late", label: qsTr("Late (Low Latency)") },
                                                            { value: "early", label: qsTr("Early (Smooth)") }
                                                        ]
                                                    }
                                                    model: items
                                                    textRole: "label"
                                                    currentIndex: {
                                                        const cur = String(win.curGame.fps_method || "auto")
                                                        if (perfExtrasFlow.isProton) {
                                                            if (cur === "late") return 1
                                                            if (cur === "early") return 2
                                                            return 0
                                                        }
                                                        return cur === "early" ? 1 : 0
                                                    }
                                                    onActivated: function(idx) {
                                                        if (idx >= 0 && idx < items.length)
                                                            backend.updateField("fps_method", items[idx].value)
                                                    }
                                                }
                                            }

                                            RowLayout {
                                                spacing: 6
                                                Label {
                                                    id: presentModeLabel
                                                    text: qsTr("Present")
                                                    font.weight: Font.DemiBold
                                                    font.pixelSize: theme.textSize - 2
                                                    color: theme.muted
                                                }
                                                AppComboBox {
                                                    objectName: "presentModeCombo"
                                                    implicitHeight: 28
                                                    implicitWidth: perfExtrasFlow.width > 0 ? Math.min(fitWidth, Math.max(140, Math.floor(perfExtrasFlow.width - presentModeLabel.implicitWidth - 10))) : fitWidth
                                                    readonly property var items: {
                                                        void translator.language
                                                        return [
                                                            { value: "auto", label: qsTr("Auto") },
                                                            { value: "fifo", label: qsTr("FIFO (VSync)") },
                                                            { value: "mailbox", label: qsTr("Mailbox (Fast)") },
                                                            { value: "fifo_relaxed", label: qsTr("Adaptive") },
                                                            { value: "immediate", label: qsTr("Off (Immediate)") }
                                                        ]
                                                    }
                                                    model: items
                                                    textRole: "label"
                                                    currentIndex: {
                                                        const cur = String(win.curGame.present_mode || "auto")
                                                        for (let i = 0; i < items.length; ++i)
                                                            if (items[i].value === cur) return i
                                                        return 0
                                                    }
                                                    onActivated: function(idx) {
                                                        if (idx >= 0 && idx < items.length)
                                                            backend.updateField("present_mode", items[idx].value)
                                                    }
                                                }
                                            }
                                        }
                                        }
                                    }
                                }
                            }

                            // =================================================
                            // TAB 1: Runner Tools (lazy-loaded & gated when hidden)
                            // =================================================
                            Loader {
                                active: win.activeTab === 1 || win.preloadTabs
                                asynchronous: win.activeTab !== 1
                                sourceComponent: Component {
                                    Flickable {
                                        id: toolsFlick
                                        property var tabGame: ({})
                                        property var tabTools: ({})

                                        Binding {
                                            target: toolsFlick
                                            property: "tabGame"
                                            value: win.curGame
                                            when: win.activeTab === 1
                                            restoreMode: Binding.RestoreNone
                                        }
                                        Binding {
                                            target: toolsFlick
                                            property: "tabTools"
                                            value: backend.selectedTools
                                            when: win.activeTab === 1
                                            restoreMode: Binding.RestoreNone
                                        }

                                        contentWidth: width
                                        contentHeight: toolsPane.implicitHeight + 28
                                        clip: true
                                        boundsBehavior: Flickable.StopAtBounds
                                        ScrollBar.vertical: AppScrollBar { id: toolsSb }

                                        RunnerToolsPane {
                                            id: toolsPane
                                            anchors.left: parent.left
                                            anchors.right: parent.right
                                            anchors.top: parent.top
                                            anchors.margins: 14
                                            anchors.rightMargin: 14 + toolsSb.gutter
                                            game: toolsFlick.tabGame
                                            tools: toolsFlick.tabTools
                                            onOpenUnrenRequested: dialogs.openUnren()
                                            onOpenLiveEditorRequested: dialogs.openLiveEditor()
                                            onOpenDecrypterRequested: dialogs.openDecrypter()
                                            onOpenPrefixToolsRequested: dialogs.openPrefixTools()
                                            onResetPrefixRequested: {
                                                const gname = win.curGame.name || backend.selectedGid
                                                dialogs.openConfirmAction(
                                                    qsTr("Reset Prefix"),
                                                    qsTr("Move isolated prefix for '%1' to Trash? In-prefix saves will be removed.").arg(gname),
                                                    qsTr("Reset Prefix"),
                                                    true,
                                                    function() { backend.resetIsolatedPrefix() }
                                                )
                                            }
                                            onRestoreSnapshotRequested: function(snapId, snapLabel) {
                                                dialogs.openConfirmAction(
                                                    qsTr("Restore"),
                                                    qsTr("Restore snapshot '%1'? Current saves will be backed up first.").arg(snapLabel),
                                                    qsTr("Restore"),
                                                    false,
                                                    function() { backend.restoreSaveSnapshot(snapId) }
                                                )
                                            }
                                            onDeleteSnapshotRequested: function(snapId, snapLabel) {
                                                dialogs.openConfirmAction(
                                                    qsTr("Delete"),
                                                    qsTr("Delete snapshot '%1'?").arg(snapLabel),
                                                    qsTr("Delete"),
                                                    true,
                                                    function() { backend.deleteSaveSnapshot(snapId) }
                                                )
                                            }
                                        }
                                    }
                                }
                            }

                            // =================================================
                            // TAB 2: System (lazy-loaded & gated when hidden)
                            // =================================================
                            Loader {
                                active: win.activeTab === 2 || win.preloadTabs
                                asynchronous: win.activeTab !== 2
                                sourceComponent: Component {
                                    Flickable {
                                        id: sysFlick
                                        property var tabGame: ({})
                                        property var tabTools: ({})

                                        Binding {
                                            target: sysFlick
                                            property: "tabGame"
                                            value: win.curGame
                                            when: win.activeTab === 2
                                            restoreMode: Binding.RestoreNone
                                        }
                                        Binding {
                                            target: sysFlick
                                            property: "tabTools"
                                            value: backend.selectedTools
                                            when: win.activeTab === 2
                                            restoreMode: Binding.RestoreNone
                                        }

                                        contentWidth: width
                                        contentHeight: sysCol.implicitHeight + 28
                                        clip: true
                                        boundsBehavior: Flickable.StopAtBounds
                                        ScrollBar.vertical: AppScrollBar { id: sysSb }

                                        ColumnLayout {
                                            id: sysCol
                                            anchors.left: parent.left
                                            anchors.right: parent.right
                                            anchors.top: parent.top
                                            anchors.margins: 14
                                            anchors.rightMargin: 14 + sysSb.gutter
                                            spacing: 10

                                            // Game Target & GPU
                                            Rectangle {
                                                Layout.fillWidth: true
                                                implicitHeight: idCol.implicitHeight + 28
                                                radius: theme.panelRadius
                                                color: theme.surface
                                                border.width: 1
                                                border.color: theme.borderSubtle

                                                ColumnLayout {
                                                    id: idCol
                                                    anchors.left: parent.left
                                                    anchors.right: parent.right
                                                    anchors.top: parent.top
                                                    anchors.margins: 14
                                                    spacing: 12

                                                    Label {
                                                        text: qsTr("Game Target & Hardware")
                                                        font.pixelSize: theme.textSize + 1
                                                        font.weight: Font.DemiBold
                                                        color: theme.foreground
                                                    }

                                                    GridLayout {
                                                        Layout.fillWidth: true
                                                        Layout.minimumWidth: 0
                                                        columns: sysCol.width < 500 ? 1 : 2
                                                        columnSpacing: 14
                                                        rowSpacing: 8

                                                        Label { text: qsTr("Name"); font.pixelSize: theme.textSize - 1; color: theme.muted }
                                                        AppTextField {
                                                            Layout.fillWidth: true
                                                            Layout.minimumWidth: 0
                                                            implicitHeight: 34
                                                            text: sysFlick.tabGame.name || ""
                                                            onEditingFinished: {
                                                                if (text.trim() === "" || !backend.updateField("name", text.trim()))
                                                                    text = sysFlick.tabGame.name || ""
                                                            }
                                                        }

                                                        Label {
                                                            visible: Boolean(sysFlick.tabTools && sysFlick.tabTools.detect && sysFlick.tabTools.detect.candidates && sysFlick.tabTools.detect.candidates.length > 1)
                                                            text: qsTr("Launch Target")
                                                            font.pixelSize: theme.textSize - 1
                                                            color: theme.muted
                                                        }
                                                        AppComboBox {
                                                            objectName: "launchTargetCombo"
                                                            visible: Boolean(sysFlick.tabTools && sysFlick.tabTools.detect && sysFlick.tabTools.detect.candidates && sysFlick.tabTools.detect.candidates.length > 1)
                                                            Layout.fillWidth: true
                                                            Layout.minimumWidth: 0
                                                            implicitHeight: 34
                                                            model: (sysFlick.tabTools && sysFlick.tabTools.detect && sysFlick.tabTools.detect.candidates)
                                                                   ? sysFlick.tabTools.detect.candidates
                                                                   : []
                                                            textRole: "label"
                                                            currentIndex: {
                                                                const cands = model || []
                                                                const curPath = sysFlick.tabGame.path || ""
                                                                const curRunner = sysFlick.tabGame.runner || ""
                                                                for (let i = 0; i < cands.length; ++i) {
                                                                    if (cands[i].path === curPath && cands[i].runner === curRunner)
                                                                        return i
                                                                }
                                                                for (let i = 0; i < cands.length; ++i) {
                                                                    if (cands[i].path === curPath)
                                                                        return i
                                                                }
                                                                return 0
                                                            }
                                                            onActivated: function(idx) {
                                                                const cands = model || []
                                                                if (idx >= 0 && idx < cands.length)
                                                                    backend.selectLaunchTarget(cands[idx].path, cands[idx].runner)
                                                            }
                                                        }

                                                        Label { text: qsTr("Runner"); font.pixelSize: theme.textSize - 1; color: theme.muted }
                                                        AppComboBox {
                                                            objectName: "runnerCombo"
                                                            Layout.fillWidth: true
                                                            Layout.minimumWidth: 0
                                                            implicitHeight: 34
                                                            model: [
                                                                { value: "proton", label: qsTr("Proton (Windows)") },
                                                                { value: "rpgmaker", label: qsTr("RPG Maker (MV/MZ)") },
                                                                { value: "native", label: qsTr("Native (Linux)") }
                                                            ]
                                                            textRole: "label"
                                                            currentIndex: {
                                                                const r = sysFlick.tabGame.runner || "proton"
                                                                return r === "rpgmaker" ? 1 : (r === "native" ? 2 : 0)
                                                            }
                                                            onActivated: function(idx) {
                                                                const vals = ["proton", "rpgmaker", "native"]
                                                                backend.updateField("runner", vals[idx])
                                                            }
                                                        }

                                                        Label { text: qsTr("Location"); font.pixelSize: theme.textSize - 1; color: theme.muted }
                                                        RowLayout {
                                                            Layout.fillWidth: true
                                                            Layout.minimumWidth: 0
                                                            spacing: 6
                                                            AppTextField {
                                                                Layout.fillWidth: true
                                                                Layout.minimumWidth: 120
                                                                implicitHeight: 34
                                                                font.family: theme.monoFont
                                                                font.pixelSize: theme.textSize - 2
                                                                text: sysFlick.tabGame.path || ""
                                                                onEditingFinished: {
                                                                    if (!backend.updateField("path", text.trim()))
                                                                        text = sysFlick.tabGame.path || ""
                                                                }
                                                            }
                                                            AppButton {
                                                                text: qsTr("Browse…")
                                                                onClicked: backend.browseSelectedPath()
                                                            }
                                                            AppButton {
                                                                text: qsTr("Re-detect")
                                                                onClicked: backend.redetectSelected()
                                                            }
                                                        }

                                                        Label { text: qsTr("GPU"); font.pixelSize: theme.textSize - 1; color: theme.muted }
                                                        RowLayout {
                                                            Layout.fillWidth: true
                                                            Layout.minimumWidth: 0
                                                            spacing: 6
                                                            AppComboBox {
                                                                objectName: "gpuCombo"
                                                                Layout.fillWidth: true
                                                                Layout.minimumWidth: 0
                                                                implicitHeight: 34
                                                                model: backend.gpus
                                                                labelForItem: function(item) {
                                                                    void translator.language
                                                                    return item === "auto (discrete GPU preferred)"
                                                                           ? qsTr("Auto (discrete GPU preferred)")
                                                                           : String(item)
                                                                }
                                                                currentIndex: {
                                                                    const idx = backend.gpus.indexOf(sysFlick.tabGame.gpu || "auto (discrete GPU preferred)")
                                                                    return idx >= 0 ? idx : 0
                                                                }
                                                                onActivated: function(idx) {
                                                                    backend.updateField("gpu", backend.gpus[idx])
                                                                }
                                                            }
                                                            AppButton {
                                                                text: qsTr("Refresh")
                                                                onClicked: backend.refreshGpus()
                                                            }
                                                        }

                                                        Label { text: qsTr("Desktop Shortcut"); font.pixelSize: theme.textSize - 1; color: theme.muted }
                                                        AppButton {
                                                            objectName: "desktopShortcutBtn"
                                                            Layout.alignment: Qt.AlignLeft
                                                            enabled: !win.curArchived && win.hasSelection
                                                            text: backend.desktopShortcutExists
                                                                  ? qsTr("Remove Shortcut")
                                                                  : qsTr("Create Shortcut")
                                                            onClicked: backend.toggleDesktopShortcut()
                                                        }
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                            }

                            // =================================================
                            // TAB 3: Logs & Command Preview (lazy-loaded)
                            // =================================================
                            Loader {
                                active: win.activeTab === 3 || win.preloadTabs
                                asynchronous: win.activeTab !== 3
                                sourceComponent: Component {
                                    Item {
                                        ColumnLayout {
                                            anchors.fill: parent
                                            anchors.margins: 14
                                            spacing: 8

                                            Rectangle {
                                                Layout.fillWidth: true
                                                implicitHeight: cmdRow.implicitHeight + 12
                                                radius: theme.controlRadius
                                                color: theme.surface
                                                border.width: 1
                                                border.color: theme.borderSubtle

                                                RowLayout {
                                                    id: cmdRow
                                                    anchors.fill: parent
                                                    anchors.margins: 6
                                                    spacing: 8
                                                    Label {
                                                        Layout.fillWidth: true
                                                        text: win.activeTab === 3
                                                              ? (backend.commandPreview || qsTr("No command preview available."))
                                                              : ""
                                                        font.family: theme.monoFont
                                                        font.pixelSize: theme.textSize - 2
                                                        wrapMode: Text.WrapAnywhere
                                                        color: theme.foreground
                                                    }
                                                    AppButton {
                                                        text: qsTr("Copy")
                                                        onClicked: backend.copyCommand()
                                                    }
                                                }
                                            }

                                            ColumnLayout {
                                                objectName: "logToolbar"
                                                Layout.fillWidth: true
                                                spacing: 6
                                                RowLayout {
                                                    Layout.fillWidth: true
                                                    spacing: 8
                                                    Label {
                                                        text: qsTr("Run Output")
                                                        font.weight: Font.DemiBold
                                                        font.pixelSize: theme.textSize - 1
                                                        color: theme.foreground
                                                    }
                                                    Timer {
                                                        id: logSearchDebounce
                                                        interval: 80
                                                        repeat: false
                                                        onTriggered: win.logSearch = logSearchField.text
                                                    }
                                                    AppTextField {
                                                        id: logSearchField
                                                        objectName: "logSearchField"
                                                        Layout.fillWidth: true
                                                        Layout.minimumWidth: 80
                                                        Layout.maximumWidth: 240
                                                        implicitHeight: 30
                                                        placeholderText: qsTr("Search log…")
                                                        text: win.logSearch
                                                        onTextEdited: logSearchDebounce.restart()
                                                    }
                                                    Item { Layout.fillWidth: true; Layout.minimumWidth: 0 }
                                                }
                                                Flow {
                                                    objectName: "logToolbarActions"
                                                    Layout.fillWidth: true
                                                    spacing: 6
                                                    AppButton { text: qsTr("Copy log"); onClicked: backend.copyLog() }
                                                    AppButton { text: qsTr("Open log folder"); onClicked: backend.openLogFolder() }
                                                    AppButton {
                                                        text: qsTr("Clear")
                                                        onClicked: backend.clearLog()
                                                    }
                                                }
                                            }

                                            Rectangle {
                                                Layout.fillWidth: true
                                                Layout.fillHeight: true
                                                radius: theme.panelRadius
                                                color: theme.surface
                                                border.width: 1
                                                border.color: theme.borderSubtle

                                                Flickable {
                                                    id: logFlick
                                                    objectName: "logFlick"
                                                    anchors.fill: parent
                                                    anchors.margins: 8
                                                    clip: true
                                                    contentWidth: width
                                                    contentHeight: Math.max(height, logArea.implicitHeight)
                                                    boundsBehavior: Flickable.StopAtBounds
                                                    ScrollBar.vertical: AppScrollBar { id: logSb }
                                                    readonly property real maxY: Math.max(0, contentHeight - height)
                                                    property bool autoScrolling: false
                                                    property bool followLogs: true
                                                    readonly property bool followPaused: !followLogs

                                                    function atBottom() {
                                                        return contentY + height >= Math.max(0, contentHeight - 2)
                                                    }
                                                    function ensureFollow() {
                                                        if (!followLogs)
                                                            return
                                                        const target = maxY
                                                        if (Math.abs(contentY - target) > 0.5) {
                                                            autoScrolling = true
                                                            contentY = target
                                                            autoScrolling = false
                                                        }
                                                    }
                                                    onContentHeightChanged: Qt.callLater(ensureFollow)
                                                    onContentYChanged: {
                                                        if (autoScrolling)
                                                            return
                                                        if (contentHeight <= height) {
                                                            followLogs = true
                                                            return
                                                        }
                                                        followLogs = atBottom()
                                                    }
                                                    Connections {
                                                        target: backend
                                                        function onLogChanged() {
                                                            Qt.callLater(logFlick.ensureFollow)
                                                        }
                                                    }

                                                    TextArea {
                                                        id: logArea
                                                        objectName: "logArea"
                                                        width: Math.max(0, logFlick.width - logSb.gutter)
                                                        height: implicitHeight
                                                        readOnly: true
                                                        wrapMode: TextEdit.Wrap
                                                        padding: 0
                                                        font.family: theme.monoFont
                                                        font.pixelSize: theme.textSize - 2
                                                        color: theme.foreground
                                                        background: null
                                                        text: win.activeTab === 3
                                                              ? win.filteredLogText()
                                                              : ""
                                                        onTextChanged: Qt.callLater(logFlick.ensureFollow)
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                            }

                            // =================================================
                            // TAB 4: Memory Scanner & Cheat Table (lazy-loaded)
                            // =================================================
                            Item {
                                Loader {
                                    anchors.fill: parent
                                    active: (win.activeTab === 4 || win.memoryTabVisited) && !win.memoryPopoutOpen
                                    visible: win.activeTab === 4 && !win.memoryPopoutOpen
                                    sourceComponent: Component {
                                        MemoryScannerPane {
                                            onPopOutRequested: win.openMemoryPopout()
                                        }
                                    }
                                }
                                ColumnLayout {
                                    anchors.centerIn: parent
                                    visible: win.memoryPopoutOpen
                                    spacing: 10
                                    Label {
                                        Layout.alignment: Qt.AlignHCenter
                                        text: qsTr("Memory Scanner is open in a separate window.")
                                        color: theme.muted
                                    }
                                    AppButton {
                                        Layout.alignment: Qt.AlignHCenter
                                        primary: true
                                        text: qsTr("Dock Back Here")
                                        onClicked: win.closeMemoryPopout()
                                    }
                                }
                            }

                            // =================================================
                            // TAB 5: Catalog (lazy-loaded)
                            // =================================================
                            Loader {
                                active: win.activeTab === 5 || win.preloadTabs
                                asynchronous: win.activeTab !== 5
                                sourceComponent: Component {
                                    CatalogPane {
                                        id: catPane
                                        Binding {
                                            target: catPane
                                            property: "curGame"
                                            value: backend.selectedGame || ({})
                                            when: win.activeTab === 5
                                            restoreMode: Binding.RestoreNone
                                        }
                                        onOpenSearchRequested: function(initialQuery) {
                                            dialogs.openCatalogSearch(initialQuery)
                                        }
                                        onArchiveRequested: dialogs.openArchiveConfirm()
                                        onOpenUpdateRequested: dialogs.openUpdateGame()
                                        onTagFilterRequested: function(tag) {
                                            backend.tagFilter = tag
                                            win.filtersExpanded = true
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        // --- Compact Floating Toast ---
        Rectangle {
            visible: backend.toastMessage.length > 0
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottom: parent.bottom
            anchors.bottomMargin: 16
            implicitWidth: Math.min(parent.width - 40, toastLbl.implicitWidth + 28)
            implicitHeight: toastLbl.implicitHeight + 14
            radius: theme.controlRadius
            color: backend.toastIsError ? theme.danger : theme.accent
            z: 50

            TapHandler { onTapped: backend.dismissToast() }

            Label {
                id: toastLbl
                anchors.centerIn: parent
                width: Math.min(implicitWidth, win.width - 64)
                wrapMode: Text.Wrap
                text: backend.toastMessage
                font.pixelSize: theme.textSize - 2
                font.weight: Font.DemiBold
                color: backend.toastIsError ? theme.dangerForeground : theme.accentForeground
            }
        }
    }

    Dialogs {
        id: dialogs
        objectName: "dialogs"
        anchors.fill: parent
        rightToLeft: win.rightToLeft
    }

    Component {
        id: memoryPopoutComp
        MemoryPopoutWindow {
            onDockRequested: win.closeMemoryPopout()
        }
    }
}

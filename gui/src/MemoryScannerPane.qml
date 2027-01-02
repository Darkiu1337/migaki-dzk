import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts

// Cross-runner Cheat Engine–style Memory Scanner & Cheat Table (Tier 1 + Tier 2).
// Embeds inside Tab 4 of Main.qml or inside MemoryPopoutWindow.qml.
Item {
    id: root
    objectName: "memoryScannerPane"

    property bool poppedOut: false
    // 0: Scanner & Table, 1: Pointer Scanner, 2: Hex Viewer, 3: Struct Dissector
    property int subTab: 0
    signal popOutRequested()
    signal popInRequested()

    readonly property var mem: backend.memoryScanner

    Binding {
        target: root.mem
        property: "hexViewVisible"
        value: root.visible && root.subTab === 2
        when: root.mem !== null
        restoreMode: Binding.RestoreNone
    }

    // Scanner options state
    property string scanTypeKey: "int32"
    property string scanModeKey: "exact"
    property bool scanHex: false
    property bool scanSigned: true
    property bool scanCaseSensitive: false
    property bool scanFast: true
    property bool scanWritableOnly: true
    property bool scanIncludeExec: false
    property bool scanFloatRounded: true
    property bool showAdvancedRange: false

    // Cross-tool inputs
    property string ptrTargetAddr: ""
    property string ptrTypeKey: "int32"
    property string hexAddrInput: ""
    property int hexEditIdx: -1
    property string hexEditAddr: ""
    property string hexEditVal: ""
    property string structAddrInput: ""
    property int structSizeBytes: 256
    property string structAddTypeKey: "int32"

    // Searchable process picker state
    property string procSearchText: ""
    property bool procGamesOnly: true

    function filteredProcesses() {
        const src = (mem && mem.processes) ? mem.processes : []
        const q = procSearchText.trim().toLowerCase()
        const out = []
        for (let i = 0; i < src.length; ++i) {
            const p = src[i]
            if (procGamesOnly && !p.isGameCandidate)
                continue
            if (q.length > 0) {
                const hay = (String(p.name || "") + " " + String(p.pid || "") + " " + String(p.cmdline || "")).toLowerCase()
                if (hay.indexOf(q) === -1)
                    continue
            }
            out.push(p)
        }
        return out
    }

    function openProcessPicker() {
        if (mem)
            mem.refreshProcessesAsync()
        const src = (mem && mem.processes) ? mem.processes : []
        let hasGame = false
        for (let i = 0; i < src.length; ++i) {
            if (src[i].isGameCandidate) {
                hasGame = true
                break
            }
        }
        procGamesOnly = hasGame
        procSearchText = ""
        processPickerDialog.open()
    }

    // Entry dialog state
    property int editingRow: -1
    property string entryDesc: ""
    property string entryAddr: ""
    property string entryOffsets: ""
    property int entryPtrSize: 8
    property string entryTypeKey: "int32"
    property bool entryHex: false
    property bool entrySigned: true
    property int entryStrLen: 32
    property string entryFreezeMode: "exact"
    property string entryFreezeValue: ""

    readonly property var valueTypeItems: {
        void translator.language
        return [
            { key: "int8", label: qsTr("1 Byte (Int8)") },
            { key: "int16", label: qsTr("2 Bytes (Int16)") },
            { key: "int32", label: qsTr("4 Bytes (Int32)") },
            { key: "int64", label: qsTr("8 Bytes (Int64)") },
            { key: "float", label: qsTr("Float") },
            { key: "double", label: qsTr("Double") },
            { key: "utf8", label: qsTr("String (UTF-8)") },
            { key: "utf16", label: qsTr("String (UTF-16LE)") },
            { key: "sjis", label: qsTr("String (Shift-JIS)") },
            { key: "aob", label: qsTr("Array of Bytes") }
        ]
    }

    readonly property var scanModeItemsFirst: {
        void translator.language
        return [
            { key: "exact", label: qsTr("Exact Value") },
            { key: "unknown", label: qsTr("Unknown Initial Value") },
            { key: "greater", label: qsTr("Greater Than") },
            { key: "less", label: qsTr("Less Than") },
            { key: "between", label: qsTr("Value Between") }
        ]
    }

    readonly property var scanModeItemsNext: {
        void translator.language
        return [
            { key: "exact", label: qsTr("Exact Value") },
            { key: "increased", label: qsTr("Increased Value") },
            { key: "decreased", label: qsTr("Decreased Value") },
            { key: "increased_by", label: qsTr("Increased By") },
            { key: "decreased_by", label: qsTr("Decreased By") },
            { key: "changed", label: qsTr("Changed Value") },
            { key: "unchanged", label: qsTr("Unchanged Value") },
            { key: "greater", label: qsTr("Greater Than") },
            { key: "less", label: qsTr("Less Than") },
            { key: "between", label: qsTr("Value Between") }
        ]
    }

    readonly property var activeScanModes: (mem && mem.hasScan) ? scanModeItemsNext : scanModeItemsFirst
    readonly property bool isStringType: scanTypeKey === "utf8" || scanTypeKey === "utf16" || scanTypeKey === "sjis" || scanTypeKey === "aob"
    readonly property bool modeNeedsValue1: isStringType || (scanModeKey !== "unknown" && scanModeKey !== "increased" && scanModeKey !== "decreased" && scanModeKey !== "changed" && scanModeKey !== "unchanged")
    readonly property bool modeNeedsValue2: !isStringType && scanModeKey === "between"

    function indexOfKey(items, key) {
        for (let i = 0; i < items.length; ++i) {
            if (items[i].key === key)
                return i
        }
        return 0
    }

    function shortTypeLabel(key) {
        switch (key) {
        case "int8": return "i8"
        case "int16": return "i16"
        case "int32": return "i32"
        case "int64": return "i64"
        case "float": return "f32"
        case "double": return "f64"
        case "utf8": return "UTF8"
        case "utf16": return "UTF16"
        case "sjis": return "SJIS"
        case "aob": return "AoB"
        default: return key
        }
    }

    function freezeBadgeText(mode) {
        switch (mode) {
        case "allow_increase": return "≥"
        case "allow_decrease": return "≤"
        default: return "="
        }
    }

    function freezeModeTooltip(mode) {
        switch (mode) {
        case "allow_increase": return qsTr("Allow increase (click to cycle)")
        case "allow_decrease": return qsTr("Allow decrease (click to cycle)")
        default: return qsTr("Exact lock (click to cycle)")
        }
    }

    function buildScanOptions() {
        return {
            type: scanTypeKey,
            mode: scanModeKey,
            value1: valInput1.text,
            value2: valInput2.text,
            hexInput: scanHex,
            signedValues: scanSigned,
            caseSensitive: scanCaseSensitive,
            fastScan: scanFast,
            writableOnly: scanWritableOnly,
            includeExecutable: scanIncludeExec,
            floatRounded: scanFloatRounded,
            startAddr: startRangeInput.text,
            endAddr: endRangeInput.text
        }
    }

    function currentProcessIndex() {
        if (!mem || !mem.attached)
            return -1
        const procs = mem.processes || []
        for (let i = 0; i < procs.length; ++i) {
            if (procs[i].pid === mem.attachedPid)
                return i
        }
        return -1
    }

    function jumpToHex(addr) {
        hexAddrInput = addr
        subTab = 2
        if (mem)
            mem.loadHexView(addr, 256)
    }

    function jumpToPtr(addr) {
        ptrTargetAddr = addr
        subTab = 1
    }

    function jumpToStruct(addr) {
        structAddrInput = addr
        subTab = 3
        if (mem)
            mem.dissectAddress(addr, structSizeBytes, false)
    }

    function openAddEntry() {
        editingRow = -1
        entryDesc = ""
        entryAddr = ""
        entryOffsets = ""
        entryPtrSize = mem ? mem.pointerSize : 8
        entryTypeKey = scanTypeKey
        entryHex = false
        entrySigned = true
        entryStrLen = 32
        entryFreezeMode = "exact"
        entryFreezeValue = ""
        entryDialog.open()
    }

    function openEditEntry(row, item) {
        editingRow = row
        entryDesc = item.description || ""
        entryAddr = item.addressExpr || ""
        entryOffsets = item.offsetsText || ""
        entryPtrSize = item.pointerSize || 8
        entryTypeKey = item.valueType || "int32"
        entryHex = Boolean(item.hexDisplay)
        entrySigned = Boolean(item.signedDisplay)
        entryStrLen = item.stringLength || 32
        entryFreezeMode = item.freezeMode || "exact"
        entryFreezeValue = item.freezeValue || ""
        entryDialog.open()
    }

    // Ensure scanModeKey remains valid when switching between first/next scan lists.
    Connections {
        target: root.mem
        function onScanStateChanged() {
            if (root.mem && !root.mem.hasScan && root.indexOfKey(root.scanModeItemsFirst, root.scanModeKey) < 0)
                root.scanModeKey = "exact"
            if (root.mem && root.mem.hasScan && root.scanModeKey === "unknown")
                root.scanModeKey = "changed"
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 12
        spacing: 10

        // =====================================================================
        // Process Toolbar
        // =====================================================================
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: procBar.implicitHeight + 14
            radius: theme.panelRadius
            color: theme.surface
            border.width: 1
            border.color: (root.mem && root.mem.attached)
                          ? Qt.rgba(theme.success.r, theme.success.g, theme.success.b, 0.35)
                          : theme.borderSubtle

            ColumnLayout {
                id: procBar
                anchors.fill: parent
                anchors.margins: 7
                spacing: 6

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8

                    Rectangle {
                        width: 8
                        height: 8
                        radius: 4
                        color: (root.mem && root.mem.attached)
                               ? (root.mem.paused ? theme.warning : theme.success)
                               : theme.textMuted
                    }

                    AppComboBox {
                        id: procCombo
                        objectName: "memProcessCombo"
                        Layout.fillWidth: true
                        Layout.minimumWidth: 160
                        implicitHeight: 30
                        model: root.mem ? root.mem.processes : []
                        textRole: "label"
                        currentIndex: root.currentProcessIndex()
                        placeholderText: (root.mem && root.mem.attached)
                                         ? (root.mem.attachedName + " (" + root.mem.attachedPid + ")")
                                         : qsTr("Select process…")
                        accessibleLabel: qsTr("Target process")
                        onActivated: function(idx) {
                            if (!root.mem || idx < 0 || idx >= root.mem.processes.length)
                                return
                            root.mem.attachPid(root.mem.processes[idx].pid)
                        }
                    }

                    AppButton {
                        objectName: "memBrowseProcessBtn"
                        compact: true
                        iconName: "search"
                        text: qsTr("Browse…")
                        tooltip: qsTr("Search and filter running processes")
                        onClicked: root.openProcessPicker()
                    }

                    AppButton {
                        compact: true
                        iconName: "refresh"
                        accessibleName: qsTr("Refresh processes")
                        tooltip: qsTr("Refresh process list")
                        onClicked: if (root.mem) root.mem.refreshProcesses()
                    }

                    AppButton {
                        compact: true
                        primary: !(root.mem && root.mem.attached)
                        iconName: "link"
                        text: (root.mem && root.mem.attached) ? qsTr("Detach") : qsTr("Auto-Attach")
                        onClicked: {
                            if (!root.mem) return
                            if (root.mem.attached) root.mem.detach()
                            else root.mem.autoAttach()
                        }
                    }

                    AppButton {
                        compact: true
                        enabled: Boolean(root.mem && root.mem.attached)
                        iconName: (root.mem && root.mem.paused) ? "play" : "pause"
                        text: (root.mem && root.mem.paused) ? qsTr("Resume") : qsTr("Pause")
                        tooltip: qsTr("Pause or resume target process (SIGSTOP / SIGCONT)")
                        onClicked: if (root.mem) root.mem.togglePause()
                    }

                    AppButton {
                        compact: true
                        ghost: true
                        iconName: "external-link"
                        text: root.poppedOut ? qsTr("Dock") : qsTr("Pop Out")
                        onClicked: root.poppedOut ? root.popInRequested() : root.popOutRequested()
                    }
                }

                // Quick-attach banner when a running game process is detected
                Rectangle {
                    Layout.fillWidth: true
                    visible: Boolean(root.mem && !root.mem.attached && root.mem.suggestedProcess && root.mem.suggestedProcess.pid > 0)
                    implicitHeight: sugRow.implicitHeight + 10
                    radius: theme.controlRadius
                    color: Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.12)
                    border.width: 1
                    border.color: Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.45)

                    RowLayout {
                        id: sugRow
                        anchors.fill: parent
                        anchors.margins: 5
                        spacing: 8
                        Label {
                            Layout.fillWidth: true
                            text: (root.mem && root.mem.suggestedProcess && root.mem.suggestedProcess.label)
                                  ? qsTr("Detected: %1").arg(root.mem.suggestedProcess.label)
                                  : ""
                            elide: Text.ElideRight
                            font.pixelSize: theme.textSize - 2
                            font.weight: Font.Medium
                            color: theme.foreground
                        }
                        AppButton {
                            compact: true
                            primary: true
                            text: qsTr("Attach Now")
                            onClicked: {
                                if (root.mem && root.mem.suggestedProcess && root.mem.suggestedProcess.pid > 0)
                                    root.mem.attachPid(root.mem.suggestedProcess.pid)
                            }
                        }
                    }
                }

                // Inline access error banner (e.g. EPERM / ptrace_scope)
                Rectangle {
                    Layout.fillWidth: true
                    visible: Boolean(root.mem && root.mem.accessError && root.mem.accessError.length > 0)
                    implicitHeight: errLbl.implicitHeight + 10
                    radius: theme.controlRadius
                    color: Qt.rgba(theme.danger.r, theme.danger.g, theme.danger.b, 0.14)
                    border.width: 1
                    border.color: Qt.rgba(theme.danger.r, theme.danger.g, theme.danger.b, 0.45)

                    Label {
                        id: errLbl
                        anchors.fill: parent
                        anchors.margins: 5
                        text: (root.mem && root.mem.accessError) ? root.mem.accessError : ""
                        wrapMode: Text.Wrap
                        font.pixelSize: theme.textSize - 2
                        color: theme.foreground
                    }
                }
            }
        }

        // =====================================================================
        // Sub-View Segmented Strip
        // =====================================================================
        RowLayout {
            Layout.fillWidth: true
            spacing: 8

            Rectangle {
                implicitWidth: subTabRow.implicitWidth + 6
                height: 30
                radius: theme.controlRadius
                color: theme.surfaceRecessed
                border.width: 1
                border.color: theme.borderSubtle

                Row {
                    id: subTabRow
                    anchors.verticalCenter: parent.verticalCenter
                    x: 3
                    spacing: 2

                    Repeater {
                        model: [
                            { idx: 0, title: qsTr("Scanner") },
                            { idx: 1, title: qsTr("Pointer Scanner") },
                            { idx: 2, title: qsTr("Hex Viewer") },
                            { idx: 3, title: qsTr("Struct Dissector") }
                        ]
                        Item {
                            objectName: "memSubTab_" + modelData.idx
                            required property var modelData
                            readonly property bool active: root.subTab === modelData.idx
                            width: subLbl.implicitWidth + 18
                            height: 24
                            Rectangle {
                                anchors.fill: parent
                                radius: Math.max(4, theme.controlRadius - 2)
                                color: active ? theme.surfaceElevated : (subHover.hovered ? theme.surfaceHover : "transparent")
                                border.width: active ? 1 : 0
                                border.color: theme.borderStrong
                            }
                            Label {
                                id: subLbl
                                anchors.centerIn: parent
                                text: modelData.title
                                font.pixelSize: theme.textSize - 2
                                font.weight: active ? Font.DemiBold : Font.Medium
                                color: active ? theme.foreground : theme.textSecondary
                            }
                            HoverHandler { id: subHover; cursorShape: Qt.PointingHandCursor }
                            TapHandler {
                                onTapped: {
                                    root.subTab = modelData.idx
                                    if (modelData.idx === 2 && root.mem && root.mem.attached && root.mem.hexRowCount === 0 && root.mem.modules.length > 0) {
                                        root.hexAddrInput = root.mem.modules[0].base
                                        root.mem.loadHexView(root.hexAddrInput, 256)
                                    }
                                }
                            }
                        }
                    }
                }
            }

            Item { Layout.fillWidth: true }

            Label {
                visible: Boolean(root.mem && root.mem.attached)
                text: (root.mem && root.mem.attached)
                      ? qsTr("%1-bit · %2 module(s)").arg(root.mem.pointerSize * 8).arg(root.mem.modules.length)
                      : ""
                font.family: theme.monoFont
                font.pixelSize: theme.textSize - 2
                color: theme.muted
            }
        }

        // =====================================================================
        // Sub-Views Stack
        // =====================================================================
        StackLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            currentIndex: root.subTab

            // -----------------------------------------------------------------
            // SUB-VIEW 0: Scanner & Cheat Table
            // -----------------------------------------------------------------
            ColumnLayout {
                spacing: 10

                GridLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.preferredHeight: 280
                    Layout.minimumHeight: 190
                    columns: root.width < 760 ? 1 : 2
                    columnSpacing: 10
                    rowSpacing: 10

                    // --- Left: Found Addresses ---
                    Rectangle {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        Layout.minimumWidth: root.width < 760 ? 0 : 220
                        radius: theme.panelRadius
                        color: theme.surface
                        border.width: 1
                        border.color: theme.borderSubtle

                        ColumnLayout {
                            anchors.fill: parent
                            anchors.margins: 8
                            spacing: 6

                            RowLayout {
                                Layout.fillWidth: true
                                Label {
                                    text: qsTr("Found Addresses")
                                    font.weight: Font.DemiBold
                                    font.pixelSize: theme.textSize - 1
                                    color: theme.foreground
                                }
                                Label {
                                    text: root.mem && root.mem.totalHitCount > 0
                                          ? (root.mem.totalHitCount > 250
                                             ? qsTr("(%1, showing 250)").arg(root.mem.totalHitCount)
                                             : qsTr("(%1)").arg(root.mem.totalHitCount))
                                          : ""
                                    font.pixelSize: theme.textSize - 2
                                    color: theme.muted
                                }
                                Item { Layout.fillWidth: true }
                            }

                            // Column header
                            RowLayout {
                                Layout.fillWidth: true
                                Layout.leftMargin: 6
                                Layout.rightMargin: 6
                                spacing: 6
                                Label { Layout.fillWidth: true; text: qsTr("Address"); font.pixelSize: theme.textSize - 3; color: theme.muted }
                                Label { Layout.preferredWidth: 74; text: qsTr("Value"); font.pixelSize: theme.textSize - 3; color: theme.muted }
                                Label { Layout.preferredWidth: 64; text: qsTr("Previous"); font.pixelSize: theme.textSize - 3; color: theme.muted }
                                Item { Layout.preferredWidth: 102 }
                            }

                            ListView {
                                id: scanResultsList
                                objectName: "scanResultsList"
                                Layout.fillWidth: true
                                Layout.fillHeight: true
                                clip: true
                                spacing: 2
                                boundsBehavior: Flickable.StopAtBounds
                                model: root.mem ? root.mem.scanResultsModel : null
                                ScrollBar.vertical: AppScrollBar { id: scanSb }

                                Label {
                                    anchors.centerIn: parent
                                    visible: scanResultsList.count === 0
                                    text: (root.mem && root.mem.snapshotActive)
                                          ? qsTr("Snapshot active — change value and click Next Scan.")
                                          : qsTr("No scan results.")
                                    font.pixelSize: theme.textSize - 2
                                    color: theme.muted
                                    wrapMode: Text.Wrap
                                    horizontalAlignment: Text.AlignHCenter
                                    width: Math.max(120, parent.width - 24)
                                }

                                delegate: Rectangle {
                                    required property int index
                                    required property string address
                                    required property string displayAddress
                                    required property string value
                                    required property string prevValue
                                    width: scanResultsList.width - scanSb.gutter
                                    height: 28
                                    radius: Math.max(3, theme.controlRadius - 2)
                                    color: (index % 2 === 0) ? theme.background : theme.surfaceRecessed
                                    border.width: rowHov.hovered ? 1 : 0
                                    border.color: theme.borderSubtle

                                    HoverHandler { id: rowHov }
                                    TapHandler {
                                        onDoubleTapped: if (root.mem) root.mem.addScanHitToTable(index)
                                    }

                                    RowLayout {
                                        anchors.fill: parent
                                        anchors.leftMargin: 6
                                        anchors.rightMargin: 4
                                        spacing: 6
                                        Label {
                                            Layout.fillWidth: true
                                            text: displayAddress
                                            elide: Text.ElideMiddle
                                            font.family: theme.monoFont
                                            font.pixelSize: theme.textSize - 2
                                            color: theme.foreground
                                        }
                                        Label {
                                            Layout.preferredWidth: 74
                                            text: value
                                            elide: Text.ElideRight
                                            font.family: theme.monoFont
                                            font.pixelSize: theme.textSize - 2
                                            font.weight: value !== prevValue ? Font.DemiBold : Font.Normal
                                            color: value !== prevValue ? theme.accent : theme.foreground
                                        }
                                        Label {
                                            Layout.preferredWidth: 64
                                            text: prevValue
                                            elide: Text.ElideRight
                                            font.family: theme.monoFont
                                            font.pixelSize: theme.textSize - 2
                                            color: theme.muted
                                        }
                                        RowLayout {
                                            spacing: 2
                                            AppButton {
                                                compact: true
                                                implicitHeight: 22
                                                implicitWidth: 24
                                                iconName: "plus"
                                                tooltip: qsTr("Add to Cheat Table")
                                                onClicked: if (root.mem) root.mem.addScanHitToTable(index)
                                            }
                                            AppButton {
                                                compact: true
                                                ghost: true
                                                implicitHeight: 22
                                                text: "H"
                                                tooltip: qsTr("Open in Hex Viewer")
                                                onClicked: root.jumpToHex(address)
                                            }
                                            AppButton {
                                                compact: true
                                                ghost: true
                                                implicitHeight: 22
                                                text: "P"
                                                tooltip: qsTr("Scan Pointers to Address")
                                                onClicked: root.jumpToPtr(address)
                                            }
                                            AppButton {
                                                compact: true
                                                ghost: true
                                                implicitHeight: 22
                                                text: "S"
                                                tooltip: qsTr("Inspect in Struct Dissector")
                                                onClicked: root.jumpToStruct(address)
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }

                    // --- Right: Scan Controls ---
                    Rectangle {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        Layout.preferredWidth: root.width < 760 ? -1 : 330
                        Layout.minimumWidth: root.width < 760 ? 0 : 260
                        radius: theme.panelRadius
                        color: theme.surface
                        border.width: 1
                        border.color: theme.borderSubtle

                        Flickable {
                            anchors.fill: parent
                            anchors.margins: 10
                            clip: true
                            contentWidth: width
                            contentHeight: scanCtrlCol.implicitHeight
                            boundsBehavior: Flickable.StopAtBounds
                            ScrollBar.vertical: AppScrollBar { id: ctrlSb }

                            ColumnLayout {
                                id: scanCtrlCol
                                width: parent.width - ctrlSb.gutter
                                spacing: 8

                                // Action buttons row
                                Flow {
                                    Layout.fillWidth: true
                                    spacing: 6
                                    AppButton {
                                        objectName: "memFirstScanBtn"
                                        primary: !(root.mem && root.mem.hasScan)
                                        enabled: Boolean(root.mem && root.mem.attached && !root.mem.scanning)
                                        text: (root.mem && root.mem.hasScan) ? qsTr("New Scan") : qsTr("First Scan")
                                        onClicked: {
                                            if (!root.mem) return
                                            if (root.mem.hasScan) root.mem.resetScan()
                                            else root.mem.firstScan(root.buildScanOptions())
                                        }
                                    }
                                    AppButton {
                                        objectName: "memNextScanBtn"
                                        primary: Boolean(root.mem && root.mem.hasScan)
                                        enabled: Boolean(root.mem && root.mem.attached && root.mem.hasScan && !root.mem.scanning)
                                        text: qsTr("Next Scan")
                                        onClicked: if (root.mem) root.mem.nextScan(root.buildScanOptions())
                                    }
                                    AppButton {
                                        iconName: "undo"
                                        enabled: Boolean(root.mem && root.mem.canUndo && !root.mem.scanning)
                                        text: qsTr("Undo")
                                        onClicked: if (root.mem) root.mem.undoScan()
                                    }
                                    AppButton {
                                        visible: Boolean(root.mem && root.mem.scanning)
                                        danger: true
                                        text: qsTr("Cancel")
                                        onClicked: if (root.mem) root.mem.cancelScan()
                                    }
                                }

                                // Progress + status
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 3
                                    visible: Boolean(root.mem && (root.mem.scanning || root.mem.scanStatus.length > 0))
                                    ProgressBar {
                                        Layout.fillWidth: true
                                        from: 0
                                        to: 1
                                        value: root.mem ? root.mem.scanProgress : 0
                                    }
                                    Label {
                                        Layout.fillWidth: true
                                        text: root.mem ? root.mem.scanStatus : ""
                                        elide: Text.ElideRight
                                        font.pixelSize: theme.textSize - 2
                                        color: theme.muted
                                    }
                                }

                                // Value field(s)
                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 6
                                    AppTextField {
                                        id: valInput1
                                        objectName: "memValueInput"
                                        Layout.fillWidth: true
                                        implicitHeight: 30
                                        enabled: root.modeNeedsValue1
                                        placeholderText: root.scanTypeKey === "aob"
                                                         ? qsTr("e.g. 48 8B ?? 00")
                                                         : (root.modeNeedsValue2 ? qsTr("Min value") : qsTr("Value"))
                                        Keys.onReturnPressed: {
                                            if (!root.mem || !root.mem.attached || root.mem.scanning) return
                                            if (root.mem.hasScan) root.mem.nextScan(root.buildScanOptions())
                                            else root.mem.firstScan(root.buildScanOptions())
                                        }
                                    }
                                    AppTextField {
                                        id: valInput2
                                        Layout.fillWidth: true
                                        visible: root.modeNeedsValue2
                                        implicitHeight: 30
                                        placeholderText: qsTr("Max value")
                                    }
                                    RowLayout {
                                        spacing: 4
                                        visible: !root.isStringType
                                        AppSwitch {
                                            checked: root.scanHex
                                            label: qsTr("Hex")
                                            onToggled: function(v) { root.scanHex = v }
                                        }
                                        Label { text: qsTr("Hex"); font.pixelSize: theme.textSize - 2; color: theme.textSecondary }
                                    }
                                }

                                // Scan Mode & Value Type
                                GridLayout {
                                    Layout.fillWidth: true
                                    columns: 2
                                    columnSpacing: 8
                                    rowSpacing: 6

                                    Label { text: qsTr("Scan Type"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                                    AppComboBox {
                                        Layout.fillWidth: true
                                        implicitHeight: 30
                                        model: root.activeScanModes
                                        textRole: "label"
                                        currentIndex: root.indexOfKey(root.activeScanModes, root.scanModeKey)
                                        accessibleLabel: qsTr("Scan Type")
                                        onActivated: function(idx) {
                                            root.scanModeKey = root.activeScanModes[idx].key
                                        }
                                    }

                                    Label { text: qsTr("Value Type"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                                    AppComboBox {
                                        Layout.fillWidth: true
                                        implicitHeight: 30
                                        enabled: !(root.mem && root.mem.hasScan)
                                        model: root.valueTypeItems
                                        textRole: "label"
                                        currentIndex: root.indexOfKey(root.valueTypeItems, root.scanTypeKey)
                                        accessibleLabel: qsTr("Value Type")
                                        onActivated: function(idx) {
                                            root.scanTypeKey = root.valueTypeItems[idx].key
                                        }
                                    }
                                }

                                // Compact options toggles
                                Flow {
                                    Layout.fillWidth: true
                                    spacing: 10
                                    RowLayout {
                                        spacing: 5
                                        visible: !root.isStringType
                                        AppSwitch { checked: root.scanFast; label: qsTr("Fast Scan"); onToggled: function(v) { root.scanFast = v } }
                                        Label { text: qsTr("Fast Scan"); font.pixelSize: theme.textSize - 2; color: theme.textSecondary }
                                    }
                                    RowLayout {
                                        spacing: 5
                                        AppSwitch { checked: root.scanWritableOnly; label: qsTr("Writable Only"); onToggled: function(v) { root.scanWritableOnly = v } }
                                        Label { text: qsTr("Writable Only"); font.pixelSize: theme.textSize - 2; color: theme.textSecondary }
                                    }
                                    RowLayout {
                                        spacing: 5
                                        visible: root.scanTypeKey === "utf8" || root.scanTypeKey === "utf16" || root.scanTypeKey === "sjis"
                                        AppSwitch { checked: root.scanCaseSensitive; label: qsTr("Case Sensitive"); onToggled: function(v) { root.scanCaseSensitive = v } }
                                        Label { text: qsTr("Case Sensitive"); font.pixelSize: theme.textSize - 2; color: theme.textSecondary }
                                    }
                                    RowLayout {
                                        spacing: 5
                                        visible: root.scanTypeKey === "float" || root.scanTypeKey === "double"
                                        AppSwitch { checked: root.scanFloatRounded; label: qsTr("Rounded"); onToggled: function(v) { root.scanFloatRounded = v } }
                                        Label { text: qsTr("Rounded"); font.pixelSize: theme.textSize - 2; color: theme.textSecondary }
                                    }
                                    AppButton {
                                        compact: true
                                        ghost: true
                                        text: root.showAdvancedRange ? qsTr("Hide Range") : qsTr("Address Range")
                                        onClicked: root.showAdvancedRange = !root.showAdvancedRange
                                    }
                                }

                                RowLayout {
                                    Layout.fillWidth: true
                                    visible: root.showAdvancedRange
                                    spacing: 6
                                    AppTextField {
                                        id: startRangeInput
                                        Layout.fillWidth: true
                                        implicitHeight: 28
                                        placeholderText: qsTr("Start (0x0)")
                                    }
                                    Label { text: "—"; color: theme.muted }
                                    AppTextField {
                                        id: endRangeInput
                                        Layout.fillWidth: true
                                        implicitHeight: 28
                                        placeholderText: qsTr("End (max)")
                                    }
                                }
                            }
                        }
                    }
                }

                // --- Bottom: Saved Cheat Table ---
                Rectangle {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.preferredHeight: 200
                    Layout.minimumHeight: 140
                    radius: theme.panelRadius
                    color: theme.surface
                    border.width: 1
                    border.color: theme.borderSubtle

                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: 8
                        spacing: 6

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 6
                            Label {
                                text: qsTr("Cheat Table")
                                font.weight: Font.DemiBold
                                font.pixelSize: theme.textSize - 1
                                color: theme.foreground
                            }
                            Label {
                                text: root.mem && root.mem.cheatCount > 0
                                      ? qsTr("(%1 saved, %2 frozen)").arg(root.mem.cheatCount).arg(root.mem.frozenCount)
                                      : ""
                                font.pixelSize: theme.textSize - 2
                                color: theme.muted
                            }
                            Item { Layout.fillWidth: true }
                            AppButton {
                                compact: true
                                iconName: "plus"
                                text: qsTr("Add Address")
                                onClicked: root.openAddEntry()
                            }
                            AppButton {
                                compact: true
                                iconName: "upload"
                                text: qsTr("Import")
                                tooltip: qsTr("Import Cheat Engine .CT or Migaki .json table")
                                onClicked: backend.importCheatTable()
                            }
                            AppButton {
                                compact: true
                                iconName: "download"
                                text: qsTr("Export .CT")
                                onClicked: backend.exportCheatTable("ct")
                            }
                            AppButton {
                                compact: true
                                ghost: true
                                text: qsTr("JSON")
                                tooltip: qsTr("Export table as .json")
                                onClicked: backend.exportCheatTable("json")
                            }
                            AppButton {
                                compact: true
                                ghost: true
                                iconName: "trash"
                                enabled: Boolean(root.mem && root.mem.cheatCount > 0)
                                accessibleName: qsTr("Clear table")
                                tooltip: qsTr("Remove all saved entries")
                                onClicked: if (root.mem) root.mem.clearTable()
                            }
                        }

                        // Table column header
                        RowLayout {
                            Layout.fillWidth: true
                            Layout.leftMargin: 4
                            Layout.rightMargin: 4
                            spacing: 6
                            Label { Layout.preferredWidth: 66; text: qsTr("Freeze"); font.pixelSize: theme.textSize - 3; color: theme.muted }
                            Label { Layout.fillWidth: true; Layout.preferredWidth: 140; text: qsTr("Description"); font.pixelSize: theme.textSize - 3; color: theme.muted }
                            Label { Layout.fillWidth: true; Layout.preferredWidth: 140; text: qsTr("Address"); font.pixelSize: theme.textSize - 3; color: theme.muted }
                            Label { Layout.preferredWidth: 42; text: qsTr("Type"); font.pixelSize: theme.textSize - 3; color: theme.muted }
                            Label { Layout.preferredWidth: 100; text: qsTr("Value"); font.pixelSize: theme.textSize - 3; color: theme.muted }
                            Item { Layout.preferredWidth: 122 }
                        }

                        ListView {
                            id: cheatTableList
                            objectName: "cheatTableList"
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            clip: true
                            spacing: 3
                            boundsBehavior: Flickable.StopAtBounds
                            model: root.mem ? root.mem.cheatTableModel : null
                            ScrollBar.vertical: AppScrollBar { id: tblSb }

                            Label {
                                anchors.centerIn: parent
                                visible: cheatTableList.count === 0
                                text: qsTr("No saved entries yet. Double-click a scan result or click Add Address.")
                                font.pixelSize: theme.textSize - 2
                                color: theme.muted
                            }

                            delegate: Rectangle {
                                required property int index
                                required property string description
                                required property string addressExpr
                                required property string displayAddress
                                required property string offsetsText
                                required property int pointerSize
                                required property string valueType
                                required property string value
                                required property bool hexDisplay
                                required property bool signedDisplay
                                required property int stringLength
                                required property bool frozen
                                required property string freezeMode
                                required property string freezeValue
                                required property bool valid
                                required property bool isPointer

                                width: cheatTableList.width - tblSb.gutter
                                height: 34
                                radius: Math.max(3, theme.controlRadius - 2)
                                color: frozen
                                       ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.10)
                                       : ((index % 2 === 0) ? theme.background : theme.surfaceRecessed)
                                border.width: 1
                                border.color: frozen
                                              ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.40)
                                              : theme.borderSubtle

                                RowLayout {
                                    anchors.fill: parent
                                    anchors.leftMargin: 6
                                    anchors.rightMargin: 4
                                    spacing: 6

                                    RowLayout {
                                        Layout.preferredWidth: 66
                                        spacing: 4
                                        AppSwitch {
                                            checked: frozen
                                            label: qsTr("Freeze")
                                            onToggled: function(v) { if (root.mem) root.mem.setEntryFrozen(index, v) }
                                        }
                                        AppButton {
                                            compact: true
                                            ghost: true
                                            implicitWidth: 22
                                            implicitHeight: 22
                                            text: root.freezeBadgeText(freezeMode)
                                            tooltip: root.freezeModeTooltip(freezeMode)
                                            onClicked: if (root.mem) root.mem.cycleFreezeMode(index)
                                        }
                                    }

                                    Label {
                                        Layout.fillWidth: true
                                        Layout.preferredWidth: 140
                                        text: description
                                        elide: Text.ElideRight
                                        font.pixelSize: theme.textSize - 2
                                        font.weight: Font.Medium
                                        color: theme.foreground
                                    }

                                    Label {
                                        Layout.fillWidth: true
                                        Layout.preferredWidth: 140
                                        text: isPointer ? ("P->" + displayAddress) : displayAddress
                                        elide: Text.ElideMiddle
                                        font.family: theme.monoFont
                                        font.pixelSize: theme.textSize - 2
                                        color: valid ? theme.textSecondary : theme.muted
                                    }

                                    Label {
                                        Layout.preferredWidth: 42
                                        text: root.shortTypeLabel(valueType)
                                        font.family: theme.monoFont
                                        font.pixelSize: theme.textSize - 2
                                        color: theme.accentSecondary
                                    }

                                    AppTextField {
                                        Layout.preferredWidth: 100
                                        implicitHeight: 26
                                        font.family: theme.monoFont
                                        font.pixelSize: theme.textSize - 2
                                        text: value
                                        onAccepted: {
                                            if (root.mem) root.mem.writeTableValue(index, text)
                                            focus = false
                                        }
                                    }

                                    RowLayout {
                                        Layout.preferredWidth: 122
                                        spacing: 2
                                        AppButton {
                                            compact: true; ghost: true; implicitHeight: 22; implicitWidth: 24
                                            iconName: "sliders"
                                            tooltip: qsTr("Edit entry")
                                            onClicked: root.openEditEntry(index, {
                                                description: description,
                                                addressExpr: addressExpr,
                                                offsetsText: offsetsText,
                                                pointerSize: pointerSize,
                                                valueType: valueType,
                                                hexDisplay: hexDisplay,
                                                signedDisplay: signedDisplay,
                                                stringLength: stringLength,
                                                freezeMode: freezeMode,
                                                freezeValue: freezeValue
                                            })
                                        }
                                        AppButton {
                                            compact: true; ghost: true; implicitHeight: 22; text: "H"
                                            tooltip: qsTr("Open in Hex Viewer")
                                            onClicked: root.jumpToHex(displayAddress)
                                        }
                                        AppButton {
                                            compact: true; ghost: true; implicitHeight: 22; text: "P"
                                            tooltip: qsTr("Scan Pointers")
                                            onClicked: root.jumpToPtr(displayAddress)
                                        }
                                        AppButton {
                                            compact: true; ghost: true; implicitHeight: 22; iconName: "x"
                                            tooltip: qsTr("Remove entry")
                                            onClicked: if (root.mem) root.mem.removeTableEntry(index)
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }

            // -----------------------------------------------------------------
            // SUB-VIEW 1: Pointer Scanner
            // -----------------------------------------------------------------
            Rectangle {
                radius: theme.panelRadius
                color: theme.surface
                border.width: 1
                border.color: theme.borderSubtle

                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 10
                    spacing: 8

                    Flow {
                        Layout.fillWidth: true
                        spacing: 8
                        AppTextField {
                            id: ptrTargetField
                            width: 180
                            implicitHeight: 30
                            text: root.ptrTargetAddr
                            onTextEdited: root.ptrTargetAddr = text
                            placeholderText: qsTr("Target addr (0x...)")
                        }
                        RowLayout {
                            spacing: 4
                            Label { text: qsTr("Depth"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                            AppComboBox {
                                id: ptrDepthCombo
                                width: 64
                                implicitHeight: 30
                                model: ["1", "2", "3", "4"]
                                currentIndex: 1
                            }
                        }
                        AppTextField {
                            id: ptrOffsetField
                            width: 96
                            implicitHeight: 30
                            text: "0x400"
                            placeholderText: qsTr("Max offset")
                        }
                        AppButton {
                            primary: true
                            enabled: Boolean(root.mem && root.mem.attached && !root.mem.pointerScanning)
                            text: qsTr("Scan Pointers")
                            onClicked: if (root.mem) root.mem.startPointerScan(root.ptrTargetAddr, ptrDepthCombo.currentIndex + 1, ptrOffsetField.text, 500)
                        }
                        AppButton {
                            enabled: Boolean(root.mem && root.mem.attached && !root.mem.pointerScanning && root.mem.pointerResultCount > 0)
                            text: qsTr("Rescan")
                            tooltip: qsTr("Keep chains that still resolve to the updated target address")
                            onClicked: if (root.mem) root.mem.rescanPointers(root.ptrTargetAddr)
                        }
                        AppButton {
                            visible: Boolean(root.mem && root.mem.pointerScanning)
                            danger: true
                            text: qsTr("Cancel")
                            onClicked: if (root.mem) root.mem.cancelPointerScan()
                        }
                        AppButton {
                            ghost: true
                            enabled: Boolean(root.mem && root.mem.pointerResultCount > 0)
                            text: qsTr("Clear")
                            onClicked: if (root.mem) root.mem.clearPointerResults()
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Label { text: qsTr("Add as type:"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                        AppComboBox {
                            width: 150
                            implicitHeight: 28
                            model: root.valueTypeItems
                            textRole: "label"
                            currentIndex: root.indexOfKey(root.valueTypeItems, root.ptrTypeKey)
                            onActivated: function(idx) { root.ptrTypeKey = root.valueTypeItems[idx].key }
                        }
                        ProgressBar {
                            Layout.fillWidth: true
                            visible: Boolean(root.mem && root.mem.pointerScanning)
                            from: 0; to: 1
                            value: root.mem ? root.mem.pointerProgress : 0
                        }
                        Label {
                            text: root.mem ? root.mem.pointerStatus : ""
                            font.pixelSize: theme.textSize - 2
                            color: theme.muted
                        }
                    }

                    ListView {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        clip: true
                        spacing: 3
                        boundsBehavior: Flickable.StopAtBounds
                        model: root.mem ? root.mem.pointerResultsModel : null
                        ScrollBar.vertical: AppScrollBar { id: ptrSb }

                        Label {
                            anchors.centerIn: parent
                            visible: parent.count === 0
                            text: qsTr("Enter a dynamic address from a scan result and click Scan Pointers to find static module chains.")
                            font.pixelSize: theme.textSize - 2
                            color: theme.muted
                            wrapMode: Text.Wrap
                            horizontalAlignment: Text.AlignHCenter
                            width: Math.max(160, parent.width - 40)
                        }

                        delegate: Rectangle {
                            required property int index
                            required property string expr
                            required property int depth
                            required property string resolvedAddress
                            width: ListView.view ? (ListView.view.width - ptrSb.gutter) : 0
                            height: 30
                            radius: Math.max(3, theme.controlRadius - 2)
                            color: (index % 2 === 0) ? theme.background : theme.surfaceRecessed

                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: 8
                                anchors.rightMargin: 6
                                spacing: 8
                                Label {
                                    Layout.fillWidth: true
                                    text: expr
                                    elide: Text.ElideMiddle
                                    font.family: theme.monoFont
                                    font.pixelSize: theme.textSize - 2
                                    color: theme.foreground
                                }
                                Label {
                                    text: qsTr("D%1").arg(depth)
                                    font.family: theme.monoFont
                                    font.pixelSize: theme.textSize - 3
                                    color: theme.accentSecondary
                                }
                                Label {
                                    text: resolvedAddress
                                    font.family: theme.monoFont
                                    font.pixelSize: theme.textSize - 2
                                    color: theme.muted
                                }
                                AppButton {
                                    compact: true
                                    iconName: "plus"
                                    text: qsTr("Add")
                                    onClicked: if (root.mem) root.mem.addPointerResultToTable(index, root.ptrTypeKey)
                                }
                            }
                        }
                    }
                }
            }

            // -----------------------------------------------------------------
            // SUB-VIEW 2: Hex Viewer
            // -----------------------------------------------------------------
            Rectangle {
                radius: theme.panelRadius
                color: theme.surface
                border.width: 1
                border.color: theme.borderSubtle

                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 10
                    spacing: 8

                    Flow {
                        Layout.fillWidth: true
                        spacing: 6
                        AppTextField {
                            id: hexAddrField
                            width: 190
                            implicitHeight: 30
                            text: root.hexAddrInput
                            onTextEdited: root.hexAddrInput = text
                            placeholderText: qsTr("Address or module+0x...")
                            onAccepted: if (root.mem) root.mem.loadHexView(text, 256)
                        }
                        AppButton {
                            primary: true
                            enabled: Boolean(root.mem && root.mem.attached)
                            text: qsTr("Go")
                            onClicked: if (root.mem) root.mem.loadHexView(root.hexAddrInput, 256)
                        }
                        AppComboBox {
                            width: 190
                            implicitHeight: 30
                            model: root.mem ? root.mem.modules : []
                            textRole: "label"
                            placeholderText: qsTr("Jump to module…")
                            onActivated: function(idx) {
                                if (!root.mem || idx < 0 || idx >= root.mem.modules.length) return
                                const base = root.mem.modules[idx].base
                                root.hexAddrInput = base
                                root.mem.loadHexView(base, 256)
                            }
                        }
                        AppButton {
                            compact: true
                            text: qsTr("Prev")
                            onClicked: { if (root.mem) { root.mem.stepHexPage(-256); root.hexAddrInput = root.mem.hexBaseAddress } }
                        }
                        AppButton {
                            compact: true
                            text: qsTr("Next")
                            onClicked: { if (root.mem) { root.mem.stepHexPage(256); root.hexAddrInput = root.mem.hexBaseAddress } }
                        }
                        RowLayout {
                            spacing: 4
                            AppSwitch {
                                checked: Boolean(root.mem && root.mem.hexAutoRefresh)
                                label: qsTr("Auto-refresh")
                                onToggled: function(v) { if (root.mem) root.mem.hexAutoRefresh = v }
                            }
                            Label { text: qsTr("Auto-refresh"); font.pixelSize: theme.textSize - 2; color: theme.textSecondary }
                        }
                    }

                    // Inline byte editor bar (shown when user clicks a byte)
                    RowLayout {
                        Layout.fillWidth: true
                        visible: root.hexEditAddr.length > 0
                        spacing: 6
                        Label {
                            text: qsTr("Edit byte at %1:").arg(root.hexEditAddr)
                            font.family: theme.monoFont
                            font.pixelSize: theme.textSize - 2
                            color: theme.accent
                        }
                        AppTextField {
                            id: hexByteField
                            width: 64
                            implicitHeight: 26
                            font.family: theme.monoFont
                            text: root.hexEditVal
                            onTextEdited: root.hexEditVal = text
                            onAccepted: {
                                if (root.mem && root.mem.writeHexByte(root.hexEditAddr, text))
                                    root.hexEditAddr = ""
                            }
                        }
                        AppButton {
                            compact: true; primary: true; text: qsTr("Write")
                            onClicked: {
                                if (root.mem && root.mem.writeHexByte(root.hexEditAddr, root.hexEditVal))
                                    root.hexEditAddr = ""
                            }
                        }
                        AppButton { compact: true; ghost: true; text: qsTr("Cancel"); onClicked: root.hexEditAddr = "" }
                    }

                    Label {
                        visible: Boolean(root.mem && root.mem.hexError && root.mem.hexError.length > 0)
                        text: (root.mem && root.mem.hexError) ? root.mem.hexError : ""
                        font.pixelSize: theme.textSize - 2
                        color: theme.danger
                    }

                    ListView {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        clip: true
                        spacing: 2
                        boundsBehavior: Flickable.StopAtBounds
                        model: root.mem ? root.mem.hexRowsModel : null
                        ScrollBar.vertical: AppScrollBar { id: hexSb }

                        delegate: Rectangle {
                            required property string addr
                            required property var bytes
                            required property string ascii
                            required property int index
                            width: ListView.view ? (ListView.view.width - hexSb.gutter) : 0
                            height: 24
                            radius: 3
                            color: (index % 2 === 0) ? theme.background : theme.surfaceRecessed

                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: 6
                                anchors.rightMargin: 6
                                spacing: 10
                                Label {
                                    Layout.preferredWidth: 122
                                    text: addr
                                    font.family: theme.monoFont
                                    font.pixelSize: theme.textSize - 2
                                    color: theme.accentSecondary
                                }
                                Row {
                                    spacing: 4
                                    Repeater {
                                        model: bytes || []
                                        Item {
                                            required property var modelData
                                            required property int index
                                            width: 20
                                            height: 20
                                            Rectangle {
                                                anchors.fill: parent
                                                radius: 2
                                                color: modelData.changed
                                                       ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.25)
                                                       : (byteHov.hovered ? theme.surfaceHover : "transparent")
                                            }
                                            Label {
                                                anchors.centerIn: parent
                                                text: modelData.hex
                                                font.family: theme.monoFont
                                                font.pixelSize: theme.textSize - 2
                                                color: !modelData.valid ? theme.muted : (modelData.changed ? theme.accent : theme.foreground)
                                            }
                                            HoverHandler { id: byteHov; cursorShape: modelData.valid ? Qt.PointingHandCursor : Qt.ArrowCursor }
                                            TapHandler {
                                                onTapped: {
                                                    if (!modelData.valid) return
                                                    root.hexEditAddr = modelData.addr
                                                    root.hexEditVal = modelData.hex
                                                }
                                            }
                                        }
                                    }
                                }
                                Label {
                                    Layout.fillWidth: true
                                    text: ascii
                                    font.family: theme.monoFont
                                    font.pixelSize: theme.textSize - 2
                                    color: theme.muted
                                }
                            }
                        }
                    }
                }
            }

            // -----------------------------------------------------------------
            // SUB-VIEW 3: Struct Dissector
            // -----------------------------------------------------------------
            Rectangle {
                radius: theme.panelRadius
                color: theme.surface
                border.width: 1
                border.color: theme.borderSubtle

                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 10
                    spacing: 8

                    Flow {
                        Layout.fillWidth: true
                        spacing: 6
                        AppButton {
                            compact: true
                            visible: Boolean(root.mem && root.mem.structHistory && root.mem.structHistory.length > 0)
                            iconName: "undo"
                            text: qsTr("Back")
                            onClicked: {
                                if (!root.mem) return
                                root.mem.dissectBack()
                                root.structAddrInput = root.mem.structBaseAddress
                            }
                        }
                        AppTextField {
                            id: structAddrField
                            width: 190
                            implicitHeight: 30
                            text: root.structAddrInput
                            onTextEdited: root.structAddrInput = text
                            placeholderText: qsTr("Base address (0x...)")
                            onAccepted: if (root.mem) root.mem.dissectAddress(text, root.structSizeBytes, false)
                        }
                        AppComboBox {
                            width: 96
                            implicitHeight: 30
                            model: ["256 B", "512 B", "1024 B"]
                            currentIndex: root.structSizeBytes === 1024 ? 2 : (root.structSizeBytes === 512 ? 1 : 0)
                            onActivated: function(idx) {
                                root.structSizeBytes = idx === 2 ? 1024 : (idx === 1 ? 512 : 256)
                                if (root.mem && root.structAddrInput.length > 0)
                                    root.mem.dissectAddress(root.structAddrInput, root.structSizeBytes, false)
                            }
                        }
                        AppButton {
                            primary: true
                            enabled: Boolean(root.mem && root.mem.attached)
                            text: qsTr("Inspect")
                            onClicked: if (root.mem) root.mem.dissectAddress(root.structAddrInput, root.structSizeBytes, false)
                        }
                        AppComboBox {
                            width: 138
                            implicitHeight: 30
                            model: root.valueTypeItems
                            textRole: "label"
                            currentIndex: root.indexOfKey(root.valueTypeItems, root.structAddTypeKey)
                            onActivated: function(idx) { root.structAddTypeKey = root.valueTypeItems[idx].key }
                        }
                    }

                    Label {
                        visible: Boolean(root.mem && root.mem.structError && root.mem.structError.length > 0)
                        text: (root.mem && root.mem.structError) ? root.mem.structError : ""
                        font.pixelSize: theme.textSize - 2
                        color: theme.danger
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        Layout.leftMargin: 6
                        Layout.rightMargin: 6
                        spacing: 6
                        Label { Layout.preferredWidth: 52; text: qsTr("Offset"); font.pixelSize: theme.textSize - 3; color: theme.muted }
                        Label { Layout.preferredWidth: 96; text: qsTr("Bytes"); font.pixelSize: theme.textSize - 3; color: theme.muted }
                        Label { Layout.preferredWidth: 88; text: "Int32"; font.pixelSize: theme.textSize - 3; color: theme.muted }
                        Label { Layout.preferredWidth: 78; text: "Float"; font.pixelSize: theme.textSize - 3; color: theme.muted }
                        Label { Layout.preferredWidth: 88; text: "Double"; font.pixelSize: theme.textSize - 3; color: theme.muted }
                        Label { Layout.fillWidth: true; text: qsTr("Pointer"); font.pixelSize: theme.textSize - 3; color: theme.muted }
                        Label { Layout.preferredWidth: 42; text: "ASCII"; font.pixelSize: theme.textSize - 3; color: theme.muted }
                        Item { Layout.preferredWidth: 28 }
                    }

                    ListView {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        clip: true
                        spacing: 2
                        boundsBehavior: Flickable.StopAtBounds
                        model: root.mem ? root.mem.structRows : []
                        ScrollBar.vertical: AppScrollBar { id: stSb }

                        delegate: Rectangle {
                            required property var modelData
                            required property int index
                            width: ListView.view ? (ListView.view.width - stSb.gutter) : 0
                            height: 26
                            radius: 3
                            color: (index % 2 === 0) ? theme.background : theme.surfaceRecessed

                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: 6
                                anchors.rightMargin: 4
                                spacing: 6
                                Label { Layout.preferredWidth: 52; text: modelData.offset; font.family: theme.monoFont; font.pixelSize: theme.textSize - 2; color: theme.accentSecondary }
                                Label { Layout.preferredWidth: 96; text: modelData.hexBytes; font.family: theme.monoFont; font.pixelSize: theme.textSize - 2; color: theme.muted }
                                Label { Layout.preferredWidth: 88; text: modelData.int32Val; elide: Text.ElideRight; font.family: theme.monoFont; font.pixelSize: theme.textSize - 2; color: theme.foreground }
                                Label { Layout.preferredWidth: 78; text: modelData.floatVal; elide: Text.ElideRight; font.family: theme.monoFont; font.pixelSize: theme.textSize - 2; color: theme.foreground }
                                Label { Layout.preferredWidth: 88; text: modelData.doubleVal; elide: Text.ElideRight; font.family: theme.monoFont; font.pixelSize: theme.textSize - 2; color: theme.muted }
                                Item {
                                    Layout.fillWidth: true
                                    implicitHeight: 20
                                    Label {
                                        anchors.fill: parent
                                        verticalAlignment: Text.AlignVCenter
                                        text: modelData.pointerValid ? ("→ " + modelData.pointerVal) : ""
                                        elide: Text.ElideMiddle
                                        font.family: theme.monoFont
                                        font.pixelSize: theme.textSize - 2
                                        color: theme.accent
                                    }
                                    HoverHandler { cursorShape: modelData.pointerValid ? Qt.PointingHandCursor : Qt.ArrowCursor }
                                    TapHandler {
                                        onTapped: {
                                            if (!modelData.pointerValid || !root.mem) return
                                            root.structAddrInput = modelData.pointerTarget
                                            root.mem.dissectAddress(modelData.pointerTarget, root.structSizeBytes, true)
                                        }
                                    }
                                }
                                Label { Layout.preferredWidth: 42; text: modelData.textPreview; font.family: theme.monoFont; font.pixelSize: theme.textSize - 2; color: theme.muted }
                                AppButton {
                                    compact: true
                                    implicitWidth: 24
                                    implicitHeight: 20
                                    iconName: "plus"
                                    tooltip: qsTr("Add to Cheat Table")
                                    onClicked: if (root.mem) root.mem.addStructFieldToTable(index, root.structAddTypeKey)
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    // =========================================================================
    // Searchable Process Picker Dialog
    // =========================================================================
    Dialog {
        id: processPickerDialog
        objectName: "memProcessPickerDialog"
        width: Math.min(620, root.width - 32)
        height: Math.min(480, root.height - 32)
        anchors.centerIn: Overlay.overlay
        modal: true
        focus: true
        padding: 16
        Overlay.modal: Rectangle { color: theme.scrim }
        background: Rectangle {
            color: theme.surface
            border.width: 1
            border.color: theme.borderStrong
            radius: theme.panelRadius
        }
        onOpened: Qt.callLater(function() { procSearchField.forceActiveFocus() })

        ColumnLayout {
            anchors.fill: parent
            spacing: 10

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Label {
                    text: qsTr("Select Target Process")
                    font.pixelSize: theme.textSize + 2
                    font.weight: Font.DemiBold
                    color: theme.foreground
                }
                Item { Layout.fillWidth: true }
                AppButton {
                    compact: true
                    iconName: "refresh"
                    text: qsTr("Refresh")
                    onClicked: if (root.mem) root.mem.refreshProcesses()
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                AppTextField {
                    id: procSearchField
                    Layout.fillWidth: true
                    implicitHeight: 32
                    searchStyle: true
                    showClear: true
                    placeholderText: qsTr("Search by name, PID, or path…")
                    text: root.procSearchText
                    onTextEdited: root.procSearchText = text
                }
                AppButton {
                    compact: true
                    primary: root.procGamesOnly
                    text: qsTr("Games")
                    onClicked: root.procGamesOnly = true
                }
                AppButton {
                    compact: true
                    primary: !root.procGamesOnly
                    text: qsTr("All (%1)").arg(root.mem && root.mem.processes ? root.mem.processes.length : 0)
                    onClicked: root.procGamesOnly = false
                }
            }

            ListView {
                id: pickerList
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                spacing: 3
                boundsBehavior: Flickable.StopAtBounds
                model: processPickerDialog.visible ? root.filteredProcesses() : []
                ScrollBar.vertical: AppScrollBar { id: pickerSb }

                Label {
                    anchors.centerIn: parent
                    visible: pickerList.count === 0
                    text: root.procGamesOnly
                          ? qsTr("No game processes matched. Switch to All to browse every process.")
                          : qsTr("No matching processes.")
                    font.pixelSize: theme.textSize - 2
                    color: theme.muted
                    wrapMode: Text.Wrap
                    horizontalAlignment: Text.AlignHCenter
                    width: Math.max(160, parent.width - 32)
                }

                delegate: Rectangle {
                    required property var modelData
                    required property int index
                    width: ListView.view ? (ListView.view.width - pickerSb.gutter) : 0
                    height: 46
                    radius: Math.max(4, theme.controlRadius - 1)
                    color: modelData.isDescendant
                           ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.08)
                           : ((index % 2 === 0) ? theme.background : theme.surfaceRecessed)
                    border.width: pRowHov.hovered ? 1 : (modelData.isDescendant ? 1 : 0)
                    border.color: modelData.isDescendant
                                  ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.40)
                                  : theme.borderSubtle

                    HoverHandler { id: pRowHov; cursorShape: Qt.PointingHandCursor }
                    TapHandler {
                        onDoubleTapped: {
                            if (root.mem) root.mem.attachPid(modelData.pid)
                            processPickerDialog.close()
                        }
                    }

                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 10
                        anchors.rightMargin: 8
                        spacing: 8

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 1
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 6
                                Label {
                                    text: (modelData.isDescendant ? "★ " : "") + String(modelData.name || "")
                                    font.pixelSize: theme.textSize - 1
                                    font.weight: Font.DemiBold
                                    color: theme.foreground
                                    elide: Text.ElideRight
                                    Layout.maximumWidth: 300
                                }
                                Label {
                                    text: String(modelData.pid)
                                    font.family: theme.monoFont
                                    font.pixelSize: theme.textSize - 2
                                    color: theme.accentSecondary
                                }
                                Label {
                                    text: Math.round((modelData.rssKb || 0) / 1024) + " MB"
                                    font.family: theme.monoFont
                                    font.pixelSize: theme.textSize - 2
                                    color: theme.muted
                                }
                                Item { Layout.fillWidth: true }
                            }
                            Label {
                                Layout.fillWidth: true
                                text: String(modelData.cmdline || "")
                                elide: Text.ElideMiddle
                                font.family: theme.monoFont
                                font.pixelSize: theme.textSize - 3
                                color: theme.muted
                            }
                        }

                        AppButton {
                            compact: true
                            primary: Boolean(modelData.isGameCandidate)
                            text: qsTr("Attach")
                            onClicked: {
                                if (root.mem) root.mem.attachPid(modelData.pid)
                                processPickerDialog.close()
                            }
                        }
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                AppButton { text: qsTr("Close"); onClicked: processPickerDialog.close() }
            }
        }
    }

    // =========================================================================
    // Add / Edit Cheat Table Entry Dialog
    // =========================================================================
    Dialog {
        id: entryDialog
        width: Math.min(460, root.width - 32)
        anchors.centerIn: Overlay.overlay
        modal: true
        focus: true
        padding: 18
        Overlay.modal: Rectangle { color: theme.scrim }
        background: Rectangle {
            color: theme.surface
            border.width: 1
            border.color: theme.borderStrong
            radius: theme.panelRadius
        }

        ColumnLayout {
            width: entryDialog.availableWidth
            spacing: 10

            Label {
                text: root.editingRow >= 0 ? qsTr("Edit Address") : qsTr("Add Address Manually")
                font.pixelSize: theme.textSize + 2
                font.weight: Font.DemiBold
                color: theme.foreground
            }

            GridLayout {
                Layout.fillWidth: true
                columns: 2
                columnSpacing: 10
                rowSpacing: 8

                Label { text: qsTr("Description"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                AppTextField { Layout.fillWidth: true; implicitHeight: 30; text: root.entryDesc; onTextEdited: root.entryDesc = text }

                Label { text: qsTr("Address / Module"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                AppTextField { Layout.fillWidth: true; implicitHeight: 30; placeholderText: "0x7F... or Game.exe+0x1A2B"; text: root.entryAddr; onTextEdited: root.entryAddr = text }

                Label { text: qsTr("Pointer Offsets"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                AppTextField { Layout.fillWidth: true; implicitHeight: 30; placeholderText: qsTr("Optional hex, e.g. 0x10, 0x28"); text: root.entryOffsets; onTextEdited: root.entryOffsets = text }

                Label { text: qsTr("Value Type"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                AppComboBox {
                    Layout.fillWidth: true
                    implicitHeight: 30
                    model: root.valueTypeItems
                    textRole: "label"
                    currentIndex: root.indexOfKey(root.valueTypeItems, root.entryTypeKey)
                    onActivated: function(idx) { root.entryTypeKey = root.valueTypeItems[idx].key }
                }

                Label { text: qsTr("Pointer Size"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                AppComboBox {
                    Layout.fillWidth: true
                    implicitHeight: 30
                    model: ["64-bit", "32-bit"]
                    currentIndex: root.entryPtrSize === 4 ? 1 : 0
                    onActivated: function(idx) { root.entryPtrSize = idx === 1 ? 4 : 8 }
                }

                Label { text: qsTr("Freeze Mode"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                AppComboBox {
                    Layout.fillWidth: true
                    implicitHeight: 30
                    model: [qsTr("Exact lock"), qsTr("Allow increase"), qsTr("Allow decrease")]
                    currentIndex: root.entryFreezeMode === "allow_increase" ? 1 : (root.entryFreezeMode === "allow_decrease" ? 2 : 0)
                    onActivated: function(idx) {
                        root.entryFreezeMode = idx === 1 ? "allow_increase" : (idx === 2 ? "allow_decrease" : "exact")
                    }
                }
            }

            RowLayout {
                spacing: 14
                RowLayout {
                    spacing: 5
                    AppSwitch { checked: root.entryHex; label: qsTr("Hex"); onToggled: function(v) { root.entryHex = v } }
                    Label { text: qsTr("Hex"); font.pixelSize: theme.textSize - 2; color: theme.textSecondary }
                }
                RowLayout {
                    spacing: 5
                    AppSwitch { checked: root.entrySigned; label: qsTr("Signed"); onToggled: function(v) { root.entrySigned = v } }
                    Label { text: qsTr("Signed"); font.pixelSize: theme.textSize - 2; color: theme.textSecondary }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Item { Layout.fillWidth: true }
                AppButton { text: qsTr("Cancel"); onClicked: entryDialog.close() }
                AppButton {
                    primary: true
                    text: root.editingRow >= 0 ? qsTr("Save") : qsTr("Add")
                    onClicked: {
                        if (!root.mem) return
                        const payload = {
                            description: root.entryDesc,
                            addressExpr: root.entryAddr,
                            offsetsText: root.entryOffsets,
                            pointerSize: root.entryPtrSize,
                            valueType: root.entryTypeKey,
                            hexDisplay: root.entryHex,
                            signedDisplay: root.entrySigned,
                            stringLength: root.entryStrLen,
                            freezeMode: root.entryFreezeMode
                        }
                        const ok = root.editingRow >= 0
                                   ? root.mem.updateTableEntry(root.editingRow, payload)
                                   : root.mem.addManualEntry(payload)
                        if (ok) entryDialog.close()
                    }
                }
            }
        }
    }
}

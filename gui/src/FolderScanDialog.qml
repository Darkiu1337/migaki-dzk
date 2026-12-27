import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts

// Parent-folder scanner dialog with a continuous multi-executable picker
// (steps through each ambiguous Proton folder in-place inside the same popup)
// followed by a review summary covering additions, removed games, and duplicates.
Dialog {
    id: root
    objectName: "folderScanDialog"

    required property bool rightToLeft

    readonly property var scan: backend.folderScan || ({})
    readonly property string phase: scan.phase || "idle"
    readonly property int pendingCount: scan.pendingCount || 0
    readonly property int currentIndex: scan.currentIndex || 0
    readonly property var currentItem: scan.currentItem || ({})
    readonly property var candidates: (currentItem && currentItem.candidates) ? currentItem.candidates : []
    readonly property var upgradeItems: scan.upgrades || []
    readonly property var resolvedItems: scan.resolvedItems || []
    readonly property var removedItems: scan.removedItems || []
    readonly property var duplicateItems: scan.duplicateItems || []
    readonly property var skippedFolders: scan.skippedFolders || []
    readonly property int alreadyCount: scan.alreadyInLibraryCount || 0
    readonly property int checkedTotal: scan.checkedTotal || 0
    readonly property bool scanBusy: Boolean(scan.busy)

    function formatBytes(bytes) {
        const n = Number(bytes || 0)
        if (n <= 0)
            return ""
        if (n < 1024)
            return n + " B"
        if (n < 1024 * 1024)
            return (n / 1024).toFixed(n < 10240 ? 1 : 0) + " KB"
        return (n / (1024 * 1024)).toFixed(1) + " MB"
    }

    function runnerLabel(r) {
        if (r === "native")
            return qsTr("Native")
        if (r === "rpgmaker")
            return qsTr("RPG Maker")
        return qsTr("Proton")
    }

    function runnerColor(r) {
        if (r === "native")
            return theme.success
        if (r === "rpgmaker")
            return theme.accentSecondary
        return theme.accent
    }

    width: Math.min(580, (Overlay.overlay ? Overlay.overlay.width : 700) - 40)
    height: Math.min(560, Math.max(260, (Overlay.overlay ? Overlay.overlay.height : 500) - 40))
    anchors.centerIn: Overlay.overlay
    modal: true
    focus: true
    padding: 20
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

    onOpened: rootLayout.forceActiveFocus()

    onClosed: {
        if (root.phase !== "idle")
            backend.resetFolderScan()
    }

    Connections {
        target: backend
        function onFolderScanCompleted() {
            if (root.opened)
                root.close()
        }
    }

    ColumnLayout {
        id: rootLayout
        anchors.fill: parent
        spacing: 12
        focus: true
        LayoutMirroring.enabled: root.rightToLeft
        LayoutMirroring.childrenInherit: true

        Keys.onPressed: function(event) {
            if (root.phase !== "selecting")
                return
            if (event.key >= Qt.Key_1 && event.key <= Qt.Key_9) {
                const idx = event.key - Qt.Key_1
                if (idx >= 0 && idx < root.candidates.length) {
                    backend.selectScanCandidate(root.candidates[idx].path)
                    event.accepted = true
                }
            } else if (event.key === Qt.Key_Backspace) {
                if (root.currentIndex > 0) {
                    backend.previousScanCandidate()
                    event.accepted = true
                }
            }
        }

        // =================================================================
        // PHASE 1: SCANNING
        // =================================================================
        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.phase === "scanning"
            spacing: 12

            Item { Layout.fillHeight: true }

            BusyIndicator {
                Layout.alignment: Qt.AlignHCenter
                running: root.phase === "scanning"
                Layout.preferredWidth: 28
                Layout.preferredHeight: 28
            }

            Label {
                Layout.alignment: Qt.AlignHCenter
                text: qsTr("Scanning folder…")
                font.pixelSize: theme.textSize + 2
                font.weight: Font.DemiBold
                color: theme.foreground
            }

            Label {
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignHCenter
                elide: Text.ElideMiddle
                text: root.scan.parent || ""
                font.pixelSize: theme.textSize - 2
                color: theme.muted
            }

            Item { Layout.fillHeight: true }

            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                AppButton {
                    text: qsTr("Cancel")
                    onClicked: root.close()
                }
            }
        }

        // =================================================================
        // PHASE 2: CONTINUOUS EXECUTABLE PICKER
        // =================================================================
        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.phase === "selecting"
            spacing: 10

            // Header + progress counter
            RowLayout {
                Layout.fillWidth: true
                spacing: 8

                Label {
                    Layout.fillWidth: true
                    text: qsTr("Select Executable")
                    font.pixelSize: theme.textSize + 3
                    font.weight: Font.DemiBold
                    color: theme.foreground
                }

                Rectangle {
                    implicitWidth: progLbl.implicitWidth + 16
                    implicitHeight: 22
                    radius: 11
                    color: Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.14)
                    border.width: 1
                    border.color: Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.4)
                    Label {
                        id: progLbl
                        objectName: "scanProgressLabel"
                        anchors.centerIn: parent
                        text: qsTr("%1 of %2").arg(root.currentIndex + 1).arg(Math.max(1, root.pendingCount))
                        font.pixelSize: Math.max(10, theme.textSize - 3)
                        font.weight: Font.DemiBold
                        color: theme.accent
                    }
                }
            }

            // Progress bar
            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: 3
                radius: 1.5
                color: theme.surfaceRecessed
                clip: true
                Rectangle {
                    width: root.pendingCount > 0
                           ? parent.width * ((root.currentIndex + 1) / root.pendingCount)
                           : 0
                    height: parent.height
                    radius: 1.5
                    color: theme.accent
                    Behavior on width { NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
                }
            }

            // Folder context card
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: ctxCol.implicitHeight + 18
                radius: theme.controlRadius
                color: theme.surfaceElevated
                border.width: 1
                border.color: theme.border

                ColumnLayout {
                    id: ctxCol
                    anchors.fill: parent
                    anchors.margins: 9
                    spacing: 4

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        AppIcon {
                            name: "folder"
                            size: 15
                            color: theme.accent
                        }
                        Label {
                            objectName: "scanCurrentFolderName"
                            Layout.fillWidth: true
                            text: root.currentItem.folder_name || ""
                            elide: Text.ElideRight
                            font.pixelSize: theme.textSize + 2
                            font.weight: Font.DemiBold
                            color: theme.foreground
                        }
                        Rectangle {
                            visible: Boolean(root.currentItem.detail)
                            implicitWidth: Math.min(200, engLbl.implicitWidth + 12)
                            implicitHeight: 20
                            radius: Math.max(3, theme.controlRadius - 2)
                            color: theme.surfaceRecessed
                            border.width: 1
                            border.color: theme.borderSubtle
                            Label {
                                id: engLbl
                                anchors.centerIn: parent
                                width: Math.min(implicitWidth, 188)
                                elide: Text.ElideRight
                                text: root.currentItem.detail || ""
                                font.pixelSize: Math.max(10, theme.textSize - 3)
                                color: theme.muted
                            }
                        }
                    }

                    Label {
                        Layout.fillWidth: true
                        elide: Text.ElideMiddle
                        text: root.currentItem.folder || ""
                        font.pixelSize: Math.max(10, theme.textSize - 3)
                        color: theme.muted
                    }
                }
            }

            Label {
                Layout.fillWidth: true
                text: qsTr("Multiple Windows executables found. Pick the one to launch with Proton:")
                wrapMode: Text.Wrap
                font.pixelSize: theme.textSize - 2
                color: theme.muted
            }

            // Clickable executable list
            Flickable {
                id: candFlick
                objectName: "scanCandidatesFlick"
                Layout.fillWidth: true
                Layout.fillHeight: true
                contentWidth: width
                contentHeight: candCol.implicitHeight + 4
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: AppScrollBar { id: candSb }

                ColumnLayout {
                    id: candCol
                    width: Math.max(0, parent.width - candSb.gutter)
                    spacing: 6

                    Repeater {
                        model: root.candidates

                        Rectangle {
                            id: candCard
                            objectName: "scanCandidate_" + index
                            required property var modelData
                            required property int index

                            readonly property bool isRec: Boolean(modelData.recommended)
                            readonly property bool isPrevChosen: Boolean(root.currentItem.chosenPath
                                                                         && root.currentItem.chosenPath === modelData.path)
                            readonly property string metaText: {
                                const parts = []
                                if (modelData.arch)
                                    parts.push(String(modelData.arch))
                                const sz = root.formatBytes(modelData.size_bytes)
                                if (sz.length > 0)
                                    parts.push(sz)
                                return parts.join(" · ")
                            }

                            Layout.fillWidth: true
                            implicitHeight: candRow.implicitHeight + 16
                            radius: theme.controlRadius
                            color: candHover.hovered
                                   ? theme.surfaceHover
                                   : (candCard.isPrevChosen
                                      ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.12)
                                      : theme.surfaceRecessed)
                            border.width: 1
                            border.color: candHover.hovered || candCard.isPrevChosen
                                          ? theme.accent
                                          : (candCard.isRec
                                             ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.45)
                                             : theme.borderSubtle)

                            HoverHandler {
                                id: candHover
                                cursorShape: Qt.PointingHandCursor
                            }
                            TapHandler {
                                onTapped: backend.selectScanCandidate(candCard.modelData.path)
                            }

                            RowLayout {
                                id: candRow
                                anchors.fill: parent
                                anchors.margins: 8
                                spacing: 10

                                Rectangle {
                                    Layout.preferredWidth: 24
                                    Layout.preferredHeight: 24
                                    radius: Math.max(4, theme.controlRadius - 2)
                                    color: candHover.hovered || candCard.isRec ? theme.accent : theme.surfaceElevated
                                    border.width: 1
                                    border.color: candHover.hovered || candCard.isRec ? theme.accent : theme.borderSubtle
                                    Label {
                                        anchors.centerIn: parent
                                        text: candCard.index < 9 ? String(candCard.index + 1) : "·"
                                        font.family: theme.monoFont
                                        font.pixelSize: theme.textSize - 2
                                        font.weight: Font.DemiBold
                                        color: candHover.hovered || candCard.isRec ? theme.background : theme.muted
                                    }
                                }

                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 1
                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: 8
                                        Label {
                                            Layout.fillWidth: true
                                            text: candCard.modelData.filename || ""
                                            elide: Text.ElideRight
                                            font.pixelSize: theme.textSize - 1
                                            font.weight: Font.DemiBold
                                            color: theme.foreground
                                        }
                                        Rectangle {
                                            visible: candCard.isRec
                                            implicitWidth: recLbl.implicitWidth + 10
                                            implicitHeight: 18
                                            radius: 9
                                            color: Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.16)
                                            Label {
                                                id: recLbl
                                                anchors.centerIn: parent
                                                text: qsTr("Recommended")
                                                font.pixelSize: Math.max(9, theme.textSize - 4)
                                                font.weight: Font.DemiBold
                                                color: theme.accent
                                            }
                                        }
                                    }
                                    Label {
                                        Layout.fillWidth: true
                                        visible: candCard.metaText.length > 0
                                        text: candCard.metaText
                                        font.pixelSize: Math.max(10, theme.textSize - 3)
                                        color: theme.muted
                                    }
                                }

                                AppIcon {
                                    name: "chevron-right"
                                    size: 14
                                    color: candHover.hovered ? theme.accent : theme.muted
                                }
                            }
                        }
                    }
                }
            }

            Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.borderSubtle }

            // Footer
            RowLayout {
                Layout.fillWidth: true
                spacing: 6
                AppButton {
                    visible: root.currentIndex > 0
                    text: qsTr("Back")
                    onClicked: backend.previousScanCandidate()
                }
                AppButton {
                    text: qsTr("Skip")
                    onClicked: backend.skipScanCandidate()
                }
                AppButton {
                    visible: (root.pendingCount - root.currentIndex) > 1
                    ghost: true
                    text: qsTr("Skip All")
                    onClicked: backend.skipRemainingScanCandidates()
                }
                Item { Layout.fillWidth: true }
                AppButton {
                    text: qsTr("Cancel")
                    onClicked: root.close()
                }
            }
        }

        // =================================================================
        // PHASE 3: REVIEW & APPLY
        // =================================================================
        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.phase === "review"
            spacing: 10

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 2
                Label {
                    text: qsTr("Scan Results")
                    font.pixelSize: theme.textSize + 3
                    font.weight: Font.DemiBold
                    color: theme.foreground
                }
                Label {
                    Layout.fillWidth: true
                    elide: Text.ElideMiddle
                    text: root.scan.parent || ""
                    font.pixelSize: Math.max(10, theme.textSize - 3)
                    color: theme.muted
                }
            }

            Flickable {
                id: reviewFlick
                objectName: "scanReviewFlick"
                Layout.fillWidth: true
                Layout.fillHeight: true
                contentWidth: width
                contentHeight: reviewCol.implicitHeight + 6
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: AppScrollBar { id: revSb }

                ColumnLayout {
                    id: reviewCol
                    width: Math.max(0, parent.width - revSb.gutter)
                    spacing: 10

                    // --- Version Upgrades ---
                    ColumnLayout {
                        objectName: "scanUpgradesSection"
                        Layout.fillWidth: true
                        visible: root.upgradeItems.length > 0
                        spacing: 5
                        Label {
                            text: qsTr("Version Upgrades (%1)").arg(root.upgradeItems.length)
                            font.pixelSize: theme.textSize - 1
                            font.weight: Font.DemiBold
                            color: theme.success
                        }
                        Repeater {
                            model: root.upgradeItems
                            Rectangle {
                                required property var modelData
                                required property int index
                                Layout.fillWidth: true
                                implicitHeight: upRow.implicitHeight + 10
                                radius: theme.controlRadius
                                color: Qt.rgba(theme.success.r, theme.success.g, theme.success.b, 0.08)
                                border.width: 1
                                border.color: Qt.rgba(theme.success.r, theme.success.g, theme.success.b, 0.35)
                                ColumnLayout {
                                    id: upRow
                                    anchors.fill: parent
                                    anchors.margins: 5
                                    spacing: 4
                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: 8
                                        CheckBox {
                                            checked: Boolean(modelData.checked)
                                            onToggled: backend.setScanItemChecked("upgrades", index, checked)
                                        }
                                        ColumnLayout {
                                            Layout.fillWidth: true
                                            spacing: 1
                                            Label {
                                                Layout.fillWidth: true
                                                elide: Text.ElideRight
                                                font.pixelSize: theme.textSize - 1
                                                font.weight: Font.Medium
                                                color: theme.foreground
                                                text: {
                                                    const nm = modelData.existing_name || modelData.gid || ""
                                                    const ov = modelData.old_version || (modelData.existing_archived ? qsTr("Archived") : "")
                                                    const nv = modelData.new_version || ""
                                                    if (ov && nv)
                                                        return nm + " (" + ov + " → " + nv + ")"
                                                    if (nv)
                                                        return nm + " (" + nv + ")"
                                                    return nm
                                                }
                                            }
                                            Label {
                                                Layout.fillWidth: true
                                                elide: Text.ElideMiddle
                                                font.pixelSize: Math.max(10, theme.textSize - 3)
                                                color: theme.muted
                                                text: modelData.merge_remove_gid
                                                      ? qsTr("Merge duplicate entry into existing catalog record")
                                                      : (modelData.target || "")
                                            }
                                        }
                                        Rectangle {
                                            implicitWidth: upRLbl.implicitWidth + 10
                                            implicitHeight: 20
                                            radius: 10
                                            color: Qt.rgba(root.runnerColor(modelData.runner).r,
                                                           root.runnerColor(modelData.runner).g,
                                                           root.runnerColor(modelData.runner).b, 0.14)
                                            Label {
                                                id: upRLbl
                                                anchors.centerIn: parent
                                                text: root.runnerLabel(modelData.runner)
                                                font.pixelSize: Math.max(10, theme.textSize - 3)
                                                font.weight: Font.DemiBold
                                                color: root.runnerColor(modelData.runner)
                                            }
                                        }
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Layout.leftMargin: 32
                                        visible: Boolean(modelData.checked) && Boolean(modelData.old_folder_exists)
                                        spacing: 12
                                        CheckBox {
                                            readonly property int sc: modelData.saves ? Number(modelData.saves.total_files || 0) : 0
                                            visible: sc > 0
                                            text: qsTr("Copy %1 save file(s)").arg(sc)
                                            font.pixelSize: Math.max(10, theme.textSize - 3)
                                            checked: Boolean(modelData.migrateSaves)
                                            onToggled: backend.setScanItemOption("upgrades", index, "migrateSaves", checked)
                                        }
                                        CheckBox {
                                            text: qsTr("Move old folder to Trash")
                                            font.pixelSize: Math.max(10, theme.textSize - 3)
                                            checked: Boolean(modelData.removeOldFolder)
                                            onToggled: backend.setScanItemOption("upgrades", index, "removeOldFolder", checked)
                                        }
                                        Item { Layout.fillWidth: true }
                                    }
                                }
                            }
                        }
                    }

                    // --- Games to Add ---
                    ColumnLayout {
                        Layout.fillWidth: true
                        visible: root.resolvedItems.length > 0
                        spacing: 5
                        Label {
                            text: qsTr("Games to Add (%1)").arg(root.resolvedItems.length)
                            font.pixelSize: theme.textSize - 1
                            font.weight: Font.DemiBold
                            color: theme.foreground
                        }
                        Repeater {
                            model: root.resolvedItems
                            Rectangle {
                                required property var modelData
                                required property int index
                                Layout.fillWidth: true
                                implicitHeight: addRow.implicitHeight + 10
                                radius: theme.controlRadius
                                color: theme.surfaceRecessed
                                border.width: 1
                                border.color: theme.borderSubtle
                                ColumnLayout {
                                    id: addRow
                                    anchors.fill: parent
                                    anchors.margins: 5
                                    spacing: 4
                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 8
                                    CheckBox {
                                        checked: Boolean(modelData.checked)
                                        onToggled: backend.setScanItemChecked("add", index, checked)
                                    }
                                    ColumnLayout {
                                        Layout.fillWidth: true
                                        spacing: 1
                                        Label {
                                            Layout.fillWidth: true
                                            text: modelData.name || ""
                                            elide: Text.ElideRight
                                            font.pixelSize: theme.textSize - 1
                                            font.weight: Font.Medium
                                            color: theme.foreground
                                        }
                                        Label {
                                            Layout.fillWidth: true
                                            text: modelData.targetName || modelData.target || ""
                                            elide: Text.ElideMiddle
                                            font.pixelSize: Math.max(10, theme.textSize - 3)
                                            color: theme.muted
                                        }
                                    }
                                    Rectangle {
                                        implicitWidth: rLbl.implicitWidth + 10
                                        implicitHeight: 20
                                        radius: 10
                                        color: Qt.rgba(root.runnerColor(modelData.runner).r,
                                                       root.runnerColor(modelData.runner).g,
                                                       root.runnerColor(modelData.runner).b, 0.14)
                                        Label {
                                            id: rLbl
                                            anchors.centerIn: parent
                                            text: root.runnerLabel(modelData.runner)
                                            font.pixelSize: Math.max(10, theme.textSize - 3)
                                            font.weight: Font.DemiBold
                                            color: root.runnerColor(modelData.runner)
                                        }
                                    }
                                    AppButton {
                                        visible: (modelData.pickerIndex !== undefined && modelData.pickerIndex >= 0)
                                        ghost: true
                                        text: qsTr("Change")
                                        onClicked: backend.editScanSelection(modelData.pickerIndex)
                                    }
                                }
                                RowLayout {
                                    Layout.fillWidth: true
                                    Layout.leftMargin: 32
                                    visible: Boolean(modelData.checked) && Boolean(modelData.older_folders && modelData.older_folders.length > 0)
                                    spacing: 12
                                    Label {
                                        font.pixelSize: Math.max(10, theme.textSize - 3)
                                        color: theme.warning
                                        text: qsTr("%1 older folder(s) skipped").arg(modelData.older_folders ? modelData.older_folders.length : 0)
                                    }
                                    CheckBox {
                                        text: qsTr("Copy saves & move older to Trash")
                                        font.pixelSize: Math.max(10, theme.textSize - 3)
                                        checked: Boolean(modelData.removeOldFolders)
                                        onToggled: backend.setScanItemOption("add", index, "removeOldFolders", checked)
                                    }
                                    Item { Layout.fillWidth: true }
                                }
                                }
                            }
                        }
                    }

                    // --- Removed Games ---
                    ColumnLayout {
                        Layout.fillWidth: true
                        visible: root.removedItems.length > 0
                        spacing: 5
                        Label {
                            text: qsTr("Removed Games (%1)").arg(root.removedItems.length)
                            font.pixelSize: theme.textSize - 1
                            font.weight: Font.DemiBold
                            color: theme.danger
                        }
                        Repeater {
                            model: root.removedItems
                            Rectangle {
                                required property var modelData
                                required property int index
                                Layout.fillWidth: true
                                implicitHeight: remRow.implicitHeight + 10
                                radius: theme.controlRadius
                                color: Qt.rgba(theme.danger.r, theme.danger.g, theme.danger.b, 0.08)
                                border.width: 1
                                border.color: Qt.rgba(theme.danger.r, theme.danger.g, theme.danger.b, 0.3)
                                RowLayout {
                                    id: remRow
                                    anchors.fill: parent
                                    anchors.margins: 5
                                    spacing: 8
                                    CheckBox {
                                        checked: Boolean(modelData.checked)
                                        onToggled: backend.setScanItemChecked("removed", index, checked)
                                    }
                                    ColumnLayout {
                                        Layout.fillWidth: true
                                        spacing: 1
                                        Label {
                                            Layout.fillWidth: true
                                            text: modelData.name || ""
                                            elide: Text.ElideRight
                                            font.pixelSize: theme.textSize - 1
                                            font.weight: Font.Medium
                                            color: theme.foreground
                                        }
                                        Label {
                                            Layout.fillWidth: true
                                            text: modelData.path || ""
                                            elide: Text.ElideMiddle
                                            font.pixelSize: Math.max(10, theme.textSize - 3)
                                            color: theme.muted
                                        }
                                    }
                                    Rectangle {
                                        implicitWidth: remBadge.implicitWidth + 10
                                        implicitHeight: 20
                                        radius: 10
                                        color: Qt.rgba(theme.danger.r, theme.danger.g, theme.danger.b, 0.16)
                                        Label {
                                            id: remBadge
                                            anchors.centerIn: parent
                                            text: modelData.reason === "missing_executable"
                                                  ? qsTr("Missing executable")
                                                  : qsTr("Folder removed")
                                            font.pixelSize: Math.max(10, theme.textSize - 3)
                                            font.weight: Font.DemiBold
                                            color: theme.danger
                                        }
                                    }
                                }
                            }
                        }
                    }

                    // --- Duplicate Entries ---
                    ColumnLayout {
                        Layout.fillWidth: true
                        visible: root.duplicateItems.length > 0
                        spacing: 5
                        Label {
                            text: qsTr("Duplicate Entries (%1)").arg(root.duplicateItems.length)
                            font.pixelSize: theme.textSize - 1
                            font.weight: Font.DemiBold
                            color: theme.warning
                        }
                        Repeater {
                            model: root.duplicateItems
                            Rectangle {
                                required property var modelData
                                required property int index
                                Layout.fillWidth: true
                                implicitHeight: dupRow.implicitHeight + 10
                                radius: theme.controlRadius
                                color: Qt.rgba(theme.warning.r, theme.warning.g, theme.warning.b, 0.08)
                                border.width: 1
                                border.color: Qt.rgba(theme.warning.r, theme.warning.g, theme.warning.b, 0.3)
                                RowLayout {
                                    id: dupRow
                                    anchors.fill: parent
                                    anchors.margins: 5
                                    spacing: 8
                                    CheckBox {
                                        checked: Boolean(modelData.checked)
                                        onToggled: backend.setScanItemChecked("duplicates", index, checked)
                                    }
                                    ColumnLayout {
                                        Layout.fillWidth: true
                                        spacing: 1
                                        Label {
                                            Layout.fillWidth: true
                                            text: modelData.name || ""
                                            elide: Text.ElideRight
                                            font.pixelSize: theme.textSize - 1
                                            font.weight: Font.Medium
                                            color: theme.foreground
                                        }
                                        Label {
                                            Layout.fillWidth: true
                                            text: qsTr("Duplicate of %1").arg(modelData.kept_name || modelData.kept_gid || "")
                                            elide: Text.ElideRight
                                            font.pixelSize: Math.max(10, theme.textSize - 3)
                                            color: theme.warning
                                        }
                                    }
                                }
                            }
                        }
                    }

                    Label {
                        Layout.fillWidth: true
                        visible: root.alreadyCount > 0 || root.skippedFolders.length > 0
                        wrapMode: Text.Wrap
                        font.pixelSize: Math.max(10, theme.textSize - 3)
                        color: theme.muted
                        text: {
                            const parts = []
                            if (root.alreadyCount > 0)
                                parts.push(qsTr("%1 already in library").arg(root.alreadyCount))
                            if (root.skippedFolders.length > 0)
                                parts.push(qsTr("%1 folder(s) skipped").arg(root.skippedFolders.length))
                            return parts.join(" · ")
                        }
                    }
                }
            }

            // Default toggles for newly added games
            RowLayout {
                Layout.fillWidth: true
                visible: root.resolvedItems.length > 0
                spacing: 16
                RowLayout {
                    spacing: 8
                    Label { text: qsTr("Shaders"); font.pixelSize: theme.textSize - 1; color: theme.foreground }
                    AppSwitch {
                        label: qsTr("Shaders")
                        checked: root.scan.shaders === "1"
                        onToggled: function(val) { backend.setScanOption("shaders", val ? "1" : "0") }
                    }
                }
                RowLayout {
                    spacing: 8
                    Label { text: qsTr("Upscale"); font.pixelSize: theme.textSize - 1; color: theme.foreground }
                    AppSwitch {
                        label: qsTr("Upscale")
                        checked: root.scan.upscale === "1"
                        onToggled: function(val) { backend.setScanOption("upscale", val ? "1" : "0") }
                    }
                }
                Item { Layout.fillWidth: true }
            }

            Label {
                Layout.fillWidth: true
                visible: Boolean(root.scan.error)
                wrapMode: Text.Wrap
                text: root.scan.error || ""
                font.pixelSize: theme.textSize - 1
                color: theme.danger
            }

            Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.borderSubtle }

            RowLayout {
                Layout.fillWidth: true
                spacing: 6
                AppButton {
                    visible: root.pendingCount > 0
                    text: qsTr("Back")
                    onClicked: backend.previousScanCandidate()
                }
                AppButton {
                    ghost: true
                    text: qsTr("Choose Another…")
                    onClicked: backend.browseScanFolder()
                }
                Item { Layout.fillWidth: true }
                AppButton {
                    text: qsTr("Cancel")
                    onClicked: root.close()
                }
                AppButton {
                    objectName: "scanApplyButton"
                    primary: true
                    enabled: root.checkedTotal > 0 && !root.scanBusy
                    text: root.scanBusy
                          ? qsTr("Applying…")
                          : (root.checkedTotal > 0
                             ? qsTr("Apply (%1)").arg(root.checkedTotal)
                             : qsTr("Apply"))
                    onClicked: backend.submitFolderScan()
                }
            }
        }

        // =================================================================
        // PHASE 4: EMPTY / ERROR
        // =================================================================
        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.phase === "empty" || root.phase === "error"
            spacing: 12

            Item { Layout.fillHeight: true }

            AppIcon {
                Layout.alignment: Qt.AlignHCenter
                name: root.phase === "error" ? "alert" : "check"
                size: 28
                color: root.phase === "error" ? theme.danger : theme.success
            }

            Label {
                Layout.alignment: Qt.AlignHCenter
                text: root.phase === "error"
                      ? qsTr("Scan Failed")
                      : (root.alreadyCount > 0 ? qsTr("Library is up to date.") : qsTr("No games found in this folder."))
                font.pixelSize: theme.textSize + 2
                font.weight: Font.DemiBold
                color: theme.foreground
            }

            Label {
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.Wrap
                text: root.phase === "error"
                      ? (root.scan.error || "")
                      : (root.alreadyCount > 0
                         ? qsTr("%1 game(s) already in your library.").arg(root.alreadyCount)
                         : (root.scan.parent || ""))
                font.pixelSize: theme.textSize - 2
                color: theme.muted
            }

            Item { Layout.fillHeight: true }

            RowLayout {
                Layout.fillWidth: true
                spacing: 6
                AppButton {
                    ghost: true
                    text: qsTr("Choose Another…")
                    onClicked: backend.browseScanFolder()
                }
                Item { Layout.fillWidth: true }
                AppButton {
                    primary: true
                    text: qsTr("Close")
                    onClicked: root.close()
                }
            }
        }
    }
}

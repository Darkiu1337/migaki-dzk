import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts

Dialog {
id: addDialog
    property bool rightToLeft: false
    function revealInFlickable(flick, item) {
        if (!flick || !item) return
        const pos = item.mapToItem(flick.contentItem, 0, 0)
        const top = pos.y
        const bottom = top + item.height
        if (top < flick.contentY)
            flick.contentY = Math.max(0, top - 12)
        else if (bottom > flick.contentY + flick.height)
            flick.contentY = Math.max(0, Math.min(flick.contentHeight - flick.height, bottom - flick.height + 12))
    }
    signal openFolderScanRequested()
objectName: "addDialog"
width: Math.min(560, (Overlay.overlay ? Overlay.overlay.width : 700) - 40)
anchors.centerIn: Overlay.overlay
modal: true
focus: true
padding: 22
readonly property real maxContentHeight: Math.max(120, (Overlay.overlay ? Overlay.overlay.height : 500) - 24 - topPadding - bottomPadding - addHeader.implicitHeight - 10)
implicitWidth: width
implicitHeight: addHeader.implicitHeight + 10 + addFlick.height + topPadding + bottomPadding
height: implicitHeight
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

onOpened: pathField.forceActiveFocus()

Label {
    id: addHeader
    objectName: "addHeader"
    anchors.left: parent.left
    anchors.right: parent.right
    text: qsTr("Add Game")
    font.pixelSize: theme.textSize + 4
    font.weight: Font.DemiBold
    color: theme.foreground
}

Flickable {
    id: addFlick
    objectName: "addFlick"
    anchors.top: addHeader.bottom
    anchors.topMargin: 10
    width: addDialog.availableWidth
    implicitWidth: width
    height: Math.min(addCol.implicitHeight, addDialog.maxContentHeight)
    implicitHeight: height
    contentWidth: width
    contentHeight: addCol.implicitHeight
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    ScrollBar.vertical: AppScrollBar { id: addSb }
    Connections {
        target: addFlick.Window.window
        function onActiveFocusItemChanged() {
            if (addDialog.opened)
                addDialog.revealInFlickable(addFlick, target.activeFocusItem)
        }
    }
    ColumnLayout {
        id: addCol
        width: Math.max(0, parent.width - addSb.gutter)
        spacing: 14
        LayoutMirroring.enabled: addDialog.rightToLeft
        LayoutMirroring.childrenInherit: true

    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        AppTextField {
            id: pathField
            objectName: "addPathField"
            Layout.fillWidth: true
            implicitHeight: 36
            enabled: !Boolean(backend.addDraft.catalog_only)
            font.pixelSize: theme.textSize - 1
            placeholderText: Boolean(backend.addDraft.catalog_only)
                             ? qsTr("No local folder (catalog only)")
                             : qsTr("Path to .exe, .sh, or game folder")
            text: backend.addDraft.path || ""
            onEditingFinished: backend.inspectAddPath(text)
            onTextEdited: backend.setAddDraftField("path", text)
        }
        AppButton {
            text: qsTr("File…")
            enabled: !Boolean(backend.addDraft.catalog_only)
            onClicked: backend.browseAddFile()
        }
        AppButton {
            text: qsTr("Folder…")
            enabled: !Boolean(backend.addDraft.catalog_only)
            onClicked: backend.browseAddFolder()
        }
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        Label {
            text: qsTr("Add to catalog only (no local folder)")
            font.pixelSize: theme.textSize - 1
            color: theme.foreground
        }
        AppSwitch {
            objectName: "addCatalogOnlySwitch"
            label: qsTr("Add to catalog only (no local folder)")
            checked: Boolean(backend.addDraft.catalog_only)
            onToggled: function(val) { backend.setAddDraftField("catalog_only", val) }
        }
        Item { Layout.fillWidth: true }
    }

    Rectangle {
        Layout.fillWidth: true
        visible: Boolean(backend.addDraft.detail)
        implicitHeight: detRow.implicitHeight + 12
        radius: theme.controlRadius
        color: Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.12)
        border.width: 1
        border.color: Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.35)

        RowLayout {
            id: detRow
            anchors.fill: parent
            anchors.margins: 6
            spacing: 8
            Label {
                text: qsTr("Detected:")
                font.weight: Font.DemiBold
                font.pixelSize: theme.textSize - 1
                color: theme.accent
            }
            Label {
                Layout.fillWidth: true
                text: backend.addDraft.detail || ""
                elide: Text.ElideRight
                font.pixelSize: theme.textSize - 1
                color: theme.foreground
            }
        }
    }

    Rectangle {
        id: addUpgradeCard
        objectName: "addUpgradeCard"
        Layout.fillWidth: true
        visible: !Boolean(backend.addDraft.catalog_only)
                 && Boolean(backend.addDraft.upgrade_match && backend.addDraft.upgrade_match.matched)
        implicitHeight: addUpgradeCol.implicitHeight + 16
        radius: theme.controlRadius
        color: Qt.rgba(theme.success.r, theme.success.g, theme.success.b, 0.10)
        border.width: 1
        border.color: Qt.rgba(theme.success.r, theme.success.g, theme.success.b, 0.40)

        ColumnLayout {
            id: addUpgradeCol
            anchors.fill: parent
            anchors.margins: 8
            spacing: 6
            readonly property var upMatch: backend.addDraft.upgrade_match || ({})
            readonly property var upSaves: upMatch.saves || ({})
            readonly property int saveCount: Number(upSaves.total_files || 0)

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Label {
                    Layout.fillWidth: true
                    elide: Text.ElideRight
                    font.weight: Font.DemiBold
                    font.pixelSize: theme.textSize - 1
                    color: theme.success
                    text: {
                        const name = addUpgradeCol.upMatch.existing_name || ""
                        const ov = addUpgradeCol.upMatch.old_version || (addUpgradeCol.upMatch.existing_archived ? qsTr("Archived") : "")
                        const nv = addUpgradeCol.upMatch.new_version || ""
                        if (ov && nv)
                            return qsTr("Existing game detected: %1 (%2 → %3)").arg(name).arg(ov).arg(nv)
                        if (nv)
                            return qsTr("Existing game detected: %1 (%2)").arg(name).arg(nv)
                        return qsTr("Existing game detected: %1").arg(name)
                    }
                }
            }

            CheckBox {
                objectName: "addApplyUpgradeCheck"
                Layout.fillWidth: true
                text: qsTr("Update existing entry instead of adding a duplicate")
                font.pixelSize: theme.textSize - 2
                checked: Boolean(backend.addDraft.apply_upgrade)
                onToggled: backend.setAddDraftField("apply_upgrade", checked)
            }

            ColumnLayout {
                Layout.fillWidth: true
                Layout.leftMargin: 24
                visible: Boolean(backend.addDraft.apply_upgrade) && Boolean(addUpgradeCol.upMatch.old_folder_exists)
                spacing: 4

                Label {
                    Layout.fillWidth: true
                    elide: Text.ElideMiddle
                    font.pixelSize: Math.max(10, theme.textSize - 3)
                    color: theme.muted
                    text: qsTr("Old folder: %1").arg(addUpgradeCol.upMatch.old_folder || "")
                }
                CheckBox {
                    objectName: "addMigrateSavesCheck"
                    visible: addUpgradeCol.saveCount > 0
                    Layout.fillWidth: true
                    text: qsTr("Copy %1 save file(s) to new version (%2)")
                              .arg(addUpgradeCol.saveCount)
                              .arg(addUpgradeCol.upSaves.summary || "")
                    font.pixelSize: theme.textSize - 2
                    checked: Boolean(backend.addDraft.migrate_saves)
                    onToggled: backend.setAddDraftField("migrate_saves", checked)
                }
                CheckBox {
                    objectName: "addRemoveOldCheck"
                    Layout.fillWidth: true
                    text: qsTr("Move old version folder to Trash")
                    font.pixelSize: theme.textSize - 2
                    checked: Boolean(backend.addDraft.remove_old_folder)
                    onToggled: backend.setAddDraftField("remove_old_folder", checked)
                }
            }
        }
    }

    RowLayout {
        Layout.fillWidth: true
        visible: Boolean(backend.addDraft.candidates && backend.addDraft.candidates.length > 1)
        spacing: 12
        Label {
            text: qsTr("Launch Target")
            font.pixelSize: theme.textSize - 1
            color: theme.muted
        }
        AppComboBox {
            Layout.fillWidth: true
            implicitHeight: 36
            fontSize: theme.textSize - 1
            accessibleLabel: qsTr("Launch Target")
            model: backend.addDraft.candidates || []
            textRole: "label"
            currentIndex: {
                const cands = backend.addDraft.candidates || []
                const curPath = backend.addDraft.path || ""
                const curRunner = backend.addDraft.runner || ""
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
                const cands = backend.addDraft.candidates || []
                if (idx >= 0 && idx < cands.length)
                    backend.selectAddCandidate(cands[idx].path, cands[idx].runner)
            }
        }
    }

    AppTextField {
        id: nameField
        Layout.fillWidth: true
        implicitHeight: 36
        font.pixelSize: theme.textSize - 1
        placeholderText: qsTr("Game name")
        text: backend.addDraft.name || ""
        onTextEdited: backend.setAddDraftField("name", text)
        onAccepted: backend.submitAddGame()
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: 12
        Label { text: qsTr("Runner"); font.pixelSize: theme.textSize - 1; color: theme.muted }
        AppComboBox {
            Layout.fillWidth: true
            implicitHeight: 36
            fontSize: theme.textSize - 1
            accessibleLabel: qsTr("Runner")
            model: [
                { value: "proton", label: qsTr("Proton (Windows)") },
                { value: "rpgmaker", label: qsTr("RPG Maker (MV/MZ)") },
                { value: "native", label: qsTr("Native (Linux)") }
            ]
            textRole: "label"
            currentIndex: {
                const r = backend.addDraft.runner || "proton"
                return r === "rpgmaker" ? 1 : (r === "native" ? 2 : 0)
            }
            onActivated: function(idx) {
                const vals = ["proton", "rpgmaker", "native"]
                backend.setAddDraftField("runner", vals[idx])
            }
        }
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: 16
        RowLayout {
            spacing: 8
            Label { text: qsTr("Shaders"); font.pixelSize: theme.textSize; color: theme.foreground }
            AppSwitch {
                label: qsTr("Shaders")
                checked: backend.addDraft.shaders === "1"
                onToggled: function(val) { backend.setAddDraftField("shaders", val ? "1" : "0") }
            }
        }
        RowLayout {
            spacing: 8
            Label { text: qsTr("Upscale"); font.pixelSize: theme.textSize; color: theme.foreground }
            AppSwitch {
                label: qsTr("Upscale")
                checked: backend.addDraft.upscale === "1"
                onToggled: function(val) { backend.setAddDraftField("upscale", val ? "1" : "0") }
            }
        }
        Item { Layout.fillWidth: true }
    }

    Label {
        Layout.fillWidth: true
        visible: Boolean(backend.addDraft.error)
        text: backend.addDraft.error || ""
        wrapMode: Text.Wrap
        color: theme.danger
        font.pixelSize: theme.textSize - 1
    }

    RowLayout {
        Layout.fillWidth: true
        Layout.topMargin: 4
        spacing: 8
        AppButton {
            ghost: true
            iconName: "folder"
            text: qsTr("Scan Parent Folder…")
            onClicked: {
                addDialog.close()
                addDialog.openFolderScanRequested()
            }
        }
        Item { Layout.fillWidth: true }
        AppButton {
            text: qsTr("Cancel")
            onClicked: addDialog.close()
        }
        AppButton {
            objectName: "addSubmitButton"
            primary: true
            enabled: !backend.addBusy
            text: backend.addBusy
                  ? qsTr("Updating…")
                  : (Boolean(backend.addDraft.apply_upgrade) && !Boolean(backend.addDraft.catalog_only)
                     ? qsTr("Update Game")
                     : qsTr("Add to Library"))
            onClicked: backend.submitAddGame()
        }
    }
    }
}
}

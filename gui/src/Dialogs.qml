import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts
import QtQuick.Window

// Fast, sleek modal dialogs with dark-indigo scrim, elevated surface card,
// subtle signature top accent line, and non-overlapping AppComboBox dropdowns.
Item {
    id: dialogs

    required property bool rightToLeft
    property var addDialog: null
    property var folderScanDialog: null
    property var settingsDialog: null
    property var doctorDialog: null
    property var promptDialog: null
    property var deleteDialog: null
    property var archiveDialog: null
    property var helpDialog: null
    property var unrenDialog: null
    property var rpgLiveEditorDialog: null
    property var rpgDecrypterDialog: null
    property var catalogSearchDialog: null
    property var updateGameDialog: null
    property var prefixToolsDialog: null
    property var batchEditDialog: null
    property var actionConfirmDialog: null
    property string confirmTitle: ""
    property string confirmBody: ""
    property string confirmActionLabel: ""
    property bool confirmDanger: false
    property var confirmCallback: null
    property var importConfirmDialog: null
    property bool exportIncludeCovers: false

    readonly property bool anyOpen: Boolean(addDialog && addDialog.visible)
                                    || Boolean(folderScanDialog && folderScanDialog.visible)
                                    || Boolean(settingsDialog && settingsDialog.visible)
                                    || Boolean(doctorDialog && doctorDialog.visible)
                                    || Boolean(helpDialog && helpDialog.visible)
                                    || Boolean(promptDialog && promptDialog.visible)
                                    || Boolean(deleteDialog && deleteDialog.visible)
                                    || Boolean(archiveDialog && archiveDialog.visible)
                                    || Boolean(unrenDialog && unrenDialog.visible)
                                    || Boolean(rpgLiveEditorDialog && rpgLiveEditorDialog.visible)
                                    || Boolean(rpgDecrypterDialog && rpgDecrypterDialog.visible)
                                    || Boolean(catalogSearchDialog && catalogSearchDialog.visible)
                                    || Boolean(updateGameDialog && updateGameDialog.visible)
                                    || Boolean(prefixToolsDialog && prefixToolsDialog.visible)
                                    || Boolean(batchEditDialog && batchEditDialog.visible)
                                    || Boolean(actionConfirmDialog && actionConfirmDialog.visible)
                                    || Boolean(importConfirmDialog && importConfirmDialog.visible)

    function ensureInlineDialog(propName, comp) {
        if (!dialogs[propName])
            dialogs[propName] = comp.createObject(dialogs)
        return dialogs[propName]
    }

    function ensureDialog(propName, comp) {
        if (!dialogs[propName]) {
            dialogs[propName] = comp.createObject(dialogs, {
                rightToLeft: Qt.binding(function() { return dialogs.rightToLeft })
            })
        }
        return dialogs[propName]
    }

    function revealInFlickable(flick, item) {
        if (!flick || !item)
            return
        const p = item.mapToItem(flick.contentItem, 0, 0)
        const margin = 12
        if (p.y < flick.contentY) {
            flick.contentY = Math.max(0, p.y - margin)
        } else if (p.y + item.height > flick.contentY + flick.height) {
            const maxY = Math.max(0, flick.contentHeight - flick.height)
            flick.contentY = Math.min(maxY, p.y + item.height - flick.height + margin)
        }
    }

    function openAdd() {
        backend.resetAddDraft()
        const d = ensureInlineDialog("addDialog", addComponent)
        if (d) d.open()
    }
    function openFolderScan() {
        backend.browseScanFolder()
    }
    function showFolderScan() {
        const d = ensureDialog("folderScanDialog", folderScanComponent)
        if (d) d.open()
    }
    function openSettings() {
        backend.refreshProviderAuthStatus()
        const d = ensureInlineDialog("settingsDialog", settingsComponent)
        if (d) d.open()
    }
    function openCatalogSearch(initialQuery) {
        const d = ensureDialog("catalogSearchDialog", catalogSearchComponent)
        if (d) d.openWithQuery(initialQuery || "")
    }
    function openUpdateGame() {
        const d = ensureDialog("updateGameDialog", updateGameComponent)
        if (d) d.openForSelected()
    }
    function openDoctor() {
        const d = ensureInlineDialog("doctorDialog", doctorComponent)
        if (d) d.open()
        backend.runDoctor(false)
    }
    function toggleHelp() {
        const d = ensureInlineDialog("helpDialog", helpComponent)
        if (!d) return
        d.visible ? d.close() : d.open()
    }
    function openDeleteConfirm() {
        const d = ensureInlineDialog("deleteDialog", deleteComponent)
        if (d) d.open()
    }
    function openArchiveConfirm() {
        const d = ensureInlineDialog("archiveDialog", archiveComponent)
        if (d) d.open()
    }
    function openUnren() {
        const d = ensureDialog("unrenDialog", unrenComponent)
        if (d) d.open()
    }
    function openLiveEditor() {
        const d = ensureDialog("rpgLiveEditorDialog", liveEditorComponent)
        if (d) d.open()
    }
    function openDecrypter() {
        const d = ensureDialog("rpgDecrypterDialog", decrypterComponent)
        if (d) d.open()
    }
    function openPrefixTools() {
        const d = ensureDialog("prefixToolsDialog", prefixToolsComponent)
        if (d) d.open()
    }
    function openBatchEdit() {
        const d = ensureDialog("batchEditDialog", batchEditComponent)
        if (d) d.open()
    }
    function openConfirmAction(title, body, actionLabel, danger, callback) {
        confirmTitle = title
        confirmBody = body
        confirmActionLabel = actionLabel
        confirmDanger = Boolean(danger)
        confirmCallback = callback
        const d = ensureInlineDialog("actionConfirmDialog", actionConfirmComponent)
        if (d) d.open()
    }
    function closeActive() {
        if (actionConfirmDialog && actionConfirmDialog.visible) { actionConfirmDialog.close(); return }
        if (importConfirmDialog && importConfirmDialog.visible) {
            if (!backend.portableBusy) {
                backend.clearImportPreview()
                importConfirmDialog.close()
            }
            return
        }
        if (batchEditDialog && batchEditDialog.visible) { batchEditDialog.close(); return }
        if (prefixToolsDialog && prefixToolsDialog.visible) {
            if (!prefixToolsDialog.busy)
                prefixToolsDialog.close()
            return
        }
        if (promptDialog && promptDialog.visible) { promptDialog.close(); return }
        if (updateGameDialog && updateGameDialog.visible) { updateGameDialog.close(); return }
        if (catalogSearchDialog && catalogSearchDialog.visible) { catalogSearchDialog.close(); return }
        if (deleteDialog && deleteDialog.visible) { deleteDialog.close(); return }
        if (archiveDialog && archiveDialog.visible) { archiveDialog.close(); return }
        if (rpgLiveEditorDialog && rpgLiveEditorDialog.visible) { rpgLiveEditorDialog.close(); return }
        if (rpgDecrypterDialog && rpgDecrypterDialog.visible) { rpgDecrypterDialog.close(); return }
        if (unrenDialog && unrenDialog.visible) { unrenDialog.close(); return }
        if (doctorDialog && doctorDialog.visible) { doctorDialog.close(); return }
        if (settingsDialog && settingsDialog.visible) { settingsDialog.close(); return }
        if (folderScanDialog && folderScanDialog.visible) { folderScanDialog.close(); return }
        if (addDialog && addDialog.visible) { addDialog.close(); return }
        if (helpDialog && helpDialog.visible) { helpDialog.close(); return }
    }

    Connections {
        target: backend
        function onFolderScanOpened() {
            dialogs.showFolderScan()
        }
        function onAddCompleted() {
            if (dialogs.addDialog && dialogs.addDialog.opened)
                dialogs.addDialog.close()
        }
        function onPromptChanged() {
            if (backend.activePrompt && backend.activePrompt.title) {
                const d = dialogs.ensureInlineDialog("promptDialog", promptComponent)
                if (d) d.open()
            } else if (dialogs.promptDialog && dialogs.promptDialog.opened) {
                dialogs.promptDialog.close()
            }
        }
        function onPortableChanged() {
            if (backend.importPreview && backend.importPreview.ok) {
                const d = dialogs.ensureInlineDialog("importConfirmDialog", importConfirmComponent)
                if (d && !d.visible) d.open()
            } else if (dialogs.importConfirmDialog && dialogs.importConfirmDialog.visible) {
                dialogs.importConfirmDialog.close()
            }
        }
    }

    // --- Add Game ---
    Component {
        id: addComponent
        AddGameDialog {
            rightToLeft: dialogs.rightToLeft
            onOpenFolderScanRequested: dialogs.openFolderScan()
        }
    }

    // --- Settings ---
    Component {
        id: settingsComponent
        SettingsDialog {
            rightToLeft: dialogs.rightToLeft
            exportIncludeCovers: dialogs.exportIncludeCovers
            onExportIncludeCoversChanged: dialogs.exportIncludeCovers = exportIncludeCovers
        }
    }

    // --- System Doctor ---
    Component {
        id: doctorComponent
        DoctorDialog {
            rightToLeft: dialogs.rightToLeft
        }
    }

    // --- Runtime Confirmation Prompt ---
    Component {
        id: promptComponent
        Dialog {
        id: promptDialog
        objectName: "promptDialog"
        width: Math.min(460, (Overlay.overlay ? Overlay.overlay.width : 700) - 40)
        anchors.centerIn: Overlay.overlay
        modal: true
        focus: true
        padding: 22
        implicitHeight: promptCol.implicitHeight + topPadding + bottomPadding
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
        onOpened: Qt.callLater(function() {
            for (let i = 0; i < promptButtons.count; ++i) {
                const item = promptButtons.itemAt(i)
                if (item) { item.forceActiveFocus(); break }
            }
        })
        onRejected: backend.resolvePrompt(-1)

        ColumnLayout {
            id: promptCol
            width: promptDialog.availableWidth
            spacing: 14
            LayoutMirroring.enabled: dialogs.rightToLeft
            LayoutMirroring.childrenInherit: true

            Label {
                text: backend.activePrompt.title || ""
                font.pixelSize: theme.textSize + 3
                font.weight: Font.DemiBold
                color: theme.foreground
            }

            Label {
                Layout.fillWidth: true
                text: backend.activePrompt.text || ""
                wrapMode: Text.Wrap
                font.pixelSize: theme.textSize
                color: theme.foreground
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 6
                Item { Layout.fillWidth: true }
                Repeater {
                    id: promptButtons
                    model: backend.activePrompt.buttons || []
                    AppButton {
                        required property string modelData
                        required property int index
                        primary: index === 0
                        text: modelData
                        onClicked: backend.resolvePrompt(index)
                    }
                }
            }
        }
        }
    }

    // --- Delete Confirmation ---
    Component {
        id: deleteComponent
        Dialog {
        id: deleteDialog
        objectName: "deleteDialog"
        readonly property bool curArchived: Boolean(backend.selectedGame.catalog && backend.selectedGame.catalog.archived === "1")
        readonly property bool hasFiles: Boolean(backend.selectedGame.hasLocalFolder)
        readonly property string folderPath: backend.selectedGame.gameFolder || ""
        readonly property bool isThisRunning: backend.running && backend.runningGid === backend.selectedGid
        width: Math.min(480, (Overlay.overlay ? Overlay.overlay.width : 700) - 40)
        anchors.centerIn: Overlay.overlay
        modal: true
        focus: true
        padding: 22
        implicitHeight: deleteCol.implicitHeight + topPadding + bottomPadding
        height: implicitHeight
        Material.roundedScale: theme.panelRadius
        Overlay.modal: Rectangle { color: theme.scrim }
        enter: Transition { NumberAnimation { property: "opacity"; from: 0.0; to: 1.0; duration: 80; easing.type: Easing.OutCubic } }
        exit: Transition { NumberAnimation { property: "opacity"; from: 1.0; to: 0.0; duration: 55 } }
        background: Rectangle {
            color: theme.surface
            border.width: 1
            border.color: Qt.rgba(theme.danger.r, theme.danger.g, theme.danger.b, 0.6)
            radius: theme.panelRadius
            clip: true
        }
        onOpened: Qt.callLater(function() { deleteCancelButton.forceActiveFocus() })

        ColumnLayout {
            id: deleteCol
            width: deleteDialog.availableWidth
            spacing: 14
            LayoutMirroring.enabled: dialogs.rightToLeft
            LayoutMirroring.childrenInherit: true

            Label {
                text: qsTr("Remove Game")
                font.pixelSize: theme.textSize + 3
                font.weight: Font.DemiBold
                color: theme.foreground
            }

            Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                font.pixelSize: theme.textSize
                text: deleteDialog.visible
                      ? (deleteDialog.curArchived
                         ? qsTr("Permanently remove \"%1\" from your library? This cannot be undone.")
                               .arg(backend.selectedGame.name || "")
                         : qsTr("Remove \"%1\" from your installed games? It will be moved to your Archive.")
                               .arg(backend.selectedGame.name || ""))
                      : ""
                color: theme.foreground
            }

            Rectangle {
                visible: deleteDialog.hasFiles && deleteDialog.folderPath.length > 0
                Layout.fillWidth: true
                implicitHeight: deleteFolderLbl.implicitHeight + 12
                radius: theme.controlRadius
                color: theme.surfaceRecessed
                border.width: 1
                border.color: theme.borderSubtle

                Label {
                    id: deleteFolderLbl
                    anchors.fill: parent
                    anchors.margins: 6
                    elide: Text.ElideMiddle
                    font.family: theme.monoFont
                    font.pixelSize: theme.textSize - 2
                    color: theme.textSecondary
                    text: deleteDialog.folderPath
                }
            }

            Flow {
                Layout.fillWidth: true
                layoutDirection: Qt.RightToLeft
                spacing: 6

                AppButton {
                    objectName: "deleteWithFilesButton"
                    visible: deleteDialog.hasFiles
                    enabled: !deleteDialog.isThisRunning
                    danger: true
                    iconName: "trash"
                    text: qsTr("Remove & Trash Files")
                    tooltip: deleteDialog.isThisRunning
                             ? qsTr("Stop the running game before removing its files.")
                             : ""
                    onClicked: {
                        if (deleteDialog.curArchived)
                            backend.trashAndRemoveSelectedGame()
                        else
                            backend.trashAndArchiveSelectedGame()
                        deleteDialog.close()
                    }
                }
                AppButton {
                    objectName: "deleteConfirmButton"
                    danger: deleteDialog.curArchived
                    text: deleteDialog.curArchived ? qsTr("Remove Permanently") : qsTr("Remove")
                    onClicked: {
                        if (deleteDialog.curArchived) {
                            if (backend.removeSelectedGame())
                                deleteDialog.close()
                        } else {
                            if (backend.archiveSelectedGame(true, false))
                                deleteDialog.close()
                        }
                    }
                }
                AppButton {
                    id: deleteCancelButton
                    objectName: "deleteCancelButton"
                    text: qsTr("Cancel")
                    onClicked: deleteDialog.close()
                }
            }
        }
        }
    }

    // --- Archive Confirmation ---
    Component {
        id: archiveComponent
        Dialog {
        id: archiveDialog
        objectName: "archiveDialog"
        readonly property string folderPath: backend.selectedGame.gameFolder || ""
        readonly property bool isThisRunning: backend.running && backend.runningGid === backend.selectedGid
        width: Math.min(480, (Overlay.overlay ? Overlay.overlay.width : 700) - 40)
        anchors.centerIn: Overlay.overlay
        modal: true
        focus: true
        padding: 22
        implicitHeight: archiveCol.implicitHeight + topPadding + bottomPadding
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
        onOpened: Qt.callLater(function() { archiveCancelButton.forceActiveFocus() })

        ColumnLayout {
            id: archiveCol
            width: archiveDialog.availableWidth
            spacing: 14
            LayoutMirroring.enabled: dialogs.rightToLeft
            LayoutMirroring.childrenInherit: true

            Label {
                text: qsTr("Archive Game")
                font.pixelSize: theme.textSize + 3
                font.weight: Font.DemiBold
                color: theme.foreground
            }

            Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                font.pixelSize: theme.textSize
                text: archiveDialog.visible
                      ? qsTr("Move \"%1\" to your Archive? Your catalog notes, ratings, and sources will be preserved. Do you also want to move the game files to Trash?")
                            .arg(backend.selectedGame.name || "")
                      : ""
                color: theme.foreground
            }

            Rectangle {
                visible: archiveDialog.folderPath.length > 0
                Layout.fillWidth: true
                implicitHeight: archiveFolderLbl.implicitHeight + 12
                radius: theme.controlRadius
                color: theme.surfaceRecessed
                border.width: 1
                border.color: theme.borderSubtle

                Label {
                    id: archiveFolderLbl
                    anchors.fill: parent
                    anchors.margins: 6
                    elide: Text.ElideMiddle
                    font.family: theme.monoFont
                    font.pixelSize: theme.textSize - 2
                    color: theme.textSecondary
                    text: archiveDialog.folderPath
                }
            }

            Flow {
                Layout.fillWidth: true
                layoutDirection: Qt.RightToLeft
                spacing: 6

                AppButton {
                    objectName: "archiveTrashFilesButton"
                    enabled: !archiveDialog.isThisRunning
                    danger: true
                    iconName: "trash"
                    text: qsTr("Archive & Trash Files")
                    tooltip: archiveDialog.isThisRunning
                             ? qsTr("Stop the running game before removing its files.")
                             : ""
                    onClicked: {
                        backend.trashAndArchiveSelectedGame()
                        archiveDialog.close()
                    }
                }
                AppButton {
                    objectName: "archiveKeepFilesButton"
                    text: qsTr("Keep Files")
                    onClicked: {
                        if (backend.archiveSelectedGame(true, false))
                            archiveDialog.close()
                    }
                }
                AppButton {
                    id: archiveCancelButton
                    objectName: "archiveCancelButton"
                    text: qsTr("Cancel")
                    onClicked: archiveDialog.close()
                }
            }
        }
        }
    }

    // --- Keyboard Shortcuts Overlay (?) ---
    Component {
        id: helpComponent
        HelpDialog {
            rightToLeft: dialogs.rightToLeft
        }
    }

    Component {
        id: folderScanComponent
        FolderScanDialog {}
    }

    Component {
        id: unrenComponent
        UnRenDialog {}
    }

    Component {
        id: liveEditorComponent
        RpgLiveEditorDialog {}
    }

    Component {
        id: decrypterComponent
        RpgDecrypterDialog {}
    }

    Component {
        id: catalogSearchComponent
        CatalogSearchDialog {}
    }

    Component {
        id: updateGameComponent
        UpdateGameDialog {}
    }

    Component {
        id: prefixToolsComponent
        PrefixToolsDialog {}
    }

    Component {
        id: batchEditComponent
        BatchEditDialog {}
    }

    Component {
        id: actionConfirmComponent
        Dialog {
            id: acDlg
            objectName: "actionConfirmDialog"
            width: Math.min(440, (Overlay.overlay ? Overlay.overlay.width : 680) - 40)
            anchors.centerIn: Overlay.overlay
            modal: true
            focus: true
            padding: 20
            Material.roundedScale: theme.panelRadius
            Overlay.modal: Rectangle { color: theme.scrim }
            background: Rectangle {
                color: theme.surface
                border.width: 1
                border.color: theme.borderStrong
                radius: theme.panelRadius
            }
            ColumnLayout {
                width: acDlg.availableWidth
                spacing: 12
                Label {
                    Layout.fillWidth: true
                    text: dialogs.confirmTitle
                    font.pixelSize: theme.textSize + 2
                    font.weight: Font.DemiBold
                    color: theme.foreground
                }
                Label {
                    Layout.fillWidth: true
                    text: dialogs.confirmBody
                    wrapMode: Text.Wrap
                    font.pixelSize: theme.textSize - 1
                    color: theme.textSecondary
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    Item { Layout.fillWidth: true }
                    AppButton { text: qsTr("Cancel"); onClicked: acDlg.close() }
                    AppButton {
                        primary: !dialogs.confirmDanger
                        danger: dialogs.confirmDanger
                        text: dialogs.confirmActionLabel
                        onClicked: {
                            const cb = dialogs.confirmCallback
                            dialogs.confirmCallback = null
                            acDlg.close()
                            if (typeof cb === "function") cb()
                        }
                    }
                }
            }
        }
    }

    Component {
        id: importConfirmComponent
        Dialog {
            id: icDlg
            objectName: "importConfirmDialog"
            width: Math.min(460, (Overlay.overlay ? Overlay.overlay.width : 680) - 40)
            anchors.centerIn: Overlay.overlay
            modal: true
            focus: true
            closePolicy: backend.portableBusy ? Popup.NoAutoClose : (Popup.CloseOnEscape | Popup.CloseOnPressOutside)
            padding: 20
            Material.roundedScale: theme.panelRadius
            Overlay.modal: Rectangle { color: theme.scrim }
            background: Rectangle {
                color: theme.surface
                border.width: 1
                border.color: theme.borderStrong
                radius: theme.panelRadius
            }
            onRejected: {
                if (!backend.portableBusy)
                    backend.clearImportPreview()
            }
            ColumnLayout {
                width: icDlg.availableWidth
                spacing: 12
                readonly property var prev: backend.importPreview || ({})
                Label {
                    Layout.fillWidth: true
                    text: qsTr("Import Library")
                    font.pixelSize: theme.textSize + 2
                    font.weight: Font.DemiBold
                    color: theme.foreground
                }
                Label {
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    font.pixelSize: theme.textSize - 1
                    color: theme.textSecondary
                    text: qsTr("Preview: %1 new, %2 updated, %3 skipped, %4 cover(s).")
                              .arg(Number(prev.added || 0))
                              .arg(Number(prev.updated || 0))
                              .arg(Number(prev.skipped || 0))
                              .arg(Number(prev.covers_count || 0))
                }
                Label {
                    Layout.fillWidth: true
                    visible: backend.portableBusy
                    font.pixelSize: theme.textSize - 2
                    color: theme.muted
                    text: qsTr("Importing…")
                }
                Flow {
                    Layout.fillWidth: true
                    spacing: 8
                    AppButton {
                        primary: true
                        enabled: !backend.portableBusy
                        text: qsTr("Merge")
                        onClicked: backend.applyImportLibrary("merge")
                    }
                    AppButton {
                        danger: true
                        enabled: !backend.portableBusy
                        text: qsTr("Replace")
                        onClicked: {
                            dialogs.openConfirmAction(
                                qsTr("Replace Library"),
                                qsTr("Replace your entire library with this backup? Games not in the backup will be removed (a .bak backup is kept)."),
                                qsTr("Replace"),
                                true,
                                function() { backend.applyImportLibrary("replace") }
                            )
                        }
                    }
                    AppButton {
                        ghost: true
                        enabled: !backend.portableBusy
                        text: qsTr("Cancel")
                        onClicked: {
                            backend.clearImportPreview()
                            icDlg.close()
                        }
                    }
                }
            }
        }
    }
}

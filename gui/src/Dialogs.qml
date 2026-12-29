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
        Dialog {
        id: addDialog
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
                        dialogs.revealInFlickable(addFlick, target.activeFocusItem)
                }
            }
            ColumnLayout {
                id: addCol
                width: Math.max(0, parent.width - addSb.gutter)
                spacing: 14
                LayoutMirroring.enabled: dialogs.rightToLeft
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
                        dialogs.openFolderScan()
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
    }

    // --- Settings ---
    Component {
        id: settingsComponent
        Dialog {
        id: settingsDialog
        objectName: "settingsDialog"
        width: Math.min(640, (Overlay.overlay ? Overlay.overlay.width : 700) - 32)
        anchors.centerIn: Overlay.overlay
        modal: true
        focus: true
        padding: 18
        readonly property real footerHeight: 12 + 1 + 12 + settingsFooter.implicitHeight
        readonly property real maxDialogHeight: Math.max(320, Math.min(620, (Overlay.overlay ? Overlay.overlay.height : 500) - 64))
        readonly property real maxContentHeight: Math.max(120, maxDialogHeight - topPadding - bottomPadding - settingsHeader.implicitHeight - 10 - footerHeight)
        implicitWidth: width
        implicitHeight: settingsHeader.implicitHeight + 10 + settingsFlick.height + footerHeight + topPadding + bottomPadding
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
        onOpened: Qt.callLater(function() { themeCombo.forceActiveFocus() })

        Label {
            id: settingsHeader
            objectName: "settingsHeader"
            anchors.left: parent.left
            anchors.right: parent.right
            text: qsTr("Settings")
            font.pixelSize: theme.textSize + 4
            font.weight: Font.DemiBold
            color: theme.foreground
        }

        Flickable {
            id: settingsFlick
            objectName: "settingsFlick"
            anchors.top: settingsHeader.bottom
            anchors.topMargin: 10
            width: settingsDialog.availableWidth
            implicitWidth: width
            height: Math.min(settingsCol.implicitHeight, settingsDialog.maxContentHeight)
            implicitHeight: height
            contentWidth: width
            contentHeight: settingsCol.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: AppScrollBar { id: settingsSb }
            Connections {
                target: settingsFlick.Window.window
                function onActiveFocusItemChanged() {
                    if (settingsDialog.opened)
                        dialogs.revealInFlickable(settingsFlick, target.activeFocusItem)
                }
            }
            ColumnLayout {
                id: settingsCol
                width: Math.max(0, parent.width - settingsSb.gutter)
                spacing: 12
                LayoutMirroring.enabled: dialogs.rightToLeft
                LayoutMirroring.childrenInherit: true

            RowLayout {
                Layout.fillWidth: true
                spacing: 12
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    spacing: 6
                    Label {
                        text: qsTr("Theme")
                        font.weight: Font.DemiBold
                        font.pixelSize: theme.textSize - 1
                        color: theme.foreground
                    }
                    AppComboBox {
                        id: themeCombo
                        objectName: "themeCombo"
                        Layout.fillWidth: true
                        implicitHeight: 36
                        fontSize: theme.textSize - 1
                        accessibleLabel: qsTr("Theme")
                        model: [
                            { value: "migaki", label: qsTr("Migaki Crimson") },
                            { value: "omarchy", label: qsTr("Omarchy (System)") }
                        ]
                        textRole: "label"
                        currentIndex: backend.themeMode === "omarchy" ? 1 : 0
                        onActivated: function(idx) {
                            const vals = ["migaki", "omarchy"]
                            backend.setThemeMode(vals[idx])
                        }
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    spacing: 6
                    Label {
                        text: qsTr("Language")
                        font.weight: Font.DemiBold
                        font.pixelSize: theme.textSize - 1
                        color: theme.foreground
                    }
                    AppComboBox {
                        objectName: "languageCombo"
                        Layout.fillWidth: true
                        implicitHeight: 36
                        fontSize: theme.textSize - 1
                        accessibleLabel: qsTr("Language")
                        model: [
                            { value: "en", label: "English" },
                            { value: "pt-BR", label: "Português (Brasil)" }
                        ]
                        textRole: "label"
                        currentIndex: backend.language === "pt-BR" ? 1 : 0
                        onActivated: function(idx) {
                            const vals = ["en", "pt-BR"]
                            backend.setLanguage(vals[idx])
                        }
                    }
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 6
                Label {
                    text: qsTr("Font")
                    font.weight: Font.DemiBold
                    font.pixelSize: theme.textSize - 1
                    color: theme.foreground
                }
                AppComboBox {
                    objectName: "fontCombo"
                    Layout.fillWidth: true
                    implicitHeight: 36
                    fontSize: theme.textSize - 1
                    accessibleLabel: qsTr("Font")
                    model: [qsTr("System default (%1)").arg(theme.systemFont)].concat(theme.availableFonts)
                    currentIndex: {
                        const cur = backend.fontFamily
                        if (!cur)
                            return 0
                        const idx = theme.availableFonts.indexOf(cur)
                        return idx >= 0 ? idx + 1 : 0
                    }
                    onActivated: function(idx) {
                        backend.setFontFamily(idx === 0 ? "" : theme.availableFonts[idx - 1])
                    }
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 6
                Label {
                    text: qsTr("Default Proton Build")
                    font.weight: Font.DemiBold
                    font.pixelSize: theme.textSize - 1
                    color: theme.foreground
                }
                AppComboBox {
                    objectName: "protonCombo"
                    Layout.fillWidth: true
                    implicitHeight: 36
                    fontSize: theme.textSize - 1
                    accessibleLabel: qsTr("Default Proton Build")
                    model: backend.protons
                    textRole: "label"
                    labelForItem: function(item) {
                        void translator.language
                        const lbl = (item && item.label) ? String(item.label) : ""
                        return lbl === "umu-managed (UMU-Proton)" ? qsTr("umu-managed (UMU-Proton)") : lbl
                    }
                    currentIndex: {
                        const cur = (backend.settings && backend.settings.proton) ? backend.settings.proton : ""
                        for (let i = 0; i < backend.protons.length; ++i) {
                            if (backend.protons[i].value === cur)
                                return i
                        }
                        return 0
                    }
                    onActivated: function(idx) {
                        backend.saveSetting("proton", backend.protons[idx].value)
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: 1
                color: theme.border
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 12
                ColumnLayout {
                    spacing: 2
                    Label { text: qsTr("Vulkan GPUs"); font.weight: Font.DemiBold; font.pixelSize: theme.textSize - 1; color: theme.foreground }
                    Label {
                        text: qsTr("%Ln GPU(s) detected", "", Math.max(0, backend.gpus.length - 1))
                        font.pixelSize: theme.textSize - 2
                        color: theme.muted
                    }
                }
                Item { Layout.fillWidth: true }
                AppButton {
                    text: qsTr("Refresh GPUs")
                    onClicked: backend.refreshGpus()
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 2
                Label { text: qsTr("Upscaler"); font.weight: Font.DemiBold; font.pixelSize: theme.textSize - 1; color: theme.foreground }
                Label {
                    text: backend.gamescopeInstalled
                          ? qsTr("Installed")
                          : qsTr("Not installed — run ./install.sh")
                    wrapMode: Text.Wrap
                    Layout.fillWidth: true
                    font.pixelSize: theme.textSize - 2
                    color: backend.gamescopeInstalled ? theme.success : theme.warning
                }
            }

            Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.border }

            Label { text: qsTr("Catalog & Providers"); font.weight: Font.DemiBold; font.pixelSize: theme.textSize - 1; color: theme.foreground }
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 6
                Label {
                    Layout.fillWidth: true
                    text: qsTr("Priority: F95zone → Ryuugames → DLsite → Kimochi")
                    font.pixelSize: theme.textSize - 2
                    color: theme.muted
                }
                Flow {
                    Layout.fillWidth: true
                    spacing: 8
                    CheckBox {
                        objectName: "autoEnrichNewGamesCheck"
                        text: qsTr("Auto-fetch metadata for new games")
                        font.pixelSize: theme.textSize - 2
                        checked: backend.autoEnrichNewGames
                        onToggled: backend.autoEnrichNewGames = checked
                    }
                    CheckBox {
                        objectName: "autoCheckUpdatesCheck"
                        text: qsTr("Check for catalog updates on startup (every 12h)")
                        font.pixelSize: theme.textSize - 2
                        checked: backend.autoCheckUpdates
                        onToggled: backend.autoCheckUpdates = checked
                    }
                    AppButton {
                        compact: true
                        iconName: "sparkles"
                        enabled: !backend.catalogEnrichBusy
                        text: backend.catalogEnrichBusy ? qsTr("Enriching…") : qsTr("Auto-fill Metadata")
                        onClicked: backend.autoEnrichLibrary(false)
                    }
                }
                Label {
                    Layout.fillWidth: true
                    text: backend.f95CookieConfigured
                          ? qsTr("F95zone session cookie saved.")
                          : qsTr("Optional F95zone session cookie for search and full metadata.")
                    wrapMode: Text.Wrap
                    font.pixelSize: theme.textSize - 2
                    color: backend.f95CookieConfigured ? theme.success : theme.muted
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    AppTextField {
                        id: f95CookieField
                        objectName: "f95CookieField"
                        Layout.fillWidth: true
                        implicitHeight: 32
                        echoMode: TextInput.Password
                        accessibleLabel: qsTr("F95zone session cookie")
                        placeholderText: backend.f95CookieConfigured
                                         ? qsTr("Cookie saved — paste new value to replace")
                                         : qsTr("Paste F95zone Cookie header")
                    }
                    AppButton {
                        text: qsTr("Save Cookie")
                        enabled: f95CookieField.text.trim().length > 0
                        onClicked: {
                            backend.saveF95Cookie(f95CookieField.text.trim())
                            f95CookieField.text = ""
                        }
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    AppButton {
                        objectName: "f95TestBtn"
                        enabled: backend.f95CookieConfigured && !backend.f95TestBusy
                        text: backend.f95TestBusy ? qsTr("Testing…") : qsTr("Test Connection")
                        onClicked: backend.testF95Connection()
                    }
                    AppButton {
                        ghost: true
                        enabled: backend.f95CookieConfigured
                        text: qsTr("Clear Cookie")
                        onClicked: {
                            f95CookieField.text = ""
                            backend.clearF95Cookie()
                        }
                    }
                    Label {
                        Layout.fillWidth: true
                        visible: backend.f95TestStatus.length > 0 || backend.f95TestError.length > 0
                        elide: Text.ElideRight
                        text: backend.f95TestError.length > 0 ? backend.f95TestError : backend.f95TestStatus
                        font.pixelSize: theme.textSize - 2
                        color: backend.f95TestError.length > 0 ? theme.danger : theme.success
                    }
                }
            }

            Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.border }

            Label { text: qsTr("Updates & Downloads"); font.weight: Font.DemiBold; font.pixelSize: theme.textSize - 1; color: theme.foreground }
            GridLayout {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                columns: settingsDialog.availableWidth < 460 ? 1 : 2
                columnSpacing: 10
                rowSpacing: 8
                Label { text: qsTr("Default install folder"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                RowLayout {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    spacing: 4
                    AppTextField {
                        objectName: "settingsInstallDirField"
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        implicitHeight: 32
                        accessibleLabel: qsTr("Default install folder")
                        placeholderText: qsTr("Same parent folder as each game")
                        text: backend.settings.install_dir || ""
                        onEditingFinished: {
                            if (!backend.saveSetting("install_dir", text.trim()))
                                text = backend.settings.install_dir || ""
                        }
                    }
                    AppButton { text: qsTr("Browse…"); onClicked: backend.browseSettingDir("install_dir") }
                    AppButton { text: qsTr("Clear"); onClicked: backend.saveSetting("install_dir", "") }
                }
                Label { text: qsTr("Download backend"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                AppComboBox {
                    objectName: "settingsDownloadBackendCombo"
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    implicitHeight: 32
                    fontSize: theme.textSize - 2
                    accessibleLabel: qsTr("Download backend")
                    readonly property var items: [
                        { value: "auto", label: qsTr("Auto (Built-in + Cascade)") },
                        { value: "builtin", label: qsTr("Built-in segmented") },
                        { value: "cascade", label: qsTr("Cascade CLI") }
                    ]
                    model: items
                    textRole: "label"
                    currentIndex: {
                        const cur = backend.settings.download_backend || "auto"
                        for (let i = 0; i < items.length; ++i)
                            if (items[i].value === cur) return i
                        return 0
                    }
                    onActivated: function(idx) {
                        if (idx >= 0 && idx < items.length)
                            backend.saveSetting("download_backend", items[idx].value)
                    }
                }
            }

            Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.border }

            Label { text: qsTr("Runtime paths"); font.weight: Font.DemiBold; font.pixelSize: theme.textSize - 1; color: theme.foreground }
            GridLayout {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                columns: settingsDialog.availableWidth < 460 ? 1 : 2
                columnSpacing: 10
                rowSpacing: 8
                Label { text: qsTr("Shared prefix"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                RowLayout {
                    Layout.fillWidth: true; Layout.minimumWidth: 0; spacing: 4
                    AppTextField {
                        objectName: "settingsPrefixField"
                        Layout.fillWidth: true; Layout.minimumWidth: 0; implicitHeight: 32
                        accessibleLabel: qsTr("Shared prefix")
                        text: backend.settings.prefix || ""
                        onEditingFinished: {
                            if (!backend.saveSetting("prefix", text.trim()))
                                text = backend.settings.prefix || ""
                        }
                    }
                    AppButton { text: qsTr("Browse…"); onClicked: backend.browseSettingDir("prefix") }
                    AppButton { text: qsTr("Clear"); onClicked: backend.saveSetting("prefix", "") }
                }
                Label { text: qsTr("Shader directory"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                RowLayout {
                    Layout.fillWidth: true; Layout.minimumWidth: 0; spacing: 4
                    AppTextField {
                        Layout.fillWidth: true; Layout.minimumWidth: 0; implicitHeight: 32
                        accessibleLabel: qsTr("Shader directory")
                        text: backend.settings.shader_dir || ""
                        onEditingFinished: {
                            if (!backend.saveSetting("shader_dir", text.trim()))
                                text = backend.settings.shader_dir || ""
                        }
                    }
                    AppButton { text: qsTr("Browse…"); onClicked: backend.browseSettingDir("shader_dir") }
                    AppButton { text: qsTr("Clear"); onClicked: backend.saveSetting("shader_dir", "") }
                }
                Label { text: qsTr("Layer directory"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                RowLayout {
                    Layout.fillWidth: true; Layout.minimumWidth: 0; spacing: 4
                    AppTextField {
                        Layout.fillWidth: true; Layout.minimumWidth: 0; implicitHeight: 32
                        accessibleLabel: qsTr("Layer directory")
                        text: backend.settings.layer_dir || ""
                        onEditingFinished: {
                            if (!backend.saveSetting("layer_dir", text.trim()))
                                text = backend.settings.layer_dir || ""
                        }
                    }
                    AppButton { text: qsTr("Browse…"); onClicked: backend.browseSettingDir("layer_dir") }
                    AppButton { text: qsTr("Clear"); onClicked: backend.saveSetting("layer_dir", "") }
                }
            }
            Label {
                Layout.fillWidth: true
                text: qsTr("Applies on next launch.")
                font.pixelSize: Math.max(10, theme.textSize - 3)
                color: theme.muted
            }
            Rectangle {
                objectName: "corruptStoresBanner"
                Layout.fillWidth: true
                visible: backend.corruptStores.length > 0
                implicitHeight: corruptLbl.implicitHeight + 16
                radius: theme.controlRadius
                color: Qt.rgba(theme.danger.r, theme.danger.g, theme.danger.b, 0.12)
                border.width: 1
                border.color: Qt.rgba(theme.danger.r, theme.danger.g, theme.danger.b, 0.45)
                Label {
                    id: corruptLbl
                    anchors.fill: parent
                    anchors.margins: 8
                    wrapMode: Text.Wrap
                    text: qsTr("Corrupt files: %1. Restore a backup before saving.").arg(backend.corruptStores.join(", "))
                    font.pixelSize: theme.textSize - 2
                    color: theme.foreground
                }
            }
            Flow {
                Layout.fillWidth: true
                spacing: 6
                AppButton { text: qsTr("Open config folder"); onClicked: backend.openConfigFolder() }
                AppButton { text: qsTr("Open cache folder"); onClicked: backend.openCacheFolder() }
                AppButton {
                    objectName: "restoreGamesBackupButton"
                    text: qsTr("Restore games backup")
                    onClicked: backend.restoreBackup("games")
                }
                AppButton {
                    objectName: "restoreUpscaleBackupButton"
                    text: qsTr("Restore upscale backup")
                    onClicked: backend.restoreBackup("upscale")
                }
                AppButton {
                    objectName: "restoreConfigBackupButton"
                    text: qsTr("Restore config backup")
                    onClicked: backend.restoreBackup("config")
                }
            }

            Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.border }

            Label { text: qsTr("Backup & Portability"); font.weight: Font.DemiBold; font.pixelSize: theme.textSize - 1; color: theme.foreground }
            CheckBox {
                objectName: "exportIncludeCoversCheck"
                text: qsTr("Include cached covers")
                font.pixelSize: theme.textSize - 2
                checked: dialogs.exportIncludeCovers
                onToggled: dialogs.exportIncludeCovers = checked
            }
            Flow {
                Layout.fillWidth: true
                spacing: 6
                AppButton {
                    objectName: "exportLibraryBtn"
                    enabled: !backend.portableBusy
                    text: backend.portableBusy ? qsTr("Exporting…") : qsTr("Export Library…")
                    onClicked: backend.exportLibraryZip(dialogs.exportIncludeCovers)
                }
                AppButton {
                    enabled: !backend.portableBusy
                    text: qsTr("Export CSV…")
                    onClicked: backend.exportLibraryCsv()
                }
                AppButton {
                    objectName: "importLibraryBtn"
                    enabled: !backend.portableBusy
                    text: qsTr("Import Library…")
                    onClicked: backend.pickImportLibrary()
                }
            }

            }
        }

        Rectangle {
            id: settingsFooterDivider
            anchors.top: settingsFlick.bottom
            anchors.topMargin: 12
            width: settingsDialog.availableWidth
            height: 1
            color: theme.borderSubtle
        }

        RowLayout {
            id: settingsFooter
            anchors.top: settingsFooterDivider.bottom
            anchors.topMargin: 12
            width: settingsDialog.availableWidth
            LayoutMirroring.enabled: dialogs.rightToLeft
            LayoutMirroring.childrenInherit: true
            Item { Layout.fillWidth: true }
            AppButton {
                objectName: "settingsCloseButton"
                text: qsTr("Close")
                onClicked: settingsDialog.close()
            }
        }
        }
    }

    // --- System Doctor ---
    Component {
        id: doctorComponent
        Dialog {
        id: doctorDialog
        objectName: "doctorDialog"
        width: Math.min(580, (Overlay.overlay ? Overlay.overlay.width : 700) - 40)
        anchors.centerIn: Overlay.overlay
        modal: true
        focus: true
        padding: 22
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
            width: doctorDialog.availableWidth
            spacing: 12
            LayoutMirroring.enabled: dialogs.rightToLeft
            LayoutMirroring.childrenInherit: true

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Label {
                    Layout.fillWidth: true
                    text: qsTr("System Doctor")
                    font.pixelSize: theme.textSize + 4
                    font.weight: Font.DemiBold
                    color: theme.foreground
                }
                AppButton {
                    text: qsTr("Re-run")
                    enabled: !backend.doctorRunning
                    onClicked: backend.runDoctor(false)
                }
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: 310
                Layout.minimumHeight: 240
                Layout.fillHeight: true
                clip: true
                radius: theme.controlRadius
                color: theme.surfaceRecessed
                border.width: 1
                border.color: theme.borderSubtle

                ListView {
                    id: doctorList
                    anchors.fill: parent
                    anchors.margins: 8
                    clip: true
                    spacing: 4
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: AppScrollBar { id: doctorSb }
                    model: backend.doctorRows
                    delegate: RowLayout {
                        required property var modelData
                        width: Math.max(0, ListView.view.width - doctorSb.gutter)
                        spacing: 8

                        Item {
                            Layout.preferredWidth: 14
                            Layout.preferredHeight: 14
                            Layout.alignment: Qt.AlignVCenter

                            AppIcon {
                                anchors.centerIn: parent
                                visible: modelData.status === "ok" || modelData.status === "fail" || modelData.status === "skip"
                                name: modelData.status === "ok" ? "check"
                                      : (modelData.status === "fail" ? "x" : "alert")
                                size: 13
                                color: modelData.status === "ok" ? theme.success
                                       : (modelData.status === "fail" ? theme.danger : theme.warning)
                            }
                            Rectangle {
                                anchors.centerIn: parent
                                visible: modelData.status !== "ok" && modelData.status !== "fail" && modelData.status !== "skip"
                                width: 4
                                height: 4
                                radius: 2
                                color: theme.textMuted
                            }
                        }
                        Label {
                            Layout.fillWidth: true
                            text: modelData.text || ""
                            wrapMode: Text.Wrap
                            font.pixelSize: theme.textSize - 2
                            color: theme.foreground
                        }
                    }
                }

                Label {
                    anchors.centerIn: parent
                    visible: backend.doctorRunning
                    text: qsTr("Checking system…")
                    font.pixelSize: theme.textSize - 1
                    color: theme.muted
                }
            }

            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                AppButton {
                    text: qsTr("Close")
                    onClicked: doctorDialog.close()
                }
            }
        }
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
        Dialog {
        id: helpDialog
        objectName: "helpDialog"
        width: Math.min(420, (Overlay.overlay ? Overlay.overlay.width : 700) - 40)
        anchors.centerIn: Overlay.overlay
        modal: true
        focus: true
        padding: 22
        readonly property real footerHeight: 12 + 1 + 12 + helpFooter.implicitHeight
        readonly property real maxContentHeight: Math.max(120, (Overlay.overlay ? Overlay.overlay.height : 500) - 24 - topPadding - bottomPadding - helpHeader.implicitHeight - 10 - footerHeight)
        implicitWidth: width
        implicitHeight: helpHeader.implicitHeight + 10 + helpFlick.height + footerHeight + topPadding + bottomPadding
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
        onOpened: Qt.callLater(function() { helpCloseButton.forceActiveFocus() })

        Label {
            id: helpHeader
            objectName: "helpHeader"
            anchors.left: parent.left
            anchors.right: parent.right
            text: qsTr("Keyboard Shortcuts")
            font.pixelSize: theme.textSize + 3
            font.weight: Font.DemiBold
            color: theme.foreground
        }

        Flickable {
            id: helpFlick
            objectName: "helpFlick"
            anchors.top: helpHeader.bottom
            anchors.topMargin: 10
            width: helpDialog.availableWidth
            implicitWidth: width
            height: Math.min(helpCol.implicitHeight, helpDialog.maxContentHeight)
            implicitHeight: height
            contentWidth: width
            contentHeight: helpCol.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: AppScrollBar { id: helpSb }
            Connections {
                target: helpFlick.Window.window
                function onActiveFocusItemChanged() {
                    if (helpDialog.opened)
                        dialogs.revealInFlickable(helpFlick, target.activeFocusItem)
                }
            }
            ColumnLayout {
                id: helpCol
                width: Math.max(0, parent.width - helpSb.gutter)
                spacing: 8
                LayoutMirroring.enabled: dialogs.rightToLeft
                LayoutMirroring.childrenInherit: true

            Repeater {
                model: [
                    { key: "Space", desc: qsTr("Launch or stop selected game") },
                    { key: "U", desc: qsTr("Launch unfiltered A/B comparison") },
                    { key: "N", desc: qsTr("Add a new game") },
                    { key: "S", desc: qsTr("Scan parent folder for games") },
                    { key: "/", desc: qsTr("Search library") },
                    { key: "Up / Down", desc: qsTr("Select previous / next game") },
                    { key: "1 – 6", desc: qsTr("Switch detail section tab") },
                    { key: "D", desc: qsTr("Open System Doctor") },
                    { key: ",", desc: qsTr("Open Settings") },
                    { key: "?", desc: qsTr("Show or hide shortcuts") },
                    { key: "Q", desc: qsTr("Quit Migaki") }
                ]
                RowLayout {
                    required property var modelData
                    Layout.fillWidth: true
                    spacing: 10
                    Rectangle {
                        implicitWidth: 74
                        implicitHeight: 22
                        radius: Math.max(3, theme.controlRadius - 2)
                        color: theme.surfaceRecessed
                        border.width: 1
                        border.color: theme.borderSubtle
                        Label {
                            anchors.centerIn: parent
                            text: modelData.key
                            font.family: theme.monoFont
                            font.weight: Font.DemiBold
                            font.pixelSize: theme.textSize - 2
                            color: theme.accent
                        }
                    }
                    Label {
                        Layout.fillWidth: true
                        text: modelData.desc
                        font.pixelSize: theme.textSize - 2
                        color: theme.foreground
                    }
                }
            }

            }
        }

        Rectangle {
            id: helpFooterDivider
            anchors.top: helpFlick.bottom
            anchors.topMargin: 12
            width: helpDialog.availableWidth
            height: 1
            color: theme.borderSubtle
        }

        RowLayout {
            id: helpFooter
            anchors.top: helpFooterDivider.bottom
            anchors.topMargin: 12
            width: helpDialog.availableWidth
            LayoutMirroring.enabled: dialogs.rightToLeft
            LayoutMirroring.childrenInherit: true
            Item { Layout.fillWidth: true }
            AppButton {
                id: helpCloseButton
                objectName: "helpCloseButton"
                text: qsTr("Close")
                onClicked: helpDialog.close()
            }
        }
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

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
    property var threadDialog: null
    property var promptDialog: null
    property var deleteDialog: null
    property var helpDialog: null
    property var unrenDialog: null
    property var rpgLiveEditorDialog: null
    property var rpgDecrypterDialog: null
    property var glossaryDialog: null
    property var catalogSearchDialog: null

    readonly property bool anyOpen: Boolean(addDialog && addDialog.visible)
                                    || Boolean(folderScanDialog && folderScanDialog.visible)
                                    || Boolean(settingsDialog && settingsDialog.visible)
                                    || Boolean(doctorDialog && doctorDialog.visible)
                                    || Boolean(threadDialog && threadDialog.visible)
                                    || Boolean(helpDialog && helpDialog.visible)
                                    || Boolean(promptDialog && promptDialog.visible)
                                    || Boolean(deleteDialog && deleteDialog.visible)
                                    || Boolean(unrenDialog && unrenDialog.visible)
                                    || Boolean(rpgLiveEditorDialog && rpgLiveEditorDialog.visible)
                                    || Boolean(rpgDecrypterDialog && rpgDecrypterDialog.visible)
                                    || Boolean(glossaryDialog && glossaryDialog.visible)
                                    || Boolean(catalogSearchDialog && catalogSearchDialog.visible)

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
        backend.refreshTranslateConfig()
        backend.refreshProviderAuthStatus()
        const d = ensureInlineDialog("settingsDialog", settingsComponent)
        if (d) d.open()
    }
    function openCatalogSearch(initialQuery) {
        const d = ensureDialog("catalogSearchDialog", catalogSearchComponent)
        if (d) d.openWithQuery(initialQuery || "")
    }
    function openGlossary() {
        backend.refreshGlossary()
        const d = ensureInlineDialog("glossaryDialog", glossaryComponent)
        if (d) d.open()
    }
    function openDoctor() {
        const d = ensureInlineDialog("doctorDialog", doctorComponent)
        if (d) d.open()
        backend.runDoctor(false)
    }
    function openThreads() {
        const d = ensureInlineDialog("threadDialog", threadComponent)
        if (d) d.open()
        backend.startThreadPicker()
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
    function closeActive() {
        if (promptDialog && promptDialog.visible) { promptDialog.close(); return }
        if (catalogSearchDialog && catalogSearchDialog.visible) { catalogSearchDialog.close(); return }
        if (deleteDialog && deleteDialog.visible) { deleteDialog.close(); return }
        if (rpgLiveEditorDialog && rpgLiveEditorDialog.visible) { rpgLiveEditorDialog.close(); return }
        if (rpgDecrypterDialog && rpgDecrypterDialog.visible) { rpgDecrypterDialog.close(); return }
        if (unrenDialog && unrenDialog.visible) { unrenDialog.close(); return }
        if (threadDialog && threadDialog.visible) { threadDialog.close(); return }
        if (doctorDialog && doctorDialog.visible) { doctorDialog.close(); return }
        if (glossaryDialog && glossaryDialog.visible) { glossaryDialog.close(); return }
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
        function onPromptChanged() {
            if (backend.activePrompt && backend.activePrompt.title) {
                const d = dialogs.ensureInlineDialog("promptDialog", promptComponent)
                if (d) d.open()
            } else if (dialogs.promptDialog && dialogs.promptDialog.opened) {
                dialogs.promptDialog.close()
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
                onAccepted: if (backend.commitAddGame()) addDialog.close()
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
                    text: qsTr("Add to Library")
                    onClicked: if (backend.commitAddGame()) addDialog.close()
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

            Label { text: qsTr("Translation"); font.weight: Font.DemiBold; font.pixelSize: theme.textSize - 1; color: theme.foreground }
            GridLayout {
                Layout.fillWidth: true
                columns: 2
                columnSpacing: 10
                rowSpacing: 8
                Label { text: qsTr("Target language"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                AppTextField {
                    Layout.fillWidth: true; implicitHeight: 32
                    accessibleLabel: qsTr("Target language")
                    text: backend.translateConfig.tgtlang || ""
                    onEditingFinished: backend.updateTranslateConfig("tgtlang", text.trim())
                }
                Label { text: qsTr("Source language"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                AppTextField {
                    objectName: "translateSrcLangField"
                    Layout.fillWidth: true; implicitHeight: 32
                    accessibleLabel: qsTr("Source language")
                    text: backend.translateConfig.srclang || ""
                    onEditingFinished: backend.updateTranslateConfig("srclang", text.trim())
                }
                Label { text: qsTr("Context lines"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                AppTextField {
                    Layout.fillWidth: true; implicitHeight: 32
                    accessibleLabel: qsTr("Context lines")
                    text: backend.translateConfig.context_lines !== undefined ? String(backend.translateConfig.context_lines) : ""
                    onEditingFinished: backend.updateTranslateConfig("context_lines", text.trim())
                }
                Label { text: qsTr("Default DeepL browser"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                AppTextField {
                    Layout.fillWidth: true; implicitHeight: 32
                    accessibleLabel: qsTr("Default DeepL browser")
                    placeholderText: qsTr("Auto-detect")
                    text: backend.translateConfig.brave_bin || ""
                    onEditingFinished: backend.updateTranslateConfig("brave_bin", text.trim())
                }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                CheckBox {
                    text: qsTr("Show DeepL browser by default")
                    font.pixelSize: theme.textSize - 2
                    checked: backend.translateConfig.browser_hidden === false
                    onToggled: backend.updateTranslateConfig("browser_hidden", checked ? "0" : "1")
                }
                Item { Layout.fillWidth: true }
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
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    CheckBox {
                        objectName: "autoEnrichNewGamesCheck"
                        text: qsTr("Auto-fetch metadata for new games")
                        font.pixelSize: theme.textSize - 2
                        checked: backend.autoEnrichNewGames
                        onToggled: backend.autoEnrichNewGames = checked
                    }
                    Item { Layout.fillWidth: true }
                    AppButton {
                        compact: true
                        iconName: "sparkles"
                        enabled: !backend.catalogEnrichBusy
                        text: backend.catalogEnrichBusy ? qsTr("Enriching…") : qsTr("Auto-fill Library")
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

            Label { text: qsTr("Runtime paths"); font.weight: Font.DemiBold; font.pixelSize: theme.textSize - 1; color: theme.foreground }
            GridLayout {
                Layout.fillWidth: true
                columns: 2
                columnSpacing: 10
                rowSpacing: 8
                Label { text: qsTr("Shared prefix"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                RowLayout {
                    Layout.fillWidth: true; spacing: 4
                    AppTextField {
                        objectName: "settingsPrefixField"
                        Layout.fillWidth: true; implicitHeight: 32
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
                    Layout.fillWidth: true; spacing: 4
                    AppTextField {
                        Layout.fillWidth: true; implicitHeight: 32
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
                    Layout.fillWidth: true; spacing: 4
                    AppTextField {
                        Layout.fillWidth: true; implicitHeight: 32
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

    // --- Name Glossary ---
    Component {
        id: glossaryComponent
        Dialog {
        id: glossaryDialog
        objectName: "glossaryDialog"
        width: Math.min(520, (Overlay.overlay ? Overlay.overlay.width : 700) - 40)
        anchors.centerIn: Overlay.overlay
        modal: true
        focus: true
        padding: 22
        implicitWidth: width
        implicitHeight: Math.min(glossCol.implicitHeight + topPadding + bottomPadding,
                                    Math.max(200, (Overlay.overlay ? Overlay.overlay.height : 500) - 24))
        height: implicitHeight
        Material.roundedScale: theme.panelRadius
        Overlay.modal: Rectangle { color: theme.scrim }
        background: Rectangle { color: theme.surface; border.width: 1; border.color: theme.borderStrong; radius: theme.panelRadius; clip: true }
        property var draft: []
        property string newJa: ""
        property string newEn: ""
        property string boundGid: ""
        property string draftGid: ""
        property bool loading: true
        property bool saving: false
        property string saveError: ""
        property string loadError: ""

        function rebuildJson() {
            return JSON.stringify(glossaryDialog.draft)
        }

        function syncFromBackend(force) {
            if (!glossaryDialog.opened)
                return
            const gid = backend.selectedGid || ""
            if (gid !== glossaryDialog.boundGid) {
                glossaryDialog.boundGid = gid
                glossaryDialog.draft = []
                glossaryDialog.draftGid = ""
                glossaryDialog.loading = true
                glossaryDialog.saveError = ""
                glossaryDialog.loadError = ""
                backend.refreshGlossary()
                return
            }
            if (gid.length === 0) {
                glossaryDialog.draft = []
                glossaryDialog.draftGid = ""
                glossaryDialog.loading = false
                return
            }
            if (backend.glossaryLoading) {
                glossaryDialog.loading = true
                return
            }
            if (backend.glossaryGid === gid) {
                if (glossaryDialog.loading || glossaryDialog.draftGid !== gid || force) {
                    glossaryDialog.draft = JSON.parse(JSON.stringify(backend.glossaryEntries || []))
                    glossaryDialog.draftGid = gid
                    glossaryDialog.loading = false
                }
                if (!glossaryDialog.saving)
                    glossaryDialog.loadError = backend.glossaryError || ""
            } else {
                glossaryDialog.loading = true
            }
        }

        function saveDraft() {
            if (glossaryDialog.loading || glossaryDialog.saving)
                return
            const gid = backend.selectedGid || ""
            if (!gid || glossaryDialog.boundGid !== gid || glossaryDialog.draftGid !== gid) {
                glossaryDialog.saveError = qsTr("Selection changed; reopen the glossary.")
                return
            }
            for (let i = 0; i < glossaryDialog.draft.length; ++i) {
                const entry = glossaryDialog.draft[i] || ({})
                if (String(entry.ja || "").trim().length > 200
                    || String(entry.en || "").trim().length > 200) {
                    glossaryDialog.saveError = qsTr("Glossary entries are limited to 200 characters.")
                    return
                }
            }
            glossaryDialog.saveError = ""
            glossaryDialog.saving = true
            backend.saveGlossary(glossaryDialog.rebuildJson())
        }

        onOpened: {
            glossaryDialog.boundGid = backend.selectedGid || ""
            glossaryDialog.draft = []
            glossaryDialog.draftGid = ""
            glossaryDialog.loading = true
            glossaryDialog.saving = false
            glossaryDialog.saveError = ""
            glossaryDialog.loadError = ""
            glossaryDialog.newJa = ""
            glossaryDialog.newEn = ""
            glossaryDialog.syncFromBackend()
            Qt.callLater(function() {
                newJaField.forceActiveFocus()
                glossaryDialog.syncFromBackend()
            })
        }
        onClosed: {
            glossaryDialog.saving = false
        }

        Connections {
            target: backend
            function onGlossaryChanged() { glossaryDialog.syncFromBackend() }
            function onSelectionChanged() { glossaryDialog.syncFromBackend() }
            function onGlossarySaveFinished(ok, error, gid) {
                if (!glossaryDialog.opened || gid !== glossaryDialog.boundGid)
                    return
                glossaryDialog.saving = false
                if (ok) {
                    glossaryDialog.saveError = ""
                    glossaryDialog.close()
                } else {
                    glossaryDialog.saveError = error
                }
            }
        }

        ColumnLayout {
            id: glossCol
            width: glossaryDialog.availableWidth
            spacing: 12
            Label { text: qsTr("Name glossary"); font.pixelSize: theme.textSize + 4; font.weight: Font.DemiBold; color: theme.foreground }
            Label {
                visible: glossaryDialog.loading
                text: qsTr("Loading glossary…")
                font.pixelSize: theme.textSize - 2
                color: theme.muted
            }
            Rectangle {
                Layout.fillWidth: true; Layout.preferredHeight: 200; Layout.minimumHeight: 140
                radius: theme.controlRadius; color: theme.surfaceRecessed; border.width: 1; border.color: theme.borderSubtle
                ListView {
                    id: glossList
                    objectName: "glossaryList"
                    anchors.fill: parent; anchors.margins: 6; clip: true; spacing: 4
                    activeFocusOnTab: true
                    focus: true
                    Accessible.role: Accessible.List
                    Accessible.name: qsTr("Name glossary")
                    Keys.onUpPressed: function(event) {
                        if (currentIndex > 0) currentIndex -= 1
                        positionViewAtIndex(currentIndex, ListView.Contain)
                        event.accepted = true
                    }
                    Keys.onDownPressed: function(event) {
                        if (currentIndex < count - 1) currentIndex += 1
                        positionViewAtIndex(currentIndex, ListView.Contain)
                        event.accepted = true
                    }
                    Keys.onPressed: function(event) {
                        if (event.key === Qt.Key_Home && count > 0) {
                            currentIndex = 0; positionViewAtIndex(0, ListView.Beginning); event.accepted = true
                        } else if (event.key === Qt.Key_End && count > 0) {
                            currentIndex = count - 1; positionViewAtIndex(count - 1, ListView.End); event.accepted = true
                        }
                    }
                    model: glossaryDialog.draft
                    delegate: RowLayout {
                        required property int index
                        required property var modelData
                        width: glossList.width - glossList.ScrollBar.vertical.gutter
                        spacing: 6
                        Label { Layout.preferredWidth: 130; text: modelData.ja || ""; elide: Text.ElideRight; font.pixelSize: theme.textSize - 1; color: theme.foreground }
                        AppTextField {
                            Layout.fillWidth: true; implicitHeight: 30
                            accessibleLabel: qsTr("English rendering") + " — " + (modelData.ja || "")
                            text: modelData.en || ""
                            onEditingFinished: {
                                const next = JSON.parse(JSON.stringify(glossaryDialog.draft))
                                next[index].en = text.trim()
                                glossaryDialog.draft = next
                            }
                        }
                        AppButton {
                            text: qsTr("Delete")
                            accessibleName: qsTr("Delete")
                            onClicked: {
                                const next = JSON.parse(JSON.stringify(glossaryDialog.draft))
                                next.splice(index, 1)
                                glossaryDialog.draft = next
                            }
                        }
                    }
                    ScrollBar.vertical: AppScrollBar {}
                }
                Label {
                    anchors.centerIn: parent
                    visible: !glossaryDialog.loading && glossaryDialog.draft.length === 0
                    text: qsTr("No names learned yet.")
                    font.pixelSize: theme.textSize - 1
                    color: theme.muted
                }
            }
            RowLayout {
                Layout.fillWidth: true; spacing: 6
                AppTextField {
                    id: newJaField
                    objectName: "glossaryNewJaField"
                    Layout.preferredWidth: 150; implicitHeight: 32
                    accessibleLabel: qsTr("Japanese name")
                    placeholderText: qsTr("Japanese name")
                    text: glossaryDialog.newJa
                    onTextEdited: {
                        glossaryDialog.newJa = text
                        glossaryDialog.saveError = ""
                    }
                }
                AppTextField {
                    id: newEnField
                    objectName: "glossaryNewEnField"
                    Layout.fillWidth: true; implicitHeight: 32
                    accessibleLabel: qsTr("English rendering")
                    placeholderText: qsTr("English rendering")
                    text: glossaryDialog.newEn
                    onTextEdited: {
                        glossaryDialog.newEn = text
                        glossaryDialog.saveError = ""
                    }
                }
                AppButton {
                    id: addGlossaryButton
                    text: qsTr("Add entry")
                    enabled: !glossaryDialog.loading && !glossaryDialog.saving
                             && glossaryDialog.newJa.trim().length > 0
                             && glossaryDialog.newJa.trim().length <= 200
                             && glossaryDialog.newEn.trim().length <= 200
                    onClicked: {
                        const next = JSON.parse(JSON.stringify(glossaryDialog.draft))
                        next.push({ ja: glossaryDialog.newJa.trim(), en: glossaryDialog.newEn.trim(), source: "user" })
                        glossaryDialog.draft = next
                        glossaryDialog.newJa = ""
                        glossaryDialog.newEn = ""
                    }
                }
            }
            Label {
                Layout.fillWidth: true
                visible: !glossaryDialog.loading && glossaryDialog.loadError.length > 0
                         && glossaryDialog.saveError.length === 0
                text: glossaryDialog.loadError
                wrapMode: Text.Wrap
                color: theme.warning
                font.pixelSize: theme.textSize - 2
            }
            Label {
                objectName: "glossaryErrorLabel"
                Layout.fillWidth: true
                visible: glossaryDialog.saveError.length > 0
                text: glossaryDialog.saveError
                wrapMode: Text.Wrap
                color: theme.danger
                font.pixelSize: theme.textSize - 2
            }
            RowLayout {
                Layout.fillWidth: true; spacing: 6
                Item { Layout.fillWidth: true }
                AppButton {
                    objectName: "glossaryCloseButton"
                    text: qsTr("Close")
                    onClicked: glossaryDialog.close()
                }
                AppButton {
                    objectName: "glossarySaveButton"
                    primary: true
                    text: glossaryDialog.saving ? qsTr("Saving…") : qsTr("Save")
                    enabled: !glossaryDialog.loading && !glossaryDialog.saving
                             && glossaryDialog.loadError.length === 0
                             && glossaryDialog.draftGid === glossaryDialog.boundGid
                             && glossaryDialog.boundGid === (backend.selectedGid || "")
                    onClicked: glossaryDialog.saveDraft()
                }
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

    // --- Thread Picker ---
    Component {
        id: threadComponent
        Dialog {
        id: threadDialog
        objectName: "threadDialog"
        width: Math.min(520, (Overlay.overlay ? Overlay.overlay.width : 700) - 40)
        anchors.centerIn: Overlay.overlay
        modal: true
        focus: true
        padding: 22
        implicitHeight: Math.min(threadCol.implicitHeight + topPadding + bottomPadding,
                                    Math.max(200, (Overlay.overlay ? Overlay.overlay.height : 500) - 24))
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
        onOpened: Qt.callLater(function() { threadCancelButton.forceActiveFocus() })
        onClosed: backend.stopThreadPicker()

        ColumnLayout {
            id: threadCol
            width: threadDialog.availableWidth
            spacing: 12
            LayoutMirroring.enabled: dialogs.rightToLeft
            LayoutMirroring.childrenInherit: true

            Label {
                text: qsTr("Pick Dialogue Thread")
                font.pixelSize: theme.textSize + 4
                font.weight: Font.DemiBold
                color: theme.foreground
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                BusyIndicator {
                    visible: backend.threadsLoading
                    running: backend.threadsLoading
                    Layout.preferredWidth: 18
                    Layout.preferredHeight: 18
                }
                Label {
                    Layout.fillWidth: true
                    visible: Boolean(backend.threadsError)
                    text: backend.threadsError
                    wrapMode: Text.Wrap
                    font.pixelSize: theme.textSize - 1
                    color: theme.warning
                }
                AppButton {
                    visible: Boolean(backend.threadsError)
                    text: qsTr("Retry")
                    onClicked: backend.retryThreadPicker()
                }
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: 260
                Layout.minimumHeight: 220
                Layout.fillHeight: true
                clip: true
                radius: theme.controlRadius
                color: theme.surfaceRecessed
                border.width: 1
                border.color: theme.borderSubtle

                ListView {
                    id: threadList
                    anchors.fill: parent
                    anchors.margins: 6
                    clip: true
                    spacing: 4
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: AppScrollBar { id: threadSb }
                    model: backend.liveThreads
                    delegate: Rectangle {
                        required property var modelData
                        id: threadRow
                        width: Math.max(0, ListView.view.width - threadSb.gutter)
                        height: tCol.implicitHeight + 10
                        radius: theme.controlRadius
                        color: modelData.current
                               ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.16)
                               : theme.background
                        border.width: threadRow.activeFocus ? 2 : 1
                        border.color: threadRow.activeFocus
                                      ? theme.accent
                                      : (modelData.current ? theme.accent : theme.border)
                        activeFocusOnTab: true
                        Accessible.role: Accessible.ListItem
                        Accessible.name: "#" + modelData.num + " " + (modelData.name || "")
                                        + " (" + modelData.n + ")"
                        Accessible.description: modelData.last || ""
                        Accessible.focusable: true
                        Keys.onReturnPressed: function(event) {
                            if (backend.savePickedThread(modelData.name || String(modelData.num)))
                                threadDialog.close()
                            event.accepted = true
                        }
                        Keys.onEnterPressed: function(event) {
                            if (backend.savePickedThread(modelData.name || String(modelData.num)))
                                threadDialog.close()
                            event.accepted = true
                        }
                        Keys.onSpacePressed: function(event) {
                            if (backend.savePickedThread(modelData.name || String(modelData.num)))
                                threadDialog.close()
                            event.accepted = true
                        }

                        TapHandler {
                            onTapped: {
                                threadRow.forceActiveFocus()
                                if (backend.savePickedThread(modelData.name || String(modelData.num)))
                                    threadDialog.close()
                            }
                        }

                        ColumnLayout {
                            id: tCol
                            anchors.fill: parent
                            anchors.margins: 5
                            spacing: 2
                            Label {
                                text: "#" + modelData.num + " " + (modelData.name || "") + " (" + modelData.n + ")"
                                font.weight: Font.DemiBold
                                font.pixelSize: theme.textSize - 2
                                color: theme.accent
                            }
                            Label {
                                Layout.fillWidth: true
                                text: modelData.last || ""
                                elide: Text.ElideRight
                                font.pixelSize: theme.textSize - 2
                                color: theme.foreground
                            }
                        }
                    }
                }

                Label {
                    anchors.centerIn: parent
                    visible: backend.liveThreads.length === 0 && !backend.threadsError
                    text: qsTr("Waiting for text from ws://127.0.0.1:6677…")
                    font.pixelSize: theme.textSize - 1
                    color: theme.muted
                }
            }

            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                AppButton {
                    id: threadCancelButton
                    objectName: "threadCancelButton"
                    text: qsTr("Cancel")
                    onClicked: threadDialog.close()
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
        width: Math.min(440, (Overlay.overlay ? Overlay.overlay.width : 700) - 40)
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
                      ? qsTr("Remove \"%1\" from your library? Game files on disk are not deleted.")
                            .arg(backend.selectedGame.name || "")
                      : ""
                color: theme.foreground
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 6
                Item { Layout.fillWidth: true }
                AppButton {
                    id: deleteCancelButton
                    objectName: "deleteCancelButton"
                    text: qsTr("Cancel")
                    onClicked: deleteDialog.close()
                }
                AppButton {
                    objectName: "deleteArchiveButton"
                    iconName: "archive"
                    visible: !(backend.selectedGame.catalog && backend.selectedGame.catalog.archived === "1")
                    text: qsTr("Archive")
                    onClicked: {
                        if (backend.archiveSelectedGame(true, false))
                            deleteDialog.close()
                    }
                }
                AppButton {
                    objectName: "deleteConfirmButton"
                    danger: true
                    text: qsTr("Remove")
                    onClicked: {
                        if (backend.removeSelectedGame())
                            deleteDialog.close()
                    }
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
}

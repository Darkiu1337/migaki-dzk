import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts

// Fast, sleek modal dialogs with dark-indigo scrim, elevated surface card,
// subtle signature top accent line, and non-overlapping AppComboBox dropdowns.
Item {
    id: dialogs

    required property bool rightToLeft
    property var addDialog: null
    property var settingsDialog: null
    property var doctorDialog: null
    property var threadDialog: null
    property var promptDialog: null
    property var deleteDialog: null
    property var helpDialog: null
    property var unrenDialog: null
    property var rpgLiveEditorDialog: null
    property var rpgDecrypterDialog: null

    readonly property bool anyOpen: Boolean(addDialog && addDialog.visible)
                                    || Boolean(settingsDialog && settingsDialog.visible)
                                    || Boolean(doctorDialog && doctorDialog.visible)
                                    || Boolean(threadDialog && threadDialog.visible)
                                    || Boolean(helpDialog && helpDialog.visible)
                                    || Boolean(promptDialog && promptDialog.visible)
                                    || Boolean(deleteDialog && deleteDialog.visible)
                                    || Boolean(unrenDialog && unrenDialog.visible)
                                    || Boolean(rpgLiveEditorDialog && rpgLiveEditorDialog.visible)
                                    || Boolean(rpgDecrypterDialog && rpgDecrypterDialog.visible)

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

    function openAdd() {
        backend.resetAddDraft()
        const d = ensureInlineDialog("addDialog", addComponent)
        if (d) d.open()
    }
    function openSettings() {
        const d = ensureInlineDialog("settingsDialog", settingsComponent)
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
        if (deleteDialog && deleteDialog.visible) { deleteDialog.close(); return }
        if (rpgLiveEditorDialog && rpgLiveEditorDialog.visible) { rpgLiveEditorDialog.close(); return }
        if (rpgDecrypterDialog && rpgDecrypterDialog.visible) { rpgDecrypterDialog.close(); return }
        if (unrenDialog && unrenDialog.visible) { unrenDialog.close(); return }
        if (threadDialog && threadDialog.visible) { threadDialog.close(); return }
        if (doctorDialog && doctorDialog.visible) { doctorDialog.close(); return }
        if (settingsDialog && settingsDialog.visible) { settingsDialog.close(); return }
        if (addDialog && addDialog.visible) { addDialog.close(); return }
        if (helpDialog && helpDialog.visible) { helpDialog.close(); return }
    }

    Connections {
        target: backend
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
        width: 560
        anchors.centerIn: Overlay.overlay
        modal: true
        focus: true
        padding: 22
        Material.roundedScale: theme.radiusLg
        Overlay.modal: Rectangle { color: theme.scrim }
        enter: Transition { NumberAnimation { property: "opacity"; from: 0.0; to: 1.0; duration: 80; easing.type: Easing.OutCubic } }
        exit: Transition { NumberAnimation { property: "opacity"; from: 1.0; to: 0.0; duration: 55 } }
        background: Rectangle {
            color: theme.surface
            border.width: 1
            border.color: theme.borderStrong
            radius: theme.radiusLg
            clip: true
            Rectangle {
                anchors.top: parent.top; anchors.left: parent.left; anchors.right: parent.right
                anchors.leftMargin: theme.radiusLg; anchors.rightMargin: theme.radiusLg
                height: 2
                radius: 1
                gradient: Gradient {
                    orientation: Gradient.Horizontal
                    GradientStop { position: 0.0; color: "transparent" }
                    GradientStop { position: 0.1; color: theme.accent }
                    GradientStop { position: 0.9; color: theme.accentSecondary }
                    GradientStop { position: 1.0; color: "transparent" }
                }
            }
        }

        onOpened: pathField.forceActiveFocus()

        ColumnLayout {
            width: addDialog.availableWidth
            spacing: 14
            LayoutMirroring.enabled: dialogs.rightToLeft
            LayoutMirroring.childrenInherit: true

            Label {
                text: qsTr("Add Game")
                font.pixelSize: theme.textSize + 4
                font.weight: Font.DemiBold
                color: theme.foreground
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                AppTextField {
                    id: pathField
                    Layout.fillWidth: true
                    implicitHeight: 36
                    font.pixelSize: theme.textSize - 1
                    placeholderText: qsTr("Path to .exe, .sh, or game folder")
                    text: backend.addDraft.path || ""
                    onEditingFinished: backend.inspectAddPath(text)
                    onTextEdited: backend.setAddDraftField("path", text)
                }
                AppButton {
                    text: qsTr("File…")
                    onClicked: backend.browseAddFile()
                }
                AppButton {
                    text: qsTr("Folder…")
                    onClicked: backend.browseAddFolder()
                }
            }

            Rectangle {
                Layout.fillWidth: true
                visible: Boolean(backend.addDraft.detail)
                implicitHeight: detRow.implicitHeight + 12
                radius: theme.radiusSm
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
                        checked: (backend.addDraft.shaders || "1") !== "0"
                        onToggled: function(val) { backend.setAddDraftField("shaders", val ? "1" : "0") }
                    }
                }
                RowLayout {
                    spacing: 8
                    Label { text: qsTr("Upscale"); font.pixelSize: theme.textSize; color: theme.foreground }
                    AppSwitch {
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
                Item { Layout.fillWidth: true }
                AppButton {
                    text: qsTr("Cancel")
                    onClicked: addDialog.close()
                }
                AppButton {
                    primary: true
                    text: qsTr("Add to Library")
                    onClicked: if (backend.commitAddGame()) addDialog.close()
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
        width: 500
        anchors.centerIn: Overlay.overlay
        modal: true
        focus: true
        padding: 22
        Material.roundedScale: theme.radiusLg
        Overlay.modal: Rectangle { color: theme.scrim }
        enter: Transition { NumberAnimation { property: "opacity"; from: 0.0; to: 1.0; duration: 80; easing.type: Easing.OutCubic } }
        exit: Transition { NumberAnimation { property: "opacity"; from: 1.0; to: 0.0; duration: 55 } }
        background: Rectangle {
            color: theme.surface
            border.width: 1
            border.color: theme.borderStrong
            radius: theme.radiusLg
            clip: true
            Rectangle {
                anchors.top: parent.top; anchors.left: parent.left; anchors.right: parent.right
                anchors.leftMargin: theme.radiusLg; anchors.rightMargin: theme.radiusLg
                height: 2
                radius: 1
                gradient: Gradient {
                    orientation: Gradient.Horizontal
                    GradientStop { position: 0.0; color: "transparent" }
                    GradientStop { position: 0.1; color: theme.accent }
                    GradientStop { position: 0.9; color: theme.accentSecondary }
                    GradientStop { position: 1.0; color: "transparent" }
                }
            }
        }

        ColumnLayout {
            width: settingsDialog.availableWidth
            spacing: 15
            LayoutMirroring.enabled: dialogs.rightToLeft
            LayoutMirroring.childrenInherit: true

            Label {
                text: qsTr("Settings")
                font.pixelSize: theme.textSize + 4
                font.weight: Font.DemiBold
                color: theme.foreground
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 6
                Label {
                    text: qsTr("Theme")
                    font.weight: Font.DemiBold
                    font.pixelSize: theme.textSize - 1
                    color: theme.foreground
                }
                AppComboBox {
                    objectName: "themeCombo"
                    Layout.fillWidth: true
                    implicitHeight: 36
                    fontSize: theme.textSize - 1
                    model: [
                        { value: "migaki", label: qsTr("Migaki (Signature)") },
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
                    Layout.fillWidth: true
                    implicitHeight: 36
                    fontSize: theme.textSize - 1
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

            RowLayout {
                Layout.fillWidth: true
                Layout.topMargin: 4
                Item { Layout.fillWidth: true }
                AppButton {
                    text: qsTr("Close")
                    onClicked: settingsDialog.close()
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
        width: 580
        anchors.centerIn: Overlay.overlay
        modal: true
        focus: true
        padding: 22
        Material.roundedScale: theme.radiusLg
        Overlay.modal: Rectangle { color: theme.scrim }
        enter: Transition { NumberAnimation { property: "opacity"; from: 0.0; to: 1.0; duration: 80; easing.type: Easing.OutCubic } }
        exit: Transition { NumberAnimation { property: "opacity"; from: 1.0; to: 0.0; duration: 55 } }
        background: Rectangle {
            color: theme.surface
            border.width: 1
            border.color: theme.borderStrong
            radius: theme.radiusLg
            clip: true
            Rectangle {
                anchors.top: parent.top; anchors.left: parent.left; anchors.right: parent.right
                anchors.leftMargin: theme.radiusLg; anchors.rightMargin: theme.radiusLg
                height: 2
                radius: 1
                gradient: Gradient {
                    orientation: Gradient.Horizontal
                    GradientStop { position: 0.0; color: "transparent" }
                    GradientStop { position: 0.1; color: theme.accent }
                    GradientStop { position: 0.9; color: theme.accentSecondary }
                    GradientStop { position: 1.0; color: "transparent" }
                }
            }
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
                    font.bold: true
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
                radius: Math.min(4, theme.radius)
                color: theme.surface
                border.width: 1
                border.color: theme.border

                ListView {
                    anchors.fill: parent
                    anchors.margins: 8
                    clip: true
                    spacing: 3
                    model: backend.doctorRows
                    delegate: RowLayout {
                        required property var modelData
                        width: ListView.view.width
                        spacing: 8

                        Label {
                            text: modelData.status === "ok" ? "✓"
                                  : modelData.status === "fail" ? "✗"
                                  : modelData.status === "skip" ? "–" : "·"
                            font.bold: true
                            color: modelData.status === "ok" ? theme.success
                                   : modelData.status === "fail" ? theme.danger
                                   : modelData.status === "skip" ? theme.warning : theme.muted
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
        width: 520
        anchors.centerIn: Overlay.overlay
        modal: true
        focus: true
        padding: 22
        Material.roundedScale: theme.radiusLg
        Overlay.modal: Rectangle { color: theme.scrim }
        enter: Transition { NumberAnimation { property: "opacity"; from: 0.0; to: 1.0; duration: 80; easing.type: Easing.OutCubic } }
        exit: Transition { NumberAnimation { property: "opacity"; from: 1.0; to: 0.0; duration: 55 } }
        background: Rectangle {
            color: theme.surface
            border.width: 1
            border.color: theme.borderStrong
            radius: theme.radiusLg
            clip: true
            Rectangle {
                anchors.top: parent.top; anchors.left: parent.left; anchors.right: parent.right
                anchors.leftMargin: theme.radiusLg; anchors.rightMargin: theme.radiusLg
                height: 2
                radius: 1
                gradient: Gradient {
                    orientation: Gradient.Horizontal
                    GradientStop { position: 0.0; color: "transparent" }
                    GradientStop { position: 0.1; color: theme.accent }
                    GradientStop { position: 0.9; color: theme.accentSecondary }
                    GradientStop { position: 1.0; color: "transparent" }
                }
            }
        }
        onClosed: backend.stopThreadPicker()

        ColumnLayout {
            width: threadDialog.availableWidth
            spacing: 12
            LayoutMirroring.enabled: dialogs.rightToLeft
            LayoutMirroring.childrenInherit: true

            Label {
                text: qsTr("Pick Dialogue Thread")
                font.pixelSize: theme.textSize + 4
                font.bold: true
                color: theme.foreground
            }

            Label {
                Layout.fillWidth: true
                visible: Boolean(backend.threadsError)
                text: backend.threadsError
                wrapMode: Text.Wrap
                font.pixelSize: theme.textSize - 1
                color: theme.warning
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: 260
                Layout.minimumHeight: 220
                Layout.fillHeight: true
                clip: true
                radius: Math.min(4, theme.radius)
                color: theme.surface
                border.width: 1
                border.color: theme.border

                ListView {
                    anchors.fill: parent
                    anchors.margins: 6
                    clip: true
                    spacing: 4
                    model: backend.liveThreads
                    delegate: Rectangle {
                        required property var modelData
                        width: ListView.view.width
                        height: tCol.implicitHeight + 10
                        radius: Math.min(4, theme.radius)
                        color: modelData.current
                               ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.16)
                               : theme.background
                        border.width: 1
                        border.color: modelData.current ? theme.accent : theme.border

                        TapHandler {
                            onTapped: {
                                backend.savePickedThread(modelData.name || String(modelData.num))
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
                                font.bold: true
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
        width: 460
        anchors.centerIn: Overlay.overlay
        modal: true
        focus: true
        padding: 22
        Material.roundedScale: theme.radiusLg
        Overlay.modal: Rectangle { color: theme.scrim }
        enter: Transition { NumberAnimation { property: "opacity"; from: 0.0; to: 1.0; duration: 80; easing.type: Easing.OutCubic } }
        exit: Transition { NumberAnimation { property: "opacity"; from: 1.0; to: 0.0; duration: 55 } }
        background: Rectangle {
            color: theme.surface
            border.width: 1
            border.color: theme.borderStrong
            radius: theme.radiusLg
            clip: true
            Rectangle {
                anchors.top: parent.top; anchors.left: parent.left; anchors.right: parent.right
                anchors.leftMargin: theme.radiusLg; anchors.rightMargin: theme.radiusLg
                height: 2
                radius: 1
                gradient: Gradient {
                    orientation: Gradient.Horizontal
                    GradientStop { position: 0.0; color: "transparent" }
                    GradientStop { position: 0.1; color: theme.accent }
                    GradientStop { position: 0.9; color: theme.accentSecondary }
                    GradientStop { position: 1.0; color: "transparent" }
                }
            }
        }
        onRejected: backend.resolvePrompt(-1)

        ColumnLayout {
            width: promptDialog.availableWidth
            spacing: 14
            LayoutMirroring.enabled: dialogs.rightToLeft
            LayoutMirroring.childrenInherit: true

            Label {
                text: backend.activePrompt.title || ""
                font.pixelSize: theme.textSize + 3
                font.bold: true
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
        width: 440
        anchors.centerIn: Overlay.overlay
        modal: true
        focus: true
        padding: 22
        Material.roundedScale: theme.radiusLg
        Overlay.modal: Rectangle { color: theme.scrim }
        enter: Transition { NumberAnimation { property: "opacity"; from: 0.0; to: 1.0; duration: 80; easing.type: Easing.OutCubic } }
        exit: Transition { NumberAnimation { property: "opacity"; from: 1.0; to: 0.0; duration: 55 } }
        background: Rectangle {
            color: theme.surface
            border.width: 1
            border.color: Qt.rgba(theme.danger.r, theme.danger.g, theme.danger.b, 0.6)
            radius: theme.radiusLg
            clip: true
            Rectangle {
                anchors.top: parent.top; anchors.left: parent.left; anchors.right: parent.right
                anchors.leftMargin: theme.radiusLg; anchors.rightMargin: theme.radiusLg
                height: 2
                radius: 1
                gradient: Gradient {
                    orientation: Gradient.Horizontal
                    GradientStop { position: 0.0; color: "transparent" }
                    GradientStop { position: 0.12; color: theme.danger }
                    GradientStop { position: 0.88; color: theme.danger }
                    GradientStop { position: 1.0; color: "transparent" }
                }
            }
        }

        ColumnLayout {
            width: deleteDialog.availableWidth
            spacing: 14
            LayoutMirroring.enabled: dialogs.rightToLeft
            LayoutMirroring.childrenInherit: true

            Label {
                text: qsTr("Remove Game")
                font.pixelSize: theme.textSize + 3
                font.bold: true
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
                    text: qsTr("Cancel")
                    onClicked: deleteDialog.close()
                }
                AppButton {
                    danger: true
                    text: qsTr("Remove")
                    onClicked: {
                        backend.removeSelectedGame()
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
        width: 420
        anchors.centerIn: Overlay.overlay
        modal: true
        focus: true
        padding: 22
        Material.roundedScale: theme.radiusLg
        Overlay.modal: Rectangle { color: theme.scrim }
        enter: Transition { NumberAnimation { property: "opacity"; from: 0.0; to: 1.0; duration: 80; easing.type: Easing.OutCubic } }
        exit: Transition { NumberAnimation { property: "opacity"; from: 1.0; to: 0.0; duration: 55 } }
        background: Rectangle {
            color: theme.surface
            border.width: 1
            border.color: theme.borderStrong
            radius: theme.radiusLg
            clip: true
            Rectangle {
                anchors.top: parent.top; anchors.left: parent.left; anchors.right: parent.right
                anchors.leftMargin: theme.radiusLg; anchors.rightMargin: theme.radiusLg
                height: 2
                radius: 1
                gradient: Gradient {
                    orientation: Gradient.Horizontal
                    GradientStop { position: 0.0; color: "transparent" }
                    GradientStop { position: 0.1; color: theme.accent }
                    GradientStop { position: 0.9; color: theme.accentSecondary }
                    GradientStop { position: 1.0; color: "transparent" }
                }
            }
        }

        ColumnLayout {
            width: helpDialog.availableWidth
            spacing: 8
            LayoutMirroring.enabled: dialogs.rightToLeft
            LayoutMirroring.childrenInherit: true

            Label {
                text: qsTr("Keyboard Shortcuts")
                font.pixelSize: theme.textSize + 3
                font.bold: true
                color: theme.foreground
                Layout.bottomMargin: 4
            }

            Repeater {
                model: [
                    { key: "Space", desc: qsTr("Launch or stop selected game") },
                    { key: "U", desc: qsTr("Launch unfiltered A/B comparison") },
                    { key: "N", desc: qsTr("Add a new game") },
                    { key: "/", desc: qsTr("Search library") },
                    { key: "Up / Down", desc: qsTr("Select previous / next game") },
                    { key: "1 – 4", desc: qsTr("Switch detail section tab") },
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
                        radius: Math.min(3, theme.radius)
                        color: theme.surface
                        border.width: 1
                        border.color: theme.border
                        Label {
                            anchors.centerIn: parent
                            text: modelData.key
                            font.bold: true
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

            RowLayout {
                Layout.fillWidth: true
                Layout.topMargin: 4
                Item { Layout.fillWidth: true }
                AppButton {
                    text: qsTr("Close")
                    onClicked: helpDialog.close()
                }
            }
        }
        }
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
}

import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts

Dialog {
    id: dlg
    objectName: "batchEditDialog"
    width: Math.min(500, (Overlay.overlay ? Overlay.overlay.width : 700) - 40)
    anchors.centerIn: Overlay.overlay
    modal: true
    focus: true
    padding: 20
    implicitHeight: Math.min(col.implicitHeight + topPadding + bottomPadding,
                             (Overlay.overlay ? Overlay.overlay.height : 620) - 40)
    height: implicitHeight
    Material.roundedScale: theme.panelRadius
    Overlay.modal: Rectangle { color: theme.scrim }
    background: Rectangle {
        color: theme.surface
        border.width: 1
        border.color: theme.borderStrong
        radius: theme.panelRadius
        clip: true
    }

    property bool rightToLeft: false
    property bool setUserStatus: false
    property string userStatusVal: "backlog"
    property bool addTagOn: false
    property string addTagVal: ""
    property bool removeTagOn: false
    property string removeTagVal: ""
    property bool setShadersOn: false
    property bool shadersVal: true
    property string variantVal: "L"
    property bool setUpscaleOn: false
    property bool upscaleVal: false
    property bool setFpsOn: false
    property string fpsVal: "off"
    property bool archiveSelected: false
    property string errorText: ""

    readonly property int count: backend.batchSelectedCount
    readonly property bool hasAnyChange: setUserStatus || addTagOn || removeTagOn
                                         || setShadersOn || setUpscaleOn || setFpsOn || archiveSelected

    function variantIndex(id) {
        const arr = backend.variants || []
        for (let i = 0; i < arr.length; ++i)
            if (String(arr[i].id || "") === id) return i
        return 0
    }

    function statusIndex(val) {
        const items = batchStatusCombo.items || []
        for (let i = 0; i < items.length; ++i)
            if (items[i].value === val) return i
        return 1
    }

    function fpsIndex(val) {
        const arr = batchFpsCombo.model || []
        const idx = arr.indexOf(val)
        return idx >= 0 ? idx : 0
    }

    function resetForm() {
        setUserStatus = false
        userStatusVal = "backlog"
        addTagOn = false
        addTagVal = ""
        removeTagOn = false
        removeTagVal = ""
        setShadersOn = false
        shadersVal = true
        variantVal = "L"
        setUpscaleOn = false
        upscaleVal = false
        setFpsOn = false
        fpsVal = "off"
        archiveSelected = false
        errorText = ""
        batchStatusCombo.currentIndex = statusIndex("backlog")
        batchVariantCombo.currentIndex = Qt.binding(function() { return dlg.variantIndex(dlg.variantVal) })
        batchFpsCombo.currentIndex = fpsIndex("off")
    }

    function apply() {
        errorText = ""
        if (addTagOn && addTagVal.trim().length === 0) {
            errorText = qsTr("Enter a tag to add.")
            return
        }
        if (removeTagOn && removeTagVal.trim().length === 0) {
            errorText = qsTr("Enter a tag to remove.")
            return
        }
        const changes = {}
        if (setUserStatus) changes.user_status = userStatusVal
        if (addTagOn) changes.add_tag = addTagVal.trim()
        if (removeTagOn) changes.remove_tag = removeTagVal.trim()
        if (setShadersOn) {
            changes.shaders = shadersVal ? "1" : "0"
            if (shadersVal)
                changes.variant = variantVal
        }
        if (setUpscaleOn) changes.upscale = upscaleVal ? "1" : "0"
        if (setFpsOn) changes.fps = fpsVal
        if (archiveSelected) changes.archive = true
        if (backend.applyBatchUpdate(changes))
            dlg.close()
    }

    onOpened: resetForm()

    ColumnLayout {
        id: col
        width: dlg.availableWidth
        spacing: 10
        LayoutMirroring.enabled: dlg.rightToLeft
        LayoutMirroring.childrenInherit: true

        Label {
            Layout.fillWidth: true
            text: qsTr("Batch Edit")
            font.pixelSize: theme.textSize + 4
            font.weight: Font.DemiBold
            color: theme.foreground
        }

        // User Status
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            CheckBox {
                checked: dlg.setUserStatus
                text: qsTr("My Status")
                onToggled: dlg.setUserStatus = checked
            }
            AppComboBox {
                id: batchStatusCombo
                objectName: "batchStatusCombo"
                Layout.fillWidth: true
                enabled: dlg.setUserStatus
                implicitHeight: 32
                readonly property var items: [
                    { value: "none", label: qsTr("None") },
                    { value: "backlog", label: qsTr("Backlog") },
                    { value: "playing", label: qsTr("Playing") },
                    { value: "waiting_update", label: qsTr("Waiting for Update") },
                    { value: "on_hold", label: qsTr("On Hold") },
                    { value: "completed", label: qsTr("Completed") },
                    { value: "dropped", label: qsTr("Dropped") }
                ]
                model: items
                textRole: "label"
                currentIndex: 1
                onActivated: function(idx) {
                    if (idx >= 0 && idx < items.length)
                        dlg.userStatusVal = items[idx].value
                }
            }
        }

        // Add Tag
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            CheckBox {
                checked: dlg.addTagOn
                text: qsTr("Add Tag")
                onToggled: dlg.addTagOn = checked
            }
            AppTextField {
                Layout.fillWidth: true
                enabled: dlg.addTagOn
                implicitHeight: 32
                accessibleLabel: qsTr("Add Tag")
                placeholderText: qsTr("Tag name")
                text: dlg.addTagVal
                onTextEdited: dlg.addTagVal = text
            }
        }

        // Remove Tag
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            CheckBox {
                checked: dlg.removeTagOn
                text: qsTr("Remove Tag")
                onToggled: dlg.removeTagOn = checked
            }
            AppTextField {
                Layout.fillWidth: true
                enabled: dlg.removeTagOn
                implicitHeight: 32
                accessibleLabel: qsTr("Remove Tag")
                placeholderText: qsTr("Tag name")
                text: dlg.removeTagVal
                onTextEdited: dlg.removeTagVal = text
            }
        }

        // Shaders + Variant
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            CheckBox {
                checked: dlg.setShadersOn
                text: qsTr("Shaders")
                onToggled: dlg.setShadersOn = checked
            }
            AppSwitch {
                enabled: dlg.setShadersOn
                label: qsTr("Shaders")
                checked: dlg.shadersVal
                onToggled: function(val) { dlg.shadersVal = val }
            }
            AppComboBox {
                id: batchVariantCombo
                objectName: "batchVariantCombo"
                Layout.fillWidth: true
                enabled: dlg.setShadersOn && dlg.shadersVal
                implicitHeight: 32
                model: backend.variants
                textRole: "id"
                currentIndex: dlg.variantIndex(dlg.variantVal)
                onActivated: function(idx) {
                    const arr = backend.variants || []
                    if (idx >= 0 && idx < arr.length)
                        dlg.variantVal = String(arr[idx].id || "L")
                }
            }
        }

        // Upscale
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            CheckBox {
                checked: dlg.setUpscaleOn
                text: qsTr("Upscale")
                onToggled: dlg.setUpscaleOn = checked
            }
            AppSwitch {
                enabled: dlg.setUpscaleOn
                label: qsTr("Upscale")
                checked: dlg.upscaleVal
                onToggled: function(val) { dlg.upscaleVal = val }
            }
        }

        // FPS Cap
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            CheckBox {
                checked: dlg.setFpsOn
                text: qsTr("FPS Cap")
                onToggled: dlg.setFpsOn = checked
            }
            AppComboBox {
                id: batchFpsCombo
                objectName: "batchFpsCombo"
                Layout.fillWidth: true
                enabled: dlg.setFpsOn
                implicitHeight: 32
                model: ["off", "vsync", "30", "60", "90", "120", "144"]
                currentIndex: 0
                onActivated: function(idx) {
                    if (idx >= 0 && idx < model.length)
                        dlg.fpsVal = model[idx]
                }
            }
        }

        // Archive Selected (catalog only)
        CheckBox {
            checked: dlg.archiveSelected
            text: qsTr("Archive Selected (keeps files on disk)")
            onToggled: dlg.archiveSelected = checked
        }

        Label {
            Layout.fillWidth: true
            visible: dlg.errorText.length > 0
            text: dlg.errorText
            font.pixelSize: theme.textSize - 2
            color: theme.danger
            wrapMode: Text.Wrap
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Item { Layout.fillWidth: true }
            AppButton {
                text: qsTr("Cancel")
                onClicked: dlg.close()
            }
            AppButton {
                primary: true
                enabled: dlg.hasAnyChange && dlg.count > 0
                text: qsTr("Apply to %Ln game(s)", "", dlg.count)
                onClicked: dlg.apply()
            }
        }
    }
}

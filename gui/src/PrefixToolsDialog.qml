import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts

Dialog {
    id: dlg
    objectName: "prefixToolsDialog"
    width: Math.min(580, (Overlay.overlay ? Overlay.overlay.width : 700) - 40)
    height: Math.min(540, (Overlay.overlay ? Overlay.overlay.height : 620) - 40)
    anchors.centerIn: Overlay.overlay
    modal: true
    focus: true
    closePolicy: dlg.busy ? Popup.NoAutoClose : (Popup.CloseOnEscape | Popup.CloseOnPressOutside)
    padding: 20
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
    property string customVerbs: ""
    readonly property var info: backend.prefixInfo || ({})
    readonly property bool hasWinetricks: Boolean(info.winetricks_available)
    readonly property bool busy: backend.prefixToolRunning
    readonly property var presets: info.presets ? info.presets : []

    function presetLabel(id, fallback) {
        void translator.language
        if (id === "cjkfonts") return qsTr("CJK Fonts")
        if (id === "vcrun2022") return qsTr("Visual C++ 2022")
        if (id === "d3dx9") return qsTr("DirectX 9 / D3DX")
        if (id === "media_codecs") return qsTr("Media Codecs (LAV + Quartz)")
        return String(fallback || id)
    }

    function runCustom() {
        const parts = customVerbs.trim().split(/\s+/).filter(function(v) { return v.length > 0 })
        if (parts.length === 0)
            return
        backend.runPrefixWinetricks(parts)
    }

    onOpened: backend.refreshPrefixInfo()

    ColumnLayout {
        anchors.fill: parent
        spacing: 12
        LayoutMirroring.enabled: dlg.rightToLeft
        LayoutMirroring.childrenInherit: true

        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Label {
                Layout.fillWidth: true
                text: qsTr("Winetricks")
                font.pixelSize: theme.textSize + 4
                font.weight: Font.DemiBold
                color: theme.foreground
            }
            AppButton {
                compact: true
                iconName: "refresh"
                enabled: !backend.prefixBusy && !dlg.busy
                text: qsTr("Refresh")
                onClicked: backend.refreshPrefixInfo()
            }
        }

        Label {
            Layout.fillWidth: true
            text: String(info.path || "")
            elide: Text.ElideMiddle
            font.family: theme.monoFont
            font.pixelSize: Math.max(10, theme.textSize - 3)
            color: theme.muted
        }

        Rectangle {
            Layout.fillWidth: true
            visible: !dlg.hasWinetricks
            implicitHeight: wtWarnLbl.implicitHeight + 14
            radius: theme.controlRadius
            color: Qt.rgba(theme.warning.r, theme.warning.g, theme.warning.b, 0.14)
            border.width: 1
            border.color: Qt.rgba(theme.warning.r, theme.warning.g, theme.warning.b, 0.45)
            Label {
                id: wtWarnLbl
                anchors.fill: parent
                anchors.margins: 7
                wrapMode: Text.Wrap
                font.pixelSize: theme.textSize - 2
                color: theme.warning
                text: qsTr("winetricks not found in PATH. Install winetricks to apply presets.")
            }
        }

        Flow {
            Layout.fillWidth: true
            spacing: 8
            Repeater {
                model: dlg.presets
                AppButton {
                    required property var modelData
                    enabled: dlg.hasWinetricks && !dlg.busy && Boolean(info.umu_available)
                    text: dlg.presetLabel(modelData.id, modelData.label)
                    onClicked: {
                        const verbs = modelData.verbs || []
                        backend.runPrefixWinetricks(verbs)
                    }
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 6
            AppTextField {
                objectName: "winetricksCustomField"
                Layout.fillWidth: true
                implicitHeight: 34
                accessibleLabel: qsTr("Custom verbs")
                placeholderText: qsTr("e.g. d3dcompiler_47 dxvk")
                text: dlg.customVerbs
                enabled: dlg.hasWinetricks && !dlg.busy
                onTextEdited: dlg.customVerbs = text
                onAccepted: dlg.runCustom()
            }
            AppButton {
                primary: true
                enabled: dlg.hasWinetricks && !dlg.busy && dlg.customVerbs.trim().length > 0 && Boolean(info.umu_available)
                text: qsTr("Install")
                onClicked: dlg.runCustom()
            }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: 160
            radius: theme.controlRadius
            color: theme.surfaceRecessed
            border.width: 1
            border.color: theme.borderSubtle
            clip: true

            Flickable {
                id: wtLogFlick
                anchors.fill: parent
                anchors.margins: 8
                contentWidth: width
                contentHeight: Math.max(height, wtLogArea.implicitHeight)
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: AppScrollBar { id: wtSb }

                TextArea {
                    id: wtLogArea
                    width: Math.max(0, wtLogFlick.width - wtSb.gutter)
                    readOnly: true
                    wrapMode: TextEdit.Wrap
                    padding: 0
                    font.family: theme.monoFont
                    font.pixelSize: theme.textSize - 2
                    color: theme.foreground
                    background: null
                    text: backend.prefixToolLog.length > 0 ? backend.prefixToolLog : qsTr("No output yet.")
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            AppButton {
                ghost: true
                enabled: backend.prefixToolLog.length > 0 && !dlg.busy
                text: qsTr("Clear")
                onClicked: backend.clearPrefixToolLog()
            }
            Item { Layout.fillWidth: true }
            AppButton {
                danger: true
                visible: dlg.busy
                text: qsTr("Cancel")
                onClicked: backend.cancelPrefixTool()
            }
            AppButton {
                text: qsTr("Close")
                enabled: !dlg.busy
                onClicked: dlg.close()
            }
        }
    }
}

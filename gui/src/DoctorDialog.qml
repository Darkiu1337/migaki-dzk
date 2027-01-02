import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts

Dialog {
id: doctorDialog
    property bool rightToLeft: false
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
    LayoutMirroring.enabled: doctorDialog.rightToLeft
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

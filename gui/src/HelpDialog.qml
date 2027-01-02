import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts

Dialog {
id: helpDialog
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
                helpDialog.revealInFlickable(helpFlick, target.activeFocusItem)
        }
    }
    ColumnLayout {
        id: helpCol
        width: Math.max(0, parent.width - helpSb.gutter)
        spacing: 8
        LayoutMirroring.enabled: helpDialog.rightToLeft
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
    LayoutMirroring.enabled: helpDialog.rightToLeft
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

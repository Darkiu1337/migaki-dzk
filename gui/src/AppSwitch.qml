import QtQuick

// Tactile Rune-style pill toggle switch (36x20) with opaque unchecked track,
// crisp hover border, centered 14x14 thumb, and smooth transition.
Item {
    id: sw

    property bool checked: false
    property color accentColor: theme.accent
    property string label: ""

    signal toggled(bool checked)

    implicitWidth: 36
    implicitHeight: 20
    opacity: enabled ? 1.0 : 0.45
    activeFocusOnTab: true
    Accessible.role: Accessible.CheckBox
    Accessible.name: sw.label.length > 0 ? sw.label : (sw.checked ? qsTr("On") : qsTr("Off"))
    Accessible.description: sw.checked ? qsTr("On") : qsTr("Off")
    Accessible.focusable: true
    Keys.onSpacePressed: function(event) {
        if (sw.enabled) { sw.toggled(!sw.checked); event.accepted = true }
    }
    Keys.onReturnPressed: function(event) {
        if (sw.enabled) { sw.toggled(!sw.checked); event.accepted = true }
    }
    Keys.onEnterPressed: function(event) {
        if (sw.enabled) { sw.toggled(!sw.checked); event.accepted = true }
    }

    Rectangle {
        anchors.fill: parent
        radius: 10
        color: sw.checked ? sw.accentColor : theme.surfaceElevated
        border.width: sw.activeFocus ? 2 : 1
        border.color: {
            if (sw.activeFocus) return theme.accent
            if (sw.checked) return sw.accentColor
            return swHover.hovered ? theme.foreground : theme.borderStrong
        }

        Behavior on color { ColorAnimation { duration: 110 } }
        Behavior on border.color { ColorAnimation { duration: 100 } }

        Rectangle {
            width: 14
            height: 14
            radius: 7
            anchors.verticalCenter: parent.verticalCenter
            x: sw.checked ? parent.width - width - 3 : 3
            color: sw.checked ? theme.accentForeground : theme.foreground
            border.width: sw.checked ? 0 : 1
            border.color: Qt.rgba(0, 0, 0, 0.18)

            Behavior on x { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }
            Behavior on color { ColorAnimation { duration: 110 } }
        }
    }

    HoverHandler {
        id: swHover
        enabled: sw.enabled
        cursorShape: sw.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
    }

    TapHandler {
        enabled: sw.enabled
        onTapped: sw.toggled(!sw.checked)
    }
}

import QtQuick
import QtQuick.Controls

// Tactile Rune-style desktop button built on AbstractButton so `visualFocus`
// only highlights Tab/Backtab keyboard focus (never programmatic or mouse focus).
AbstractButton {
    id: btn

    property bool primary: false
    property bool danger: false
    property bool ghost: false
    property bool compact: false
    property string iconName: ""
    property int iconSize: compact ? 13 : 14
    property string tooltip: ""
    property string accessibleName: ""

    readonly property bool hasText: btn.text.length > 0
    readonly property bool hasIcon: btn.iconName.length > 0
    readonly property real contentSpacing: (hasIcon && hasText) ? (compact ? 5 : 6) : 0
    readonly property real innerWidth: (hasIcon ? iconSize : 0) + contentSpacing + (hasText ? label.implicitWidth : 0)
    readonly property color resolvedContentColor: {
        if (btn.danger) return theme.dangerForeground
        if (btn.primary) return theme.accentForeground
        if (btn.ghost) return btn.hovered ? theme.foreground : theme.textSecondary
        return theme.foreground
    }
    readonly property color focusRingColor: (btn.primary || btn.danger)
                                            ? Qt.rgba(theme.foreground.r, theme.foreground.g, theme.foreground.b, 0.72)
                                            : Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.72)

    padding: 0
    leftInset: 0
    rightInset: 0
    topInset: 0
    bottomInset: 0
    hoverEnabled: true

    implicitWidth: (hasIcon && !hasText)
                   ? implicitHeight
                   : Math.max(compact ? (ghost ? 26 : 40) : (ghost ? 30 : 62),
                              innerWidth + (compact ? 18 : 24))
    implicitHeight: compact ? 26 : 30
    opacity: enabled ? 1.0 : 0.42
    activeFocusOnTab: true
    Accessible.role: Accessible.Button
    Accessible.name: btn.accessibleName.length > 0 ? btn.accessibleName : btn.text
    Accessible.description: btn.tooltip.length > 0 ? btn.tooltip : (btn.enabled ? "" : qsTr("Disabled"))
    Accessible.focusable: true

    scale: btn.pressed ? 0.97 : 1.0
    Behavior on scale { NumberAnimation { duration: 70; easing.type: Easing.OutCubic } }

    Keys.onReturnPressed: function(event) {
        if (btn.enabled) { btn.clicked(); event.accepted = true }
    }
    Keys.onEnterPressed: function(event) {
        if (btn.enabled) { btn.clicked(); event.accepted = true }
    }

    background: Rectangle {
        radius: theme.controlRadius
        color: {
            if (btn.danger)
                return btn.pressed ? Qt.darker(theme.danger, 1.15)
                                   : (btn.hovered ? theme.dangerHover : theme.danger)
            if (btn.primary)
                return btn.pressed ? Qt.darker(theme.accent, 1.15)
                                   : (btn.hovered ? theme.accentHover : theme.accent)
            if (btn.ghost)
                return btn.pressed ? theme.ghostPressed
                                   : (btn.hovered ? theme.surfaceHover
                                                  : Qt.rgba(theme.foreground.r, theme.foreground.g, theme.foreground.b, 0))
            return btn.pressed ? theme.surfaceElevatedPressed
                               : (btn.hovered ? theme.surfaceElevatedHover : theme.surfaceElevated)
        }
        border.width: btn.ghost ? (btn.visualFocus ? 1 : 0) : 1
        border.color: {
            if (btn.visualFocus) return btn.focusRingColor
            if (btn.danger) return theme.danger
            if (btn.primary) return theme.accent
            if (btn.ghost) return "transparent"
            return btn.hovered ? theme.borderStrong : theme.borderSubtle
        }

        Behavior on color { ColorAnimation { duration: 95 } }
        Behavior on border.color { ColorAnimation { duration: 95 } }
    }

    contentItem: Item {
        Row {
            anchors.centerIn: parent
            spacing: btn.contentSpacing

            AppIcon {
                visible: btn.hasIcon
                anchors.verticalCenter: parent.verticalCenter
                name: btn.iconName
                size: btn.iconSize
                color: btn.resolvedContentColor
            }

            Label {
                id: label
                visible: btn.hasText
                anchors.verticalCenter: parent.verticalCenter
                text: btn.text
                font.family: theme.uiFont
                font.pixelSize: btn.compact ? 11 : 12
                font.weight: (btn.primary || btn.danger) ? Font.DemiBold : Font.Medium
                color: btn.resolvedContentColor
            }
        }
    }

    HoverHandler {
        cursorShape: btn.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
    }

    // Lazily instantiate ToolTip only when hovered/focused so delegates don't hold idle popups.
    Loader {
        active: btn.tooltip.length > 0 && !btn.pressed && (btn.hovered || (btn.visualFocus && !btn.enabled))
        sourceComponent: ToolTip {
            id: tip
            visible: true
            delay: 350
            y: btn.height + 6
            padding: 0
            text: btn.tooltip
            contentItem: Text {
                text: tip.text
                font.pixelSize: Math.max(11, theme.textSize - 2)
                font.family: theme.uiFont
                color: theme.foreground
                leftPadding: 9
                rightPadding: 9
                topPadding: 5
                bottomPadding: 5
            }
            background: Rectangle {
                color: theme.surfaceElevated
                border.width: 1
                border.color: theme.borderStrong
                radius: theme.controlRadius
            }
        }
    }
}

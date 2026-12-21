import QtQuick
import QtQuick.Controls

// Slim desktop button with crisp hover/press transitions and Migaki visual hierarchy.
Item {
    id: btn

    property string text: ""
    property bool primary: false
    property bool danger: false
    property bool ghost: false
    property bool compact: false
    property string tooltip: ""
    property string accessibleName: ""

    signal clicked()

    implicitWidth: Math.max(compact ? (ghost ? 26 : 40) : (ghost ? 30 : 62),
                            label.implicitWidth + (compact ? 10 : (ghost ? 18 : 24)))
    implicitHeight: 30
    opacity: enabled ? 1.0 : 0.42
    activeFocusOnTab: true
    Accessible.role: Accessible.Button
    Accessible.name: btn.accessibleName.length > 0 ? btn.accessibleName : btn.text
    Accessible.description: btn.tooltip.length > 0 ? btn.tooltip : (btn.enabled ? "" : qsTr("Disabled"))
    Accessible.focusable: true

    Keys.onReturnPressed: function(event) {
        if (btn.enabled) { btn.clicked(); event.accepted = true }
    }
    Keys.onEnterPressed: function(event) {
        if (btn.enabled) { btn.clicked(); event.accepted = true }
    }
    Keys.onSpacePressed: function(event) {
        if (btn.enabled) { btn.clicked(); event.accepted = true }
    }

    Rectangle {
        anchors.fill: parent
        radius: theme.radiusSm
        color: {
            if (btn.danger)
                return tap.pressed ? Qt.darker(theme.danger, 1.12)
                                   : (hover.hovered ? theme.dangerHover : theme.danger)
            if (btn.primary)
                return tap.pressed ? Qt.darker(theme.accent, 1.12)
                                   : (hover.hovered ? theme.accentHover : theme.accent)
            if (btn.ghost)
                return tap.pressed ? theme.surfaceHover
                                   : (hover.hovered ? theme.surfaceRaised : "transparent")
            return tap.pressed ? theme.surface
                               : (hover.hovered ? theme.surfaceHover : theme.surfaceRaised)
        }
        border.width: btn.activeFocus ? 2 : ((btn.primary || btn.danger || btn.ghost) ? 0 : 1)
        border.color: btn.activeFocus ? theme.accent : (hover.hovered ? theme.borderStrong : theme.border)
    }

    Label {
        id: label
        anchors.centerIn: parent
        text: btn.text
        font.pixelSize: Math.max(11, theme.textSize - 1)
        font.weight: (btn.primary || btn.danger) ? Font.DemiBold : Font.Medium
        color: {
            if (btn.danger) {
                const c = theme.danger
                const lum = 0.2126 * (c.r <= 0.04045 ? c.r / 12.92 : Math.pow((c.r + 0.055) / 1.055, 2.4))
                          + 0.7152 * (c.g <= 0.04045 ? c.g / 12.92 : Math.pow((c.g + 0.055) / 1.055, 2.4))
                          + 0.0722 * (c.b <= 0.04045 ? c.b / 12.92 : Math.pow((c.b + 0.055) / 1.055, 2.4))
                return lum > 0.179 ? "#050505" : "#ffffff"
            }
            if (btn.primary) return theme.accentForeground
            if (btn.ghost) return hover.hovered ? theme.foreground : theme.muted
            return theme.foreground
        }
    }

    HoverHandler {
        id: hover
        cursorShape: btn.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
    }

    TapHandler {
        id: tap
        enabled: btn.enabled
        onTapped: btn.clicked()
    }

    ToolTip.visible: btn.tooltip.length > 0 && (hover.hovered || (btn.activeFocus && !btn.enabled))
    ToolTip.delay: 350
    ToolTip.text: btn.tooltip
}

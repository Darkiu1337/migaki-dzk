import QtQuick
import QtQuick.Controls

// Slim vertical scrollbar with a helper `gutter` property so scrollable views
// reserve clean space only when content actually overflows.
ScrollBar {
    id: sb
    policy: ScrollBar.AsNeeded
    implicitWidth: 8
    padding: 1
    readonly property bool needed: size > 0.0 && size < 0.995
    visible: policy !== ScrollBar.AlwaysOff && needed
    readonly property int gutter: needed ? (implicitWidth + 6) : 0

    background: Item {}
    contentItem: Rectangle {
        visible: sb.needed
        implicitWidth: 6
        implicitHeight: 28
        radius: 3
        color: sb.pressed
               ? theme.accent
               : (sb.hovered
                  ? theme.borderStrong
                  : Qt.rgba(theme.muted.r, theme.muted.g, theme.muted.b, 0.35))
    }
}

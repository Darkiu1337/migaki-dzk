import QtQuick
import QtQuick.Controls

// Slim vertical scrollbar with a helper `gutter` property so scrollable views
// reserve clean space instead of overlapping content.
ScrollBar {
    id: sb
    policy: ScrollBar.AsNeeded
    implicitWidth: 8
    padding: 1
    visible: size > 0.0 && size < 1.0
    readonly property int gutter: implicitWidth + 6

    background: Item {}
    contentItem: Rectangle {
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

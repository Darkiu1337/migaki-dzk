import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material

// Shared modal Dialog shell with consistent scrim, elevation, transitions,
// Overlay.overlay sizing, and RTL mirroring.
Dialog {
    id: dlg
    property bool rightToLeft: false
    property real maxWidth: 640
    property real maxHeight: 620
    property real edgeMargin: 32

    anchors.centerIn: Overlay.overlay
    width: Math.min(maxWidth, (Overlay.overlay ? Overlay.overlay.width : maxWidth + edgeMargin) - edgeMargin)
    modal: true
    focus: true
    padding: 20

    LayoutMirroring.enabled: dlg.rightToLeft
    LayoutMirroring.childrenInherit: true

    Material.roundedScale: theme.panelRadius
    Overlay.modal: Rectangle { color: theme.scrim }
    enter: Transition {
        NumberAnimation { property: "opacity"; from: 0.0; to: 1.0; duration: 80; easing.type: Easing.OutCubic }
    }
    exit: Transition {
        NumberAnimation { property: "opacity"; from: 1.0; to: 0.0; duration: 55 }
    }
    background: Rectangle {
        color: theme.surfaceElevated
        border.width: 1
        border.color: theme.borderStrong
        radius: theme.panelRadius
        clip: true
    }
}

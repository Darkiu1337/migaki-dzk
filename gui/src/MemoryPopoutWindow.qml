import QtQuick
import QtQuick.Controls.Material
import QtQuick.Window

Window {
    id: popout
    width: 980
    height: 680
    minimumWidth: 700
    minimumHeight: 500
    title: qsTr("Migaki — Memory Scanner")
    color: theme.background
    Material.theme: theme.light ? Material.Light : Material.Dark
    Material.accent: theme.accent
    Material.background: theme.background
    Material.foreground: theme.foreground

    // Required by AppComboBox popup focus guard
    property bool comboPopupOpen: false
    property var comboPopupOwner: null

    signal dockRequested()

    onClosing: function(close) {
        close.accepted = true
        dockRequested()
    }

    MemoryScannerPane {
        anchors.fill: parent
        poppedOut: true
        onPopInRequested: popout.dockRequested()
    }
}

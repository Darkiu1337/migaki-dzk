import QtQuick
import QtQuick.Controls
import QtQuick.Templates as T

// Crisp, slim desktop text input built on QtQuick.Templates.TextField so
// Material's Android floating-label animation never overlaps the top border.
T.TextField {
    id: field

    property bool showClear: false
    property bool searchStyle: false
    property string accessibleLabel: ""

    implicitHeight: 34
    topInset: 0
    bottomInset: 0
    leftInset: 0
    rightInset: 0
    topPadding: 5
    bottomPadding: 5
    leftPadding: searchStyle ? 30 : 11
    rightPadding: (showClear && text.length > 0) ? 28 : 11
    font.pixelSize: theme.textSize - 1
    color: theme.foreground
    placeholderTextColor: theme.muted
    selectionColor: Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.32)
    selectedTextColor: theme.foreground
    selectByMouse: true
    activeFocusOnTab: true
    Accessible.role: Accessible.EditableText
    Accessible.name: field.accessibleLabel.length > 0
                    ? field.accessibleLabel
                    : (field.placeholderText.length > 0 ? field.placeholderText : field.text)
    Accessible.focusable: true
    verticalAlignment: TextInput.AlignVCenter
    clip: true

    HoverHandler {
        id: fieldHover
    }

    // Clean static desktop placeholder: stays neatly centered inside the field
    // when empty and hides immediately once the user types.
    Label {
        id: placeholderLabel
        visible: field.length === 0 && !field.preeditText && field.placeholderText.length > 0
        x: field.leftPadding
        y: field.topPadding
        width: Math.max(0, field.width - field.leftPadding - field.rightPadding)
        height: Math.max(0, field.height - field.topPadding - field.bottomPadding)
        text: field.placeholderText
        font: field.font
        color: field.placeholderTextColor
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
        opacity: field.activeFocus ? 0.65 : 0.9
    }

    background: Rectangle {
        radius: theme.radiusSm
        color: field.activeFocus ? theme.background : theme.surfaceRaised
        border.width: 1
        border.color: field.activeFocus
                      ? theme.accent
                      : (fieldHover.hovered ? theme.borderStrong : theme.border)

        // Pure-GPU vector magnifier when searchStyle is enabled (zero Canvas overhead)
        Item {
            visible: field.searchStyle
            width: 14
            height: 14
            anchors.left: parent.left
            anchors.leftMargin: 10
            anchors.verticalCenter: parent.verticalCenter
            readonly property color iconColor: field.activeFocus ? theme.accent : theme.muted

            Rectangle {
                x: 1; y: 1
                width: 9; height: 9; radius: 4.5
                color: "transparent"
                border.width: 1.5
                border.color: parent.iconColor
                antialiasing: true
            }
            Rectangle {
                x: 8.2; y: 9.8
                width: 5; height: 1.5; radius: 0.75
                color: parent.iconColor
                rotation: 45
                antialiasing: true
            }
        }
    }

    // Optional clear button for search fields
    Item {
        visible: field.showClear && field.text.length > 0
        width: 22
        height: 22
        anchors.right: parent.right
        anchors.rightMargin: 5
        anchors.verticalCenter: parent.verticalCenter

        Rectangle {
            anchors.fill: parent
            radius: 11
            color: clearHover.hovered ? theme.surfaceHover : "transparent"
        }

        Label {
            anchors.centerIn: parent
            text: "×"
            font.pixelSize: 14
            color: clearHover.hovered ? theme.foreground : theme.muted
        }

        HoverHandler {
            id: clearHover
            cursorShape: Qt.PointingHandCursor
        }
        TapHandler {
            onTapped: {
                field.text = ""
                field.textEdited()
            }
        }
    }
}

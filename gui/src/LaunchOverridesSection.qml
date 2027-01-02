import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Shared launch environment-variables + launch-arguments editor used by both
// Proton and Native sections of RunnerToolsPane.
ColumnLayout {
    id: section
    required property var game
    required property bool canCommit
    property string envFieldName: "launchEnvField"
    property string argsFieldName: "launchArgsField"
    property alias envField: envEdit
    property alias argsField: argsEdit

    Layout.fillWidth: true
    spacing: 10

    ColumnLayout {
        Layout.fillWidth: true
        spacing: 4
        Label {
            text: qsTr("Environment Variables")
            font.pixelSize: theme.textSize - 1
            color: theme.foreground
        }
        Rectangle {
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            Layout.preferredHeight: 58
            Layout.minimumHeight: 58
            Layout.maximumHeight: 58
            radius: theme.controlRadius
            color: theme.surfaceRecessed
            border.width: 1
            border.color: envEdit.activeFocus ? theme.accent : theme.borderStrong
            clip: true

            Flickable {
                anchors.fill: parent
                anchors.margins: 6
                contentWidth: width
                contentHeight: Math.max(height, envEdit.contentHeight)
                clip: true
                boundsBehavior: Flickable.StopAtBounds

                Label {
                    anchors.left: parent.left
                    anchors.top: parent.top
                    visible: envEdit.text.length === 0
                    text: "KEY=VALUE"
                    font.family: theme.monoFont
                    font.pixelSize: theme.textSize - 2
                    color: theme.muted
                }

                TextEdit {
                    id: envEdit
                    objectName: section.envFieldName
                    width: parent.width
                    height: Math.max(parent.height, contentHeight)
                    wrapMode: TextEdit.Wrap
                    selectByMouse: true
                    Accessible.role: Accessible.EditableText
                    Accessible.name: qsTr("Environment Variables")
                    font.family: theme.monoFont
                    font.pixelSize: theme.textSize - 2
                    color: theme.foreground
                    selectionColor: theme.accent
                    selectedTextColor: theme.accentForeground
                    text: (section.game && section.game.launch_env) ? String(section.game.launch_env) : ""
                    onActiveFocusChanged: {
                        if (!section.canCommit)
                            return
                        const saved = String((section.game && section.game.launch_env) || "")
                        if (!activeFocus && text !== saved) {
                            if (!backend.updateField("launch_env", text))
                                text = Qt.binding(function() { return (section.game && section.game.launch_env) ? String(section.game.launch_env) : "" })
                        }
                    }
                }
            }
        }
        Label {
            Layout.fillWidth: true
            text: qsTr("Plain text; do not store secrets.")
            font.pixelSize: Math.max(10, theme.textSize - 3)
            color: theme.muted
        }
    }

    ColumnLayout {
        Layout.fillWidth: true
        spacing: 4
        Label {
            text: qsTr("Launch Arguments")
            font.pixelSize: theme.textSize - 1
            color: theme.foreground
        }
        AppTextField {
            id: argsEdit
            objectName: section.argsFieldName
            Layout.fillWidth: true
            implicitHeight: 34
            font.family: theme.monoFont
            font.pixelSize: theme.textSize - 2
            accessibleLabel: qsTr("Launch Arguments")
            placeholderText: "-windowed --skip-intro"
            text: (section.game && section.game.launch_args) ? String(section.game.launch_args) : ""
            onEditingFinished: {
                if (!section.canCommit)
                    return
                const saved = String((section.game && section.game.launch_args) || "")
                if (text !== saved) {
                    if (!backend.updateField("launch_args", text))
                        text = Qt.binding(function() { return (section.game && section.game.launch_args) ? String(section.game.launch_args) : "" })
                }
            }
        }
    }
}

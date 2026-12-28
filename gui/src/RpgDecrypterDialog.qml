import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts

// Native RPG Maker MV/MZ asset decrypter dialog: browse encrypted folders,
// pick folders to decrypt, and write standard PNG/OGG/M4A files into a
// subfolder inside the game directory preserving the original folder tree.
Dialog {
    id: root
    objectName: "rpgDecrypterDialog"

    required property bool rightToLeft

    readonly property var rpg: (backend.selectedTools && backend.selectedTools.rpgmaker) ? backend.selectedTools.rpgmaker : ({})
    readonly property var dec: (rpg && rpg.decrypter) ? rpg.decrypter : ({})
    readonly property var allFolders: (dec && dec.folders) ? dec.folders : []

    property var selectedMap: ({})
    property string categoryFilter: "all" // "all" | "img" | "audio"
    property string folderSearch: ""
    property string outputSubdir: "migaki_decrypted"
    property string customKey: ""
    property bool imagesOnly: false
    property bool overwriteFiles: false
    property bool ignoreFakeHeader: false

    function selectedList() {
        const out = []
        for (let i = 0; i < allFolders.length; ++i) {
            const p = allFolders[i].path
            if (selectedMap[p])
                out.push(p)
        }
        return out
    }

    function selectedCount() {
        return selectedList().length
    }

    function setFolderSelected(path, val) {
        const next = Object.assign({}, selectedMap)
        if (val)
            next[path] = true
        else
            delete next[path]
        selectedMap = next
    }

    function selectByCategory(cat) {
        const next = {}
        for (let i = 0; i < allFolders.length; ++i) {
            const row = allFolders[i]
            if (cat === "all" || row.category === cat)
                next[row.path] = true
        }
        selectedMap = next
    }

    function filteredFolders() {
        const needle = folderSearch.trim().toLowerCase()
        const out = []
        for (let i = 0; i < allFolders.length; ++i) {
            const row = allFolders[i]
            if (categoryFilter !== "all" && row.category !== categoryFilter)
                continue
            if (needle.length > 0 && String(row.path || "").toLowerCase().indexOf(needle) === -1)
                continue
            out.push(row)
        }
        return out
    }

    function keySourceLabel() {
        const src = dec ? (dec.key_source || "") : ""
        if (src === "system_json") return qsTr("Key: System.json")
        if (src === "core_js") return qsTr("Key: core JS")
        if (src === "png_recovered") return qsTr("Key: recovered from PNG")
        return qsTr("No key detected (PNG header restore)")
    }

    onOpened: {
        outputSubdir = (dec && dec.output_subdir) ? dec.output_subdir : "migaki_decrypted"
        customKey = (dec && dec.encryption_key) ? dec.encryption_key : ""
        selectByCategory("img")
        if (selectedCount() === 0)
            selectByCategory("all")
    }

    width: Math.min(720, parent ? parent.width - 40 : 700)
    height: Math.min(640, parent ? parent.height - 36 : 620)
    anchors.centerIn: Overlay.overlay
    modal: true
    focus: true
    padding: 20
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

    ColumnLayout {
        anchors.fill: parent
        spacing: 10
        LayoutMirroring.enabled: root.rightToLeft
        LayoutMirroring.childrenInherit: true

        // Header
        RowLayout {
            Layout.fillWidth: true
            spacing: 8

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 1
                Label {
                    text: qsTr("RPG Maker Asset Decrypter")
                    font.pixelSize: theme.textSize + 3
                    font.weight: Font.DemiBold
                    color: theme.foreground
                }
                Label {
                    Layout.fillWidth: true
                    elide: Text.ElideRight
                    text: qsTr("%1 image(s) · %2 audio · %3 folder(s) · %4")
                              .arg(root.dec.image_count || 0)
                              .arg(root.dec.audio_count || 0)
                              .arg(root.allFolders.length)
                              .arg(root.keySourceLabel())
                    font.pixelSize: theme.textSize - 2
                    color: theme.muted
                }
            }

            BusyIndicator {
                visible: backend.decryptBusy
                running: visible && root.visible && backend.decryptBusy
                Layout.preferredWidth: 18
                Layout.preferredHeight: 18
            }

            AppButton {
                text: qsTr("Open Output")
                enabled: Boolean(root.dec && root.dec.game_root)
                onClicked: backend.openDecryptedFolder(root.outputSubdir)
            }

            AppButton {
                text: qsTr("Close")
                onClicked: root.close()
            }
        }

        // Folder Picker Card
        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: 200
            radius: theme.panelRadius
            color: theme.surface
            border.width: 1
            border.color: theme.borderSubtle

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 9
                spacing: 7

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 6

                    Rectangle {
                        implicitWidth: decCatRow.implicitWidth + 6
                        implicitHeight: 28
                        radius: theme.controlRadius
                        color: theme.surfaceRecessed
                        border.width: 1
                        border.color: theme.borderSubtle

                        Row {
                            id: decCatRow
                            anchors.centerIn: parent
                            spacing: 2

                            Repeater {
                                model: [
                                    { id: "all", label: qsTr("All") },
                                    { id: "img", label: qsTr("Images") },
                                    { id: "audio", label: qsTr("Audio") }
                                ]
                                Rectangle {
                                    required property var modelData
                                    readonly property bool sel: root.categoryFilter === modelData.id
                                    implicitWidth: cfLbl.implicitWidth + 12
                                    implicitHeight: 22
                                    radius: Math.max(3, theme.controlRadius - 2)
                                    color: sel ? theme.accent
                                               : (cfHover.hovered ? theme.surfaceHover
                                                                  : Qt.rgba(theme.foreground.r, theme.foreground.g, theme.foreground.b, 0))
                                    HoverHandler { id: cfHover; cursorShape: Qt.PointingHandCursor }
                                    TapHandler { onTapped: root.categoryFilter = modelData.id }
                                    Label {
                                        id: cfLbl
                                        anchors.centerIn: parent
                                        text: modelData.label
                                        font.pixelSize: theme.textSize - 2
                                        font.weight: sel ? Font.DemiBold : Font.Medium
                                        color: sel ? theme.accentForeground : (cfHover.hovered ? theme.foreground : theme.textSecondary)
                                    }
                                }
                            }
                        }
                    }

                    TextField {
                        Layout.fillWidth: true
                        implicitHeight: 26
                        topInset: 0; bottomInset: 0; topPadding: 2; bottomPadding: 2
                        font.pixelSize: theme.textSize - 2
                        placeholderText: qsTr("Filter folders…")
                        text: root.folderSearch
                        onTextEdited: root.folderSearch = text
                    }

                    AppButton {
                        text: qsTr("Images Only")
                        onClicked: root.selectByCategory("img")
                    }
                    AppButton {
                        text: qsTr("Select All")
                        onClicked: root.selectByCategory("all")
                    }
                    AppButton {
                        text: qsTr("None")
                        onClicked: root.selectedMap = ({})
                    }
                }

                Item {
                    Layout.fillWidth: true
                    Layout.fillHeight: true

                    ListView {
                        id: folderList
                        anchors.fill: parent
                        clip: true
                        spacing: 4
                        model: root.filteredFolders()
                        ScrollBar.vertical: AppScrollBar { id: decFoldersSb }

                        delegate: Rectangle {
                            id: folderRowCard
                            required property var modelData
                            readonly property bool rowChecked: Boolean(root.selectedMap[modelData.path])
                            width: ListView.view.width - decFoldersSb.gutter
                            height: 34
                            radius: theme.controlRadius
                            color: rowChecked
                                   ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.14)
                                   : theme.background
                            border.width: 1
                            border.color: rowChecked ? theme.accent : theme.borderSubtle

                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: root.setFolderSelected(modelData.path, !folderRowCard.rowChecked)
                            }

                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: 10
                                anchors.rightMargin: 10
                                spacing: 8

                                // Slim desktop checkbox (avoids Material CheckBox's 48px vertical overflow)
                                Rectangle {
                                    Layout.preferredWidth: 16
                                    Layout.preferredHeight: 16
                                    Layout.alignment: Qt.AlignVCenter
                                    radius: Math.max(3, theme.controlRadius - 2)
                                    color: folderRowCard.rowChecked ? theme.accent : theme.surfaceElevated
                                    border.width: 1
                                    border.color: folderRowCard.rowChecked ? theme.accent : theme.borderStrong

                                    AppIcon {
                                        anchors.centerIn: parent
                                        visible: folderRowCard.rowChecked
                                        name: "check"
                                        size: 11
                                        color: theme.accentForeground
                                    }
                                }

                                Rectangle {
                                    Layout.alignment: Qt.AlignVCenter
                                    implicitWidth: badgeLbl.implicitWidth + 10
                                    implicitHeight: 18
                                    radius: Math.max(3, theme.controlRadius - 2)
                                    color: modelData.category === "img"
                                           ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.18)
                                           : theme.surfaceElevated
                                    Label {
                                        id: badgeLbl
                                        anchors.centerIn: parent
                                        text: modelData.category === "img" ? "IMG" : "AUDIO"
                                        font.weight: Font.DemiBold
                                        font.pixelSize: Math.max(9, theme.textSize - 4)
                                        color: modelData.category === "img" ? theme.accent : theme.muted
                                    }
                                }

                                Label {
                                    Layout.fillWidth: true
                                    Layout.alignment: Qt.AlignVCenter
                                    text: modelData.path
                                    elide: Text.ElideMiddle
                                    font.family: theme.monoFont
                                    font.pixelSize: theme.textSize - 2
                                    color: theme.foreground
                                }

                                Label {
                                    Layout.alignment: Qt.AlignVCenter
                                    text: qsTr("%1 file(s)").arg(modelData.total_count || 0)
                                    font.pixelSize: theme.textSize - 2
                                    color: theme.muted
                                }
                            }
                        }
                    }

                    Label {
                        anchors.centerIn: parent
                        visible: folderList.count === 0
                        text: (root.allFolders.length === 0)
                              ? qsTr("No encrypted RPG Maker files (.rpgmvp / .png_ / .rpgmvo / .ogg_) found in this game.")
                              : qsTr("No folders match the current filter.")
                        wrapMode: Text.Wrap
                        horizontalAlignment: Text.AlignHCenter
                        width: parent.width - 24
                        font.pixelSize: theme.textSize - 1
                        color: theme.muted
                    }
                }
            }
        }

        // Output & Options Card
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: optCol.implicitHeight + 16
            radius: theme.panelRadius
            color: theme.surface
            border.width: 1
            border.color: theme.borderSubtle

            ColumnLayout {
                id: optCol
                anchors.fill: parent
                anchors.margins: 8
                spacing: 7

                GridLayout {
                    Layout.fillWidth: true
                    columns: 4
                    columnSpacing: 8
                    rowSpacing: 6

                    Label { text: qsTr("Output folder"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                    TextField {
                        Layout.fillWidth: true
                        implicitHeight: 28
                        topInset: 0; bottomInset: 0; topPadding: 3; bottomPadding: 3
                        font.pixelSize: theme.textSize - 2
                        placeholderText: "migaki_decrypted"
                        text: root.outputSubdir
                        onTextEdited: root.outputSubdir = text
                    }

                    Label { text: qsTr("Hex key"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                    TextField {
                        Layout.fillWidth: true
                        implicitHeight: 28
                        topInset: 0; bottomInset: 0; topPadding: 3; bottomPadding: 3
                        font.family: theme.monoFont
                        font.pixelSize: theme.textSize - 2
                        placeholderText: qsTr("Auto-detected")
                        text: root.customKey
                        onTextEdited: root.customKey = text
                    }
                }

                Label {
                    Layout.fillWidth: true
                    elide: Text.ElideMiddle
                    font.family: theme.monoFont
                    font.pixelSize: Math.max(10, theme.textSize - 3)
                    color: theme.muted
                    text: qsTr("Destination: %1/%2/<original folder structure>")
                              .arg(root.dec.game_root || "<game>")
                              .arg(root.outputSubdir.trim() || "migaki_decrypted")
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 12

                    CheckBox {
                        text: qsTr("Images only")
                        font.pixelSize: theme.textSize - 2
                        checked: root.imagesOnly
                        onToggled: root.imagesOnly = checked
                    }
                    CheckBox {
                        text: qsTr("Overwrite existing")
                        font.pixelSize: theme.textSize - 2
                        checked: root.overwriteFiles
                        onToggled: root.overwriteFiles = checked
                    }
                    CheckBox {
                        text: qsTr("Ignore fake header")
                        font.pixelSize: theme.textSize - 2
                        checked: root.ignoreFakeHeader
                        onToggled: root.ignoreFakeHeader = checked
                    }
                    Item { Layout.fillWidth: true }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8

                    AppButton {
                        primary: true
                        text: qsTr("Decrypt Selected (%1)").arg(root.selectedCount())
                        enabled: !backend.decryptBusy && root.selectedCount() > 0
                        onClicked: backend.runRpgmakerDecrypt(
                            root.selectedList(),
                            root.imagesOnly,
                            root.outputSubdir,
                            root.overwriteFiles,
                            root.ignoreFakeHeader,
                            root.customKey
                        )
                    }

                    AppButton {
                        text: qsTr("Decrypt All Images")
                        enabled: !backend.decryptBusy && (root.dec.image_count || 0) > 0
                        onClicked: backend.runRpgmakerDecrypt(
                            [],
                            true,
                            root.outputSubdir,
                            root.overwriteFiles,
                            root.ignoreFakeHeader,
                            root.customKey
                        )
                    }

                    Item { Layout.fillWidth: true }

                    AppButton {
                        text: qsTr("Clear Log")
                        onClicked: backend.clearDecryptLog()
                    }
                }
            }
        }

        // Output Log
        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: 110
            radius: theme.panelRadius
            color: theme.surface
            border.width: 1
            border.color: theme.borderSubtle

            Flickable {
                id: decLogFlick
                anchors.fill: parent
                anchors.margins: 6
                clip: true
                contentWidth: width
                contentHeight: Math.max(height, decLogArea.implicitHeight)
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: AppScrollBar { id: decLogSb }

                TextArea {
                    id: decLogArea
                    width: Math.max(0, decLogFlick.width - decLogSb.gutter)
                    height: implicitHeight
                    readOnly: true
                    wrapMode: TextEdit.Wrap
                    padding: 0
                    font.family: theme.monoFont
                    font.pixelSize: Math.max(10, theme.textSize - 3)
                    color: theme.foreground
                    background: null
                    text: backend.decryptLog || qsTr("Select folders above and click Decrypt Selected. Files are written to the output folder inside the game directory without altering original assets.")
                }
            }
        }
    }
}

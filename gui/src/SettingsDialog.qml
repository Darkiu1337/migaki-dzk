import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts

Dialog {
id: settingsDialog
    property bool rightToLeft: false
    function revealInFlickable(flick, item) {
        if (!flick || !item) return
        const pos = item.mapToItem(flick.contentItem, 0, 0)
        const top = pos.y
        const bottom = top + item.height
        if (top < flick.contentY)
            flick.contentY = Math.max(0, top - 12)
        else if (bottom > flick.contentY + flick.height)
            flick.contentY = Math.max(0, Math.min(flick.contentHeight - flick.height, bottom - flick.height + 12))
    }
    property bool exportIncludeCovers: false
objectName: "settingsDialog"
width: Math.min(640, (Overlay.overlay ? Overlay.overlay.width : 700) - 32)
anchors.centerIn: Overlay.overlay
modal: true
focus: true
padding: 18
readonly property real footerHeight: 12 + 1 + 12 + settingsFooter.implicitHeight
readonly property real maxDialogHeight: Math.max(320, Math.min(620, (Overlay.overlay ? Overlay.overlay.height : 500) - 64))
readonly property real maxContentHeight: Math.max(120, maxDialogHeight - topPadding - bottomPadding - settingsHeader.implicitHeight - 10 - footerHeight)
implicitWidth: width
implicitHeight: settingsHeader.implicitHeight + 10 + settingsFlick.height + footerHeight + topPadding + bottomPadding
height: implicitHeight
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
onOpened: Qt.callLater(function() { themeCombo.forceActiveFocus() })

Label {
    id: settingsHeader
    objectName: "settingsHeader"
    anchors.left: parent.left
    anchors.right: parent.right
    text: qsTr("Settings")
    font.pixelSize: theme.textSize + 4
    font.weight: Font.DemiBold
    color: theme.foreground
}

Flickable {
    id: settingsFlick
    objectName: "settingsFlick"
    anchors.top: settingsHeader.bottom
    anchors.topMargin: 10
    width: settingsDialog.availableWidth
    implicitWidth: width
    height: Math.min(settingsCol.implicitHeight, settingsDialog.maxContentHeight)
    implicitHeight: height
    contentWidth: width
    contentHeight: settingsCol.implicitHeight
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    ScrollBar.vertical: AppScrollBar { id: settingsSb }
    Connections {
        target: settingsFlick.Window.window
        function onActiveFocusItemChanged() {
            if (settingsDialog.opened)
                settingsDialog.revealInFlickable(settingsFlick, target.activeFocusItem)
        }
    }
    ColumnLayout {
        id: settingsCol
        width: Math.max(0, parent.width - settingsSb.gutter)
        spacing: 12
        LayoutMirroring.enabled: settingsDialog.rightToLeft
        LayoutMirroring.childrenInherit: true

    RowLayout {
        Layout.fillWidth: true
        spacing: 12
        ColumnLayout {
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            spacing: 6
            Label {
                text: qsTr("Theme")
                font.weight: Font.DemiBold
                font.pixelSize: theme.textSize - 1
                color: theme.foreground
            }
            AppComboBox {
                id: themeCombo
                objectName: "themeCombo"
                Layout.fillWidth: true
                implicitHeight: 36
                fontSize: theme.textSize - 1
                accessibleLabel: qsTr("Theme")
                model: [
                    { value: "migaki", label: qsTr("Migaki Crimson") },
                    { value: "omarchy", label: qsTr("Omarchy (System)") }
                ]
                textRole: "label"
                currentIndex: backend.themeMode === "omarchy" ? 1 : 0
                onActivated: function(idx) {
                    const vals = ["migaki", "omarchy"]
                    backend.setThemeMode(vals[idx])
                }
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            spacing: 6
            Label {
                text: qsTr("Language")
                font.weight: Font.DemiBold
                font.pixelSize: theme.textSize - 1
                color: theme.foreground
            }
            AppComboBox {
                objectName: "languageCombo"
                Layout.fillWidth: true
                implicitHeight: 36
                fontSize: theme.textSize - 1
                accessibleLabel: qsTr("Language")
                model: [
                    { value: "en", label: "English" },
                    { value: "pt-BR", label: "Português (Brasil)" }
                ]
                textRole: "label"
                currentIndex: backend.language === "pt-BR" ? 1 : 0
                onActivated: function(idx) {
                    const vals = ["en", "pt-BR"]
                    backend.setLanguage(vals[idx])
                }
            }
        }
    }

    ColumnLayout {
        Layout.fillWidth: true
        spacing: 6
        Label {
            text: qsTr("Font")
            font.weight: Font.DemiBold
            font.pixelSize: theme.textSize - 1
            color: theme.foreground
        }
        AppComboBox {
            objectName: "fontCombo"
            Layout.fillWidth: true
            implicitHeight: 36
            fontSize: theme.textSize - 1
            accessibleLabel: qsTr("Font")
            model: [qsTr("System default (%1)").arg(theme.systemFont)].concat(theme.availableFonts)
            currentIndex: {
                const cur = backend.fontFamily
                if (!cur)
                    return 0
                const idx = theme.availableFonts.indexOf(cur)
                return idx >= 0 ? idx + 1 : 0
            }
            onActivated: function(idx) {
                backend.setFontFamily(idx === 0 ? "" : theme.availableFonts[idx - 1])
            }
        }
    }

    ColumnLayout {
        Layout.fillWidth: true
        spacing: 6
        Label {
            text: qsTr("Default Proton Build")
            font.weight: Font.DemiBold
            font.pixelSize: theme.textSize - 1
            color: theme.foreground
        }
        AppComboBox {
            objectName: "protonCombo"
            Layout.fillWidth: true
            implicitHeight: 36
            fontSize: theme.textSize - 1
            accessibleLabel: qsTr("Default Proton Build")
            model: backend.protons
            textRole: "label"
            labelForItem: function(item) {
                void translator.language
                const lbl = (item && item.label) ? String(item.label) : ""
                return lbl === "umu-managed (UMU-Proton)" ? qsTr("umu-managed (UMU-Proton)") : lbl
            }
            currentIndex: {
                const cur = (backend.settings && backend.settings.proton) ? backend.settings.proton : ""
                for (let i = 0; i < backend.protons.length; ++i) {
                    if (backend.protons[i].value === cur)
                        return i
                }
                return 0
            }
            onActivated: function(idx) {
                backend.saveSetting("proton", backend.protons[idx].value)
            }
        }
    }

    Rectangle {
        Layout.fillWidth: true
        Layout.preferredHeight: 1
        color: theme.border
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: 12
        ColumnLayout {
            spacing: 2
            Label { text: qsTr("Vulkan GPUs"); font.weight: Font.DemiBold; font.pixelSize: theme.textSize - 1; color: theme.foreground }
            Label {
                text: qsTr("%Ln GPU(s) detected", "", Math.max(0, backend.gpus.length - 1))
                font.pixelSize: theme.textSize - 2
                color: theme.muted
            }
        }
        Item { Layout.fillWidth: true }
        AppButton {
            text: qsTr("Refresh GPUs")
            onClicked: backend.refreshGpus()
        }
    }

    ColumnLayout {
        Layout.fillWidth: true
        spacing: 2
        Label { text: qsTr("Upscaler"); font.weight: Font.DemiBold; font.pixelSize: theme.textSize - 1; color: theme.foreground }
        Label {
            text: backend.gamescopeInstalled
                  ? qsTr("Installed")
                  : qsTr("Not installed — run ./install.sh")
            wrapMode: Text.Wrap
            Layout.fillWidth: true
            font.pixelSize: theme.textSize - 2
            color: backend.gamescopeInstalled ? theme.success : theme.warning
        }
    }

    Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.border }

    Label { text: qsTr("Catalog & Providers"); font.weight: Font.DemiBold; font.pixelSize: theme.textSize - 1; color: theme.foreground }
    ColumnLayout {
        Layout.fillWidth: true
        spacing: 6
        Label {
            Layout.fillWidth: true
            text: qsTr("Priority: F95zone → Ryuugames → DLsite → Kimochi")
            font.pixelSize: theme.textSize - 2
            color: theme.muted
        }
        Flow {
            Layout.fillWidth: true
            spacing: 8
            CheckBox {
                objectName: "autoEnrichNewGamesCheck"
                text: qsTr("Auto-fetch metadata for new games")
                font.pixelSize: theme.textSize - 2
                checked: backend.autoEnrichNewGames
                onToggled: backend.autoEnrichNewGames = checked
            }
            CheckBox {
                objectName: "autoCheckUpdatesCheck"
                text: qsTr("Check for catalog updates on startup (every 12h)")
                font.pixelSize: theme.textSize - 2
                checked: backend.autoCheckUpdates
                onToggled: backend.autoCheckUpdates = checked
            }
            AppButton {
                compact: true
                iconName: "sparkles"
                enabled: !backend.catalogEnrichBusy
                text: backend.catalogEnrichBusy ? qsTr("Enriching…") : qsTr("Auto-fill Metadata")
                onClicked: backend.autoEnrichLibrary(false)
            }
        }
        Label {
            Layout.fillWidth: true
            text: backend.f95CookieConfigured
                  ? qsTr("F95zone session cookie saved.")
                  : qsTr("Optional F95zone session cookie for search and full metadata.")
            wrapMode: Text.Wrap
            font.pixelSize: theme.textSize - 2
            color: backend.f95CookieConfigured ? theme.success : theme.muted
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 6
            AppTextField {
                id: f95CookieField
                objectName: "f95CookieField"
                Layout.fillWidth: true
                implicitHeight: 32
                echoMode: TextInput.Password
                accessibleLabel: qsTr("F95zone session cookie")
                placeholderText: backend.f95CookieConfigured
                                 ? qsTr("Cookie saved — paste new value to replace")
                                 : qsTr("Paste F95zone Cookie header")
            }
            AppButton {
                text: qsTr("Save Cookie")
                enabled: f95CookieField.text.trim().length > 0
                onClicked: {
                    backend.saveF95Cookie(f95CookieField.text.trim())
                    f95CookieField.text = ""
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 6
            AppButton {
                objectName: "f95TestBtn"
                enabled: backend.f95CookieConfigured && !backend.f95TestBusy
                text: backend.f95TestBusy ? qsTr("Testing…") : qsTr("Test Connection")
                onClicked: backend.testF95Connection()
            }
            AppButton {
                ghost: true
                enabled: backend.f95CookieConfigured
                text: qsTr("Clear Cookie")
                onClicked: {
                    f95CookieField.text = ""
                    backend.clearF95Cookie()
                }
            }
            Label {
                Layout.fillWidth: true
                visible: backend.f95TestStatus.length > 0 || backend.f95TestError.length > 0
                elide: Text.ElideRight
                text: backend.f95TestError.length > 0 ? backend.f95TestError : backend.f95TestStatus
                font.pixelSize: theme.textSize - 2
                color: backend.f95TestError.length > 0 ? theme.danger : theme.success
            }
        }
    }

    Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.border }

    Label { text: qsTr("Updates & Downloads"); font.weight: Font.DemiBold; font.pixelSize: theme.textSize - 1; color: theme.foreground }
    GridLayout {
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        columns: settingsDialog.availableWidth < 460 ? 1 : 2
        columnSpacing: 10
        rowSpacing: 8
        Label { text: qsTr("Default install folder"); font.pixelSize: theme.textSize - 2; color: theme.muted }
        RowLayout {
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            spacing: 4
            AppTextField {
                objectName: "settingsInstallDirField"
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                implicitHeight: 32
                accessibleLabel: qsTr("Default install folder")
                placeholderText: qsTr("Same parent folder as each game")
                text: backend.settings.install_dir || ""
                onEditingFinished: {
                    if (!backend.saveSetting("install_dir", text.trim()))
                        text = backend.settings.install_dir || ""
                }
            }
            AppButton { text: qsTr("Browse…"); onClicked: backend.browseSettingDir("install_dir") }
            AppButton { text: qsTr("Clear"); onClicked: backend.saveSetting("install_dir", "") }
        }
        Label { text: qsTr("Download backend"); font.pixelSize: theme.textSize - 2; color: theme.muted }
        AppComboBox {
            objectName: "settingsDownloadBackendCombo"
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            implicitHeight: 32
            fontSize: theme.textSize - 2
            accessibleLabel: qsTr("Download backend")
            readonly property var items: [
                { value: "auto", label: qsTr("Auto (Built-in + Cascade)") },
                { value: "builtin", label: qsTr("Built-in segmented") },
                { value: "cascade", label: qsTr("Cascade CLI") }
            ]
            model: items
            textRole: "label"
            currentIndex: {
                const cur = backend.settings.download_backend || "auto"
                for (let i = 0; i < items.length; ++i)
                    if (items[i].value === cur) return i
                return 0
            }
            onActivated: function(idx) {
                if (idx >= 0 && idx < items.length)
                    backend.saveSetting("download_backend", items[idx].value)
            }
        }
    }

    Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.border }

    Label { text: qsTr("Runtime paths"); font.weight: Font.DemiBold; font.pixelSize: theme.textSize - 1; color: theme.foreground }
    GridLayout {
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        columns: settingsDialog.availableWidth < 460 ? 1 : 2
        columnSpacing: 10
        rowSpacing: 8
        Label { text: qsTr("Shared prefix"); font.pixelSize: theme.textSize - 2; color: theme.muted }
        RowLayout {
            Layout.fillWidth: true; Layout.minimumWidth: 0; spacing: 4
            AppTextField {
                objectName: "settingsPrefixField"
                Layout.fillWidth: true; Layout.minimumWidth: 0; implicitHeight: 32
                accessibleLabel: qsTr("Shared prefix")
                text: backend.settings.prefix || ""
                onEditingFinished: {
                    if (!backend.saveSetting("prefix", text.trim()))
                        text = backend.settings.prefix || ""
                }
            }
            AppButton { text: qsTr("Browse…"); onClicked: backend.browseSettingDir("prefix") }
            AppButton { text: qsTr("Clear"); onClicked: backend.saveSetting("prefix", "") }
        }
        Label { text: qsTr("Shader directory"); font.pixelSize: theme.textSize - 2; color: theme.muted }
        RowLayout {
            Layout.fillWidth: true; Layout.minimumWidth: 0; spacing: 4
            AppTextField {
                Layout.fillWidth: true; Layout.minimumWidth: 0; implicitHeight: 32
                accessibleLabel: qsTr("Shader directory")
                text: backend.settings.shader_dir || ""
                onEditingFinished: {
                    if (!backend.saveSetting("shader_dir", text.trim()))
                        text = backend.settings.shader_dir || ""
                }
            }
            AppButton { text: qsTr("Browse…"); onClicked: backend.browseSettingDir("shader_dir") }
            AppButton { text: qsTr("Clear"); onClicked: backend.saveSetting("shader_dir", "") }
        }
        Label { text: qsTr("Layer directory"); font.pixelSize: theme.textSize - 2; color: theme.muted }
        RowLayout {
            Layout.fillWidth: true; Layout.minimumWidth: 0; spacing: 4
            AppTextField {
                Layout.fillWidth: true; Layout.minimumWidth: 0; implicitHeight: 32
                accessibleLabel: qsTr("Layer directory")
                text: backend.settings.layer_dir || ""
                onEditingFinished: {
                    if (!backend.saveSetting("layer_dir", text.trim()))
                        text = backend.settings.layer_dir || ""
                }
            }
            AppButton { text: qsTr("Browse…"); onClicked: backend.browseSettingDir("layer_dir") }
            AppButton { text: qsTr("Clear"); onClicked: backend.saveSetting("layer_dir", "") }
        }
    }
    Label {
        Layout.fillWidth: true
        text: qsTr("Applies on next launch.")
        font.pixelSize: Math.max(10, theme.textSize - 3)
        color: theme.muted
    }
    Rectangle {
        objectName: "corruptStoresBanner"
        Layout.fillWidth: true
        visible: backend.corruptStores.length > 0
        implicitHeight: corruptLbl.implicitHeight + 16
        radius: theme.controlRadius
        color: Qt.rgba(theme.danger.r, theme.danger.g, theme.danger.b, 0.12)
        border.width: 1
        border.color: Qt.rgba(theme.danger.r, theme.danger.g, theme.danger.b, 0.45)
        Label {
            id: corruptLbl
            anchors.fill: parent
            anchors.margins: 8
            wrapMode: Text.Wrap
            text: qsTr("Corrupt files: %1. Restore a backup before saving.").arg(backend.corruptStores.join(", "))
            font.pixelSize: theme.textSize - 2
            color: theme.foreground
        }
    }
    Flow {
        Layout.fillWidth: true
        spacing: 6
        AppButton { text: qsTr("Open config folder"); onClicked: backend.openConfigFolder() }
        AppButton { text: qsTr("Open cache folder"); onClicked: backend.openCacheFolder() }
        AppButton {
            objectName: "restoreGamesBackupButton"
            text: qsTr("Restore games backup")
            onClicked: backend.restoreBackup("games")
        }
        AppButton {
            objectName: "restoreUpscaleBackupButton"
            text: qsTr("Restore upscale backup")
            onClicked: backend.restoreBackup("upscale")
        }
        AppButton {
            objectName: "restoreConfigBackupButton"
            text: qsTr("Restore config backup")
            onClicked: backend.restoreBackup("config")
        }
    }

    Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.border }

    Label { text: qsTr("Backup & Portability"); font.weight: Font.DemiBold; font.pixelSize: theme.textSize - 1; color: theme.foreground }
    CheckBox {
        objectName: "exportIncludeCoversCheck"
        text: qsTr("Include cached covers")
        font.pixelSize: theme.textSize - 2
        checked: settingsDialog.exportIncludeCovers
        onToggled: settingsDialog.exportIncludeCovers = checked
    }
    Flow {
        Layout.fillWidth: true
        spacing: 6
        AppButton {
            objectName: "exportLibraryBtn"
            enabled: !backend.portableBusy
            text: backend.portableBusy ? qsTr("Exporting…") : qsTr("Export Library…")
            onClicked: backend.exportLibraryZip(settingsDialog.exportIncludeCovers)
        }
        AppButton {
            enabled: !backend.portableBusy
            text: qsTr("Export CSV…")
            onClicked: backend.exportLibraryCsv()
        }
        AppButton {
            objectName: "importLibraryBtn"
            enabled: !backend.portableBusy
            text: qsTr("Import Library…")
            onClicked: backend.pickImportLibrary()
        }
    }

    }
}

Rectangle {
    id: settingsFooterDivider
    anchors.top: settingsFlick.bottom
    anchors.topMargin: 12
    width: settingsDialog.availableWidth
    height: 1
    color: theme.borderSubtle
}

RowLayout {
    id: settingsFooter
    anchors.top: settingsFooterDivider.bottom
    anchors.topMargin: 12
    width: settingsDialog.availableWidth
    LayoutMirroring.enabled: settingsDialog.rightToLeft
    LayoutMirroring.childrenInherit: true
    Item { Layout.fillWidth: true }
    AppButton {
        objectName: "settingsCloseButton"
        text: qsTr("Close")
        onClicked: settingsDialog.close()
    }
}
}

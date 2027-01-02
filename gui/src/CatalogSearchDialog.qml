import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Dialog {
    id: searchDialog
    objectName: "catalogSearchDialog"
    modal: true
    focus: true
    anchors.centerIn: Overlay.overlay
    width: Math.min(Overlay.overlay ? Overlay.overlay.width - 40 : 680, 680)
    height: Math.min(Overlay.overlay ? Overlay.overlay.height - 40 : 600, 600)
    padding: 18
    property bool rightToLeft: false
    LayoutMirroring.enabled: rightToLeft
    LayoutMirroring.childrenInherit: true

    property string queryText: ""
    property bool useVndb: true
    property bool useDlsite: true
    property bool useRyuugames: true
    property bool useKimochi: true
    property bool useF95: backend.f95CookieConfigured
    property int selectedIndex: -1

    property bool applyTitle: false
    property bool applyCover: true
    property bool promoteIcon: false
    property bool applyDevStatus: true
    property bool applyVersion: true
    property bool applyDeveloper: true
    property bool applyTags: false
    property bool applySynopsis: true

    function openWithQuery(q) {
        const cat = backend.selectedGame.catalog || {}
        queryText = q || cat.preferred_title || (backend.selectedGame.name || "")
        selectedIndex = -1
        useF95 = backend.f95CookieConfigured
        open()
        queryField.forceActiveFocus()
    }

    function runSearch() {
        const raw = queryText.trim()
        if (raw.length === 0)
            return
        selectedIndex = -1
        if (raw.startsWith("https://") || raw.startsWith("http://")
            || /^(?:RJ|VJ|BJ)\d{6,8}$/i.test(raw) || /^v\d+$/i.test(raw)) {
            backend.lookupCatalogMetadata(raw, "")
            return
        }
        const provs = []
        if (useF95) provs.push("f95zone")
        if (useRyuugames) provs.push("ryuugames")
        if (useDlsite) provs.push("dlsite")
        if (useKimochi) provs.push("kimochi")
        if (useVndb) provs.push("vndb")
        backend.searchCatalogMetadata(raw, provs)
    }

    onClosed: backend.cancelCatalogSearch()

    background: Rectangle {
        radius: theme.panelRadius
        color: theme.surfaceElevated
        border.width: 1
        border.color: theme.borderStrong
    }

    contentItem: ColumnLayout {
        spacing: 10

        RowLayout {
            Layout.fillWidth: true
            Label {
                Layout.fillWidth: true
                text: qsTr("Search Metadata")
                font.pixelSize: theme.textSize + 3
                font.weight: Font.DemiBold
                color: theme.foreground
            }
            AppButton {
                ghost: true
                compact: true
                iconName: "x"
                text: qsTr("Close")
                onClicked: searchDialog.close()
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            AppTextField {
                id: queryField
                Layout.fillWidth: true
                implicitHeight: 34
                accessibleLabel: qsTr("Search title, ID, or URL")
                placeholderText: qsTr("Title, RJ/VJ/BJ code, VNDB ID, or direct URL")
                text: searchDialog.queryText
                onTextEdited: searchDialog.queryText = text
                onAccepted: searchDialog.runSearch()
            }
            AppButton {
                primary: true
                iconName: "search"
                enabled: !backend.catalogSearchBusy && searchDialog.queryText.trim().length > 0
                text: backend.catalogSearchBusy ? qsTr("Searching…") : qsTr("Search")
                onClicked: searchDialog.runSearch()
            }
        }

        Flow {
            Layout.fillWidth: true
            spacing: 12
            CheckBox {
                text: backend.f95CookieConfigured ? "F95zone" : qsTr("F95zone (no cookie)")
                enabled: backend.f95CookieConfigured
                checked: searchDialog.useF95
                onToggled: searchDialog.useF95 = checked
            }
            CheckBox { text: "Ryuugames"; checked: searchDialog.useRyuugames; onToggled: searchDialog.useRyuugames = checked }
            CheckBox { text: "DLsite"; checked: searchDialog.useDlsite; onToggled: searchDialog.useDlsite = checked }
            CheckBox { text: "Kimochi"; checked: searchDialog.useKimochi; onToggled: searchDialog.useKimochi = checked }
            CheckBox { text: "VNDB"; checked: searchDialog.useVndb; onToggled: searchDialog.useVndb = checked }
        }

        Label {
            Layout.fillWidth: true
            visible: backend.catalogSearchError.length > 0
            wrapMode: Text.Wrap
            text: backend.catalogSearchError
            font.pixelSize: theme.textSize - 2
            color: theme.warning
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            radius: theme.controlRadius
            color: theme.surfaceRecessed
            border.width: 1
            border.color: theme.borderSubtle
            clip: true

            ListView {
                id: resultsList
                anchors.fill: parent
                anchors.margins: 6
                spacing: 6
                model: backend.catalogSearchResults
                ScrollBar.vertical: AppScrollBar {}

                delegate: Rectangle {
                    required property var modelData
                    required property int index
                    readonly property bool picked: index === searchDialog.selectedIndex
                    width: ListView.view ? ListView.view.width - 6 : 0
                    implicitHeight: resRow.implicitHeight + 14
                    radius: theme.controlRadius
                    color: picked
                           ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.14)
                           : (resHover.hovered ? theme.surfaceHover : theme.surface)
                    border.width: picked ? 1.5 : 1
                    border.color: picked ? theme.accent : theme.borderSubtle

                    RowLayout {
                        id: resRow
                        anchors.fill: parent
                        anchors.margins: 7
                        spacing: 10

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 2
                            Label {
                                Layout.fillWidth: true
                                text: modelData.title || modelData.id || ""
                                elide: Text.ElideRight
                                font.pixelSize: theme.textSize - 1
                                font.weight: Font.DemiBold
                                color: theme.foreground
                            }
                            Label {
                                Layout.fillWidth: true
                                text: {
                                    const parts = [modelData.provider || ""]
                                    if (modelData.id) parts.push(modelData.id)
                                    if (modelData.developer) parts.push(modelData.developer)
                                    if (modelData.version) parts.push(modelData.version)
                                    if (modelData.dev_status && modelData.dev_status !== "unknown")
                                        parts.push(modelData.dev_status)
                                    return parts.join(" · ")
                                }
                                elide: Text.ElideRight
                                font.pixelSize: Math.max(10, theme.textSize - 3)
                                color: theme.muted
                            }
                        }

                        AppButton {
                            compact: true
                            primary: picked
                            text: picked ? qsTr("Selected") : qsTr("Select")
                            onClicked: searchDialog.selectedIndex = index
                        }
                    }

                    HoverHandler { id: resHover; cursorShape: Qt.PointingHandCursor }
                    TapHandler { onTapped: searchDialog.selectedIndex = index }
                }
            }

            Label {
                anchors.centerIn: parent
                visible: !backend.catalogSearchBusy && backend.catalogSearchResults.length === 0
                text: qsTr("No results found.")
                font.pixelSize: theme.textSize - 1
                color: theme.muted
            }
            Label {
                anchors.centerIn: parent
                visible: backend.catalogSearchBusy
                text: qsTr("Searching providers…")
                font.pixelSize: theme.textSize - 1
                color: theme.textSecondary
            }
        }

        // Selective apply checkboxes
        Flow {
            Layout.fillWidth: true
            spacing: 10
            CheckBox { text: qsTr("Title"); checked: searchDialog.applyTitle; onToggled: searchDialog.applyTitle = checked }
            CheckBox { text: qsTr("Cover"); checked: searchDialog.applyCover; onToggled: searchDialog.applyCover = checked }
            CheckBox {
                text: qsTr("Use as Icon")
                enabled: searchDialog.applyCover
                checked: searchDialog.promoteIcon
                onToggled: searchDialog.promoteIcon = checked
            }
            CheckBox { text: qsTr("Game Status"); checked: searchDialog.applyDevStatus; onToggled: searchDialog.applyDevStatus = checked }
            CheckBox { text: qsTr("Version"); checked: searchDialog.applyVersion; onToggled: searchDialog.applyVersion = checked }
            CheckBox { text: qsTr("Developer"); checked: searchDialog.applyDeveloper; onToggled: searchDialog.applyDeveloper = checked }
            CheckBox { text: qsTr("Tags"); checked: searchDialog.applyTags; onToggled: searchDialog.applyTags = checked }
            CheckBox { text: qsTr("Synopsis"); checked: searchDialog.applySynopsis; onToggled: searchDialog.applySynopsis = checked }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Item { Layout.fillWidth: true }
            AppButton {
                text: qsTr("Cancel")
                onClicked: searchDialog.close()
            }
            AppButton {
                objectName: "applyMetadataButton"
                primary: true
                enabled: searchDialog.selectedIndex >= 0 && searchDialog.selectedIndex < backend.catalogSearchResults.length
                text: qsTr("Apply Selected")
                onClicked: {
                    const cand = backend.catalogSearchResults[searchDialog.selectedIndex]
                    backend.applyCatalogMetadata(cand, {
                        title: searchDialog.applyTitle,
                        cover: searchDialog.applyCover,
                        promoteIcon: searchDialog.promoteIcon,
                        devStatus: searchDialog.applyDevStatus,
                        version: searchDialog.applyVersion,
                        developer: searchDialog.applyDeveloper,
                        tags: searchDialog.applyTags,
                        synopsis: searchDialog.applySynopsis
                    })
                    searchDialog.close()
                }
            }
        }
    }
}

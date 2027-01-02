import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: pane
    objectName: "catalogPane"

    property var curGame: backend.selectedGame || ({})
    property var cat: curGame.catalog || ({})
    property bool narrow: width < 840
    readonly property bool compactCard: (narrow ? catCol.width : Math.max(0, (catCol.width - 14) / 2)) < 380
    property string tagDraft: ""
    property string sourceRefDraft: ""
    property string sourceProviderDraft: "auto"
    property string notesDraft: ""
    property string notesGid: ""
    property string devDraft: ""
    property string instVerDraft: ""
    property string latVerDraft: ""
    property string relDateDraft: ""
    property string updDateDraft: ""
    property string synopsisDraft: ""
    property string prefTitleDraft: ""
    property bool loadingFields: false

    signal openSearchRequested(string initialQuery)
    signal archiveRequested()
    signal openUpdateRequested()
    signal tagFilterRequested(string tag)

    readonly property bool isArchived: Boolean(cat && cat.archived === "1")
    readonly property bool updateAvailable: Boolean(cat && cat.update_available)
    readonly property bool updateIgnored: !updateAvailable
                                          && Boolean(cat && cat.ignored_version && cat.latest_version
                                                     && String(cat.ignored_version).trim().toLowerCase() === String(cat.latest_version).trim().toLowerCase())
    readonly property int curRating: cat && cat.rating !== undefined ? Math.max(0, Math.min(5, Number(cat.rating))) : 0
    property var tagsModel: []
    property string tagsSig: ""
    property bool tagsExpanded: false
    property var sourcesModel: []
    property string sourcesSig: ""
    property bool draftsDirty: false
    readonly property var curTags: tagsModel
    readonly property var visibleTags: (tagsExpanded || tagsModel.length <= 10) ? tagsModel : tagsModel.slice(0, 10)
    readonly property int hiddenTagCount: Math.max(0, tagsModel.length - visibleTags.length)
    readonly property var curSources: sourcesModel

    function toJsArray(seq) {
        if (!seq || typeof seq === "string")
            return []
        const len = Number(seq.length)
        if (!isFinite(len) || len <= 0)
            return []
        const out = []
        for (let i = 0; i < len; ++i)
            out.push(seq[i])
        return out
    }

    function syncDrafts() {
        const g = curGame || ({})
        const c = (g && g.catalog) ? g.catalog : ({})
        const nextGid = g.gid || ""
        const switchedGid = (nextGid !== notesGid)
        loadingFields = true
        notesGid = nextGid
        notesDraft = c.notes || ""
        devDraft = c.developer || ""
        instVerDraft = c.installed_version || ""
        latVerDraft = c.latest_version || ""
        relDateDraft = c.release_date || ""
        updDateDraft = c.updated_date || ""
        synopsisDraft = c.synopsis || ""
        prefTitleDraft = c.preferred_title || ""
        if (switchedGid)
            tagsExpanded = false
        const rawTags = toJsArray(c.tags)
        const nextTagsSig = nextGid + "|" + rawTags.join("\x1f")
        if (nextTagsSig !== tagsSig) {
            tagsSig = nextTagsSig
            tagsModel = rawTags
        }
        const rawSources = toJsArray(c.sources)
        const nextSourcesSig = nextGid + "|" + rawSources.map(function(s) {
            return [s.provider || "", s.id || "", s.url || "", s.title || "", s.version || "", s.dev_status || ""].join("\x1e")
        }).join("\x1f")
        if (nextSourcesSig !== sourcesSig) {
            sourcesSig = nextSourcesSig
            sourcesModel = rawSources
        }
        draftsDirty = false
        loadingFields = false
    }

    function providerLabel(id) {
        if (id === "f95zone") return "F95zone"
        if (id === "vndb") return "VNDB"
        if (id === "dlsite") return "DLsite"
        if (id === "ryuugames") return "Ryuugames"
        if (id === "kimochi") return "Kimochi"
        return qsTr("Manual")
    }

    function devStatusLabel(id) {
        if (id === "ongoing") return qsTr("Ongoing")
        if (id === "completed") return qsTr("Completed")
        if (id === "on_hold") return qsTr("On Hold")
        if (id === "abandoned") return qsTr("Abandoned")
        return qsTr("Unknown")
    }

    function hasAnyUpdatableSource() {
        for (let i = 0; i < curSources.length; ++i) {
            const p = String(curSources[i].provider || "").toLowerCase()
            if (p === "f95zone" || p === "ryuugames" || p === "dlsite")
                return true
        }
        return false
    }

    function flushNotes() {
        notesTimer.stop()
        if (!pane.loadingFields && pane.notesGid) {
            backend.updateCatalogFieldForGid(pane.notesGid, "notes", pane.notesDraft)
        }
    }

    function flushDrafts() {
        if (pane.loadingFields || !pane.notesGid)
            return
        if (notesTimer.running)
            flushNotes()
        const syn = pane.synopsisDraft
        if (syn !== String(pane.cat.synopsis || ""))
            backend.updateCatalogFieldForGid(pane.notesGid, "synopsis", syn)
        const iv = pane.instVerDraft.trim()
        if (iv !== String(pane.cat.installed_version || ""))
            backend.updateCatalogFieldForGid(pane.notesGid, "installed_version", iv)
        const lv = pane.latVerDraft.trim()
        if (lv !== String(pane.cat.latest_version || ""))
            backend.updateCatalogFieldForGid(pane.notesGid, "latest_version", lv)
        const dv = pane.devDraft.trim()
        if (dv !== String(pane.cat.developer || ""))
            backend.updateCatalogFieldForGid(pane.notesGid, "developer", dv)
        const rd = pane.relDateDraft.trim()
        if (rd !== String(pane.cat.release_date || ""))
            backend.updateCatalogFieldForGid(pane.notesGid, "release_date", rd)
        const ud = pane.updDateDraft.trim()
        if (ud !== String(pane.cat.updated_date || ""))
            backend.updateCatalogFieldForGid(pane.notesGid, "updated_date", ud)
    }

    onCurGameChanged: {
        const nextGid = curGame.gid || ""
        if (nextGid !== notesGid)
            flushDrafts()
        if (!pane.visible) {
            draftsDirty = true
            return
        }
        if (nextGid !== notesGid || (!notesArea.activeFocus && !synopsisArea.activeFocus))
            syncDrafts()
    }
    onVisibleChanged: {
        if (visible && draftsDirty)
            syncDrafts()
    }
    Component.onCompleted: {
        if (visible)
            syncDrafts()
        else
            draftsDirty = true
    }

    Timer {
        id: notesTimer
        interval: 600
        repeat: false
        onTriggered: {
            if (!pane.loadingFields && pane.notesGid)
                backend.updateCatalogFieldForGid(pane.notesGid, "notes", pane.notesDraft)
        }
    }

    Flickable {
        id: catFlick
        anchors.fill: parent
        contentWidth: width
        contentHeight: catCol.implicitHeight + 28
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: AppScrollBar { id: catSb }

        ColumnLayout {
            id: catCol
            x: pane.narrow ? 14 : 20
            y: 14
            width: Math.max(0, catFlick.width - (pane.narrow ? 28 : 40) - catSb.gutter)
            spacing: 14

            // --- Action toolbar ---
            Flow {
                Layout.fillWidth: true
                spacing: 8

                AppButton {
                    objectName: "catalogDetectLocalBtn"
                    iconName: "cpu"
                    enabled: !pane.isArchived && !backend.catalogLocalBusy && Boolean(pane.curGame.gid)
                    text: backend.catalogLocalBusy ? qsTr("Detecting…") : qsTr("Detect Local")
                    onClicked: backend.detectLocalCatalog()
                }

                AppButton {
                    objectName: "catalogAutoEnrichBtn"
                    iconName: "sparkles"
                    enabled: !backend.catalogEnrichBusy && Boolean(pane.curGame.gid)
                    text: backend.catalogEnrichBusy ? qsTr("Enriching…") : qsTr("Auto-fill")
                    onClicked: backend.autoEnrichGame(pane.curGame.gid || "")
                }

                AppButton {
                    objectName: "catalogSearchBtn"
                    primary: true
                    iconName: "search"
                    enabled: Boolean(pane.curGame.gid)
                    text: qsTr("Search Metadata…")
                    onClicked: {
                        const q = pane.prefTitleDraft.trim().length > 0
                                  ? pane.prefTitleDraft.trim()
                                  : (pane.curGame.name || "")
                        pane.openSearchRequested(q)
                    }
                }

                AppButton {
                    objectName: "catalogCheckUpdatesBtn"
                    iconName: "refresh"
                    enabled: pane.hasAnyUpdatableSource() && !backend.catalogUpdatesBusy
                    text: backend.catalogUpdatesBusy ? qsTr("Checking…") : qsTr("Check Updates")
                    tooltip: pane.hasAnyUpdatableSource() ? "" : qsTr("Link an F95zone, Ryuugames, or DLsite source first.")
                    onClicked: backend.checkCatalogUpdates(pane.curGame.gid || "")
                }

                AppButton {
                    objectName: "catalogArchiveBtn"
                    iconName: "archive"
                    enabled: Boolean(pane.curGame.gid)
                    text: pane.isArchived ? qsTr("Link Folder…") : qsTr("Archive")
                    onClicked: {
                        if (pane.isArchived)
                            backend.linkFolderToSelected()
                        else if (pane.curGame.hasLocalFolder)
                            pane.archiveRequested()
                        else
                            backend.archiveSelectedGame(true, false)
                    }
                }
            }

            // --- Two-column operational grid ---
            GridLayout {
                Layout.fillWidth: true
                columns: pane.narrow ? 1 : 2
                columnSpacing: 14
                rowSpacing: 14

                // =========================================================
                // Left Card: Personal Tracking
                // =========================================================
                Rectangle {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    Layout.preferredWidth: pane.narrow ? -1 : 1
                    Layout.alignment: Qt.AlignTop
                    implicitHeight: personalCol.implicitHeight + 28
                    radius: theme.panelRadius
                    color: theme.surface
                    border.width: 1
                    border.color: theme.border
                    clip: true

                    ColumnLayout {
                        id: personalCol
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 14
                        spacing: 12

                        Label {
                            text: qsTr("My Tracking")
                            font.pixelSize: theme.textSize + 1
                            font.weight: Font.DemiBold
                            color: theme.foreground
                        }

                        // My Status
                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            spacing: 4
                            Label {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                text: qsTr("My Status")
                                font.pixelSize: theme.textSize - 2
                                color: theme.muted
                            }
                            AppComboBox {
                                objectName: "catalogUserStatusCombo"
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                implicitHeight: 34
                                fontSize: theme.textSize - 1
                                accessibleLabel: qsTr("My Status")
                                readonly property var items: [
                                    { value: "none", label: qsTr("Unset") },
                                    { value: "backlog", label: qsTr("Backlog") },
                                    { value: "playing", label: qsTr("Playing") },
                                    { value: "waiting_update", label: qsTr("Waiting for Update") },
                                    { value: "on_hold", label: qsTr("On Hold") },
                                    { value: "completed", label: qsTr("Completed") },
                                    { value: "dropped", label: qsTr("Dropped") }
                                ]
                                model: items
                                textRole: "label"
                                currentIndex: {
                                    const cur = pane.cat.user_status || "none"
                                    for (let i = 0; i < items.length; ++i)
                                        if (items[i].value === cur) return i
                                    return 0
                                }
                                onActivated: function(idx) {
                                    if (idx >= 0 && idx < items.length)
                                        backend.updateCatalogField("user_status", items[idx].value)
                                }
                            }
                        }

                        // Favorite + Rating
                        Flow {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            spacing: 12

                            RowLayout {
                                spacing: 8
                                Label {
                                    text: qsTr("Favorite")
                                    font.pixelSize: theme.textSize - 1
                                    color: theme.foreground
                                }
                                AppSwitch {
                                    objectName: "catalogFavoriteSwitch"
                                    label: qsTr("Favorite")
                                    checked: pane.cat.favorite === "1"
                                    onToggled: function(val) {
                                        backend.updateCatalogField("favorite", val ? "1" : "0")
                                    }
                                }
                            }

                            Row {
                                spacing: 2
                                Repeater {
                                    model: 5
                                    Item {
                                        required property int index
                                        readonly property int starVal: index + 1
                                        readonly property bool filled: pane.curRating >= starVal
                                        width: 24
                                        height: 24
                                        activeFocusOnTab: true
                                        Accessible.role: Accessible.Button
                                        Accessible.name: qsTr("Rate %1 of 5").arg(starVal)
                                        Accessible.focusable: true
                                        Keys.onReturnPressed: backend.updateCatalogField("rating", pane.curRating === starVal ? 0 : starVal)
                                        Keys.onSpacePressed: backend.updateCatalogField("rating", pane.curRating === starVal ? 0 : starVal)

                                        Rectangle {
                                            anchors.fill: parent
                                            radius: 4
                                            color: starHover.hovered ? theme.surfaceHover : "transparent"
                                            border.width: parent.activeFocus ? 1 : 0
                                            border.color: theme.accent
                                            AppIcon {
                                                anchors.centerIn: parent
                                                name: parent.parent.filled ? "star-filled" : "star"
                                                size: 16
                                                color: parent.parent.filled ? theme.warning : theme.muted
                                            }
                                        }
                                        HoverHandler { id: starHover; cursorShape: Qt.PointingHandCursor }
                                        TapHandler {
                                            onTapped: backend.updateCatalogField("rating", pane.curRating === starVal ? 0 : starVal)
                                        }
                                    }
                                }
                            }
                        }

                        // Tags
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 6
                            Label {
                                text: qsTr("Tags")
                                font.pixelSize: theme.textSize - 2
                                color: theme.muted
                            }
                            Flow {
                                Layout.fillWidth: true
                                visible: pane.curTags.length > 0
                                spacing: 6
                                Repeater {
                                    model: pane.visibleTags
                                    Rectangle {
                                        required property var modelData
                                        required property int index
                                        implicitWidth: tagRow.implicitWidth + 14
                                        implicitHeight: 24
                                        radius: 12
                                        color: theme.surfaceRecessed
                                        border.width: 1
                                        border.color: theme.borderStrong

                                        Row {
                                            id: tagRow
                                            anchors.centerIn: parent
                                            spacing: 5
                                            Label {
                                                anchors.verticalCenter: parent.verticalCenter
                                                text: String(modelData)
                                                font.pixelSize: Math.max(10, theme.textSize - 3)
                                                color: tagFilterHover.hovered ? theme.accent : theme.foreground
                                                activeFocusOnTab: true
                                                Accessible.role: Accessible.Button
                                                Accessible.name: qsTr("Filter by tag %1").arg(String(modelData))
                                                HoverHandler { id: tagFilterHover; cursorShape: Qt.PointingHandCursor }
                                                TapHandler { onTapped: pane.tagFilterRequested(String(modelData)) }
                                                Keys.onReturnPressed: function(ev) { pane.tagFilterRequested(String(modelData)); ev.accepted = true }
                                                Keys.onSpacePressed: function(ev) { pane.tagFilterRequested(String(modelData)); ev.accepted = true }
                                            }
                                            Item {
                                                width: 14
                                                height: 14
                                                anchors.verticalCenter: parent.verticalCenter
                                                activeFocusOnTab: true
                                                Accessible.role: Accessible.Button
                                                Accessible.name: qsTr("Remove tag %1").arg(String(modelData))
                                                AppIcon {
                                                    anchors.centerIn: parent
                                                    name: "x"
                                                    size: 10
                                                    color: rmTagHover.hovered ? theme.danger : theme.muted
                                                }
                                                HoverHandler { id: rmTagHover; cursorShape: Qt.PointingHandCursor }
                                                TapHandler {
                                                    onTapped: {
                                                        const next = pane.curTags.slice()
                                                        next.splice(index, 1)
                                                        backend.updateCatalogField("tags", next)
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                                Rectangle {
                                    visible: pane.tagsModel.length > 10
                                    implicitWidth: moreTagLbl.implicitWidth + 14
                                    implicitHeight: 24
                                    radius: 12
                                    color: moreTagHover.hovered ? theme.surfaceHover : theme.surfaceElevated
                                    border.width: 1
                                    border.color: theme.borderStrong
                                    Label {
                                        id: moreTagLbl
                                        anchors.centerIn: parent
                                        text: pane.tagsExpanded
                                              ? qsTr("Show less")
                                              : qsTr("+%1 more").arg(pane.hiddenTagCount)
                                        font.pixelSize: Math.max(10, theme.textSize - 3)
                                        color: theme.accent
                                    }
                                    HoverHandler { id: moreTagHover; cursorShape: Qt.PointingHandCursor }
                                    TapHandler { onTapped: pane.tagsExpanded = !pane.tagsExpanded }
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                spacing: 6
                                AppTextField {
                                    objectName: "catalogTagInput"
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    implicitHeight: 32
                                    accessibleLabel: qsTr("Add tag")
                                    placeholderText: qsTr("Add tag…")
                                    text: pane.tagDraft
                                    onTextEdited: pane.tagDraft = text
                                    onAccepted: {
                                        const t = pane.tagDraft.trim()
                                        if (t.length === 0) return
                                        const next = pane.curTags.slice()
                                        next.push(t)
                                        backend.updateCatalogField("tags", next)
                                        pane.tagDraft = ""
                                    }
                                }
                                AppButton {
                                    text: qsTr("Add")
                                    enabled: pane.tagDraft.trim().length > 0
                                    onClicked: {
                                        const t = pane.tagDraft.trim()
                                        if (t.length === 0) return
                                        const next = pane.curTags.slice()
                                        next.push(t)
                                        backend.updateCatalogField("tags", next)
                                        pane.tagDraft = ""
                                    }
                                }
                            }
                        }

                        // Notes
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            Label {
                                text: qsTr("Notes")
                                font.pixelSize: theme.textSize - 2
                                color: theme.muted
                            }
                            Rectangle {
                                Layout.fillWidth: true
                                implicitHeight: 112
                                radius: theme.controlRadius
                                color: theme.surfaceRecessed
                                border.width: notesArea.activeFocus ? 1.5 : 1
                                border.color: notesArea.activeFocus ? theme.accent : theme.borderStrong

                                ScrollView {
                                    anchors.fill: parent
                                    anchors.margins: 4
                                    clip: true
                                    TextArea {
                                        id: notesArea
                                        objectName: "catalogNotesArea"
                                        wrapMode: TextEdit.Wrap
                                        font.pixelSize: theme.textSize - 1
                                        color: theme.foreground
                                        selectionColor: theme.accent
                                        selectedTextColor: theme.accentForeground
                                        placeholderText: qsTr("Progress, routes finished, or reminders…")
                                        placeholderTextColor: theme.muted
                                        background: null
                                        text: pane.notesDraft
                                        onTextChanged: {
                                            if (pane.loadingFields) return
                                            pane.notesDraft = text
                                            notesTimer.restart()
                                        }
                                        onActiveFocusChanged: {
                                            if (!activeFocus && notesTimer.running) {
                                                pane.flushNotes()
                                            }
                                        }
                                    }
                                }
                            }
                        }

                        // Local state footer
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            Rectangle {
                                width: 8; height: 8; radius: 4
                                color: pane.isArchived ? theme.muted : theme.success
                            }
                            Label {
                                Layout.fillWidth: true
                                text: pane.isArchived ? qsTr("Archived — no local folder.") : qsTr("Installed")
                                font.pixelSize: theme.textSize - 2
                                color: pane.isArchived ? theme.textSecondary : theme.foreground
                            }
                        }
                    }
                }

                // =========================================================
                // Right Card: Game Sheet (Dev Metadata + Cover)
                // =========================================================
                Rectangle {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    Layout.preferredWidth: pane.narrow ? -1 : 1
                    Layout.alignment: Qt.AlignTop
                    implicitHeight: sheetCol.implicitHeight + 28
                    radius: theme.panelRadius
                    color: theme.surface
                    border.width: 1
                    border.color: theme.border
                    clip: true

                    ColumnLayout {
                        id: sheetCol
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 14
                        spacing: 12

                        Label {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            text: qsTr("Game Sheet")
                            font.pixelSize: theme.textSize + 1
                            font.weight: Font.DemiBold
                            color: theme.foreground
                        }

                        // Cover preview (uncropped, aspect-adaptive) + actions
                        GridLayout {
                            id: coverSection
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            readonly property bool hasCover: Boolean(pane.cat.coverUrl && pane.cat.coverUrl.length > 0)
                            readonly property real coverRatio: (coverImg.status === Image.Ready && coverImg.implicitHeight > 0)
                                                               ? (coverImg.implicitWidth / coverImg.implicitHeight)
                                                               : 1.777
                            readonly property bool coverIsPortrait: hasCover && coverImg.status === Image.Ready && coverRatio < 1.15
                            readonly property bool coverSideBySide: coverIsPortrait && !pane.compactCard
                            columns: coverSideBySide ? 2 : 1
                            columnSpacing: 12
                            rowSpacing: 10

                            Rectangle {
                                id: coverFrame
                                objectName: "catalogCoverFrame"
                                Layout.fillWidth: !coverSection.coverSideBySide
                                Layout.minimumWidth: 0
                                Layout.preferredWidth: coverSection.coverSideBySide
                                                       ? Math.round(Math.max(116, Math.min(190, 190 * coverSection.coverRatio)))
                                                       : -1
                                Layout.preferredHeight: coverSection.coverSideBySide
                                                        ? 190
                                                        : (coverSection.hasCover
                                                           ? Math.round(Math.max(110, Math.min(280, Math.max(200, width) / Math.max(0.65, coverSection.coverRatio))))
                                                           : 108)
                                Layout.alignment: coverSection.coverSideBySide ? Qt.AlignTop : Qt.AlignHCenter
                                radius: theme.controlRadius
                                color: theme.surfaceRecessed
                                border.width: 1
                                border.color: theme.borderStrong
                                clip: true

                                Image {
                                    id: coverImg
                                    objectName: "catalogCoverImage"
                                    anchors.fill: parent
                                    source: pane.visible ? (pane.cat.coverUrl || "") : ""
                                    sourceSize.width: 1024
                                    fillMode: Image.PreserveAspectFit
                                    asynchronous: true
                                    cache: true
                                    smooth: true
                                    mipmap: true
                                    visible: status === Image.Ready
                                }
                                AppIcon {
                                    anchors.centerIn: parent
                                    visible: !coverSection.hasCover
                                    name: "image"
                                    size: 28
                                    color: theme.muted
                                }
                            }

                            ColumnLayout {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                Layout.alignment: coverSection.coverSideBySide ? Qt.AlignVCenter : Qt.AlignLeft
                                spacing: 8
                                Label {
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    text: pane.prefTitleDraft.length > 0 ? pane.prefTitleDraft : (pane.curGame.name || "")
                                    wrapMode: Text.Wrap
                                    maximumLineCount: 2
                                    elide: Text.ElideRight
                                    font.pixelSize: theme.textSize
                                    font.weight: Font.DemiBold
                                    color: theme.foreground
                                }
                                Flow {
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    spacing: 6
                                    AppButton {
                                        iconName: "image"
                                        text: qsTr("Choose Cover…")
                                        onClicked: backend.browseCatalogCover()
                                    }
                                    AppButton {
                                        iconName: "bookmark"
                                        enabled: coverSection.hasCover
                                        text: qsTr("Use as Icon")
                                        onClicked: backend.promoteCoverToIcon("")
                                    }
                                    AppButton {
                                        objectName: "catalogInstallUpdateBtn"
                                        iconName: "download"
                                        enabled: Boolean(pane.curGame.gid)
                                        text: pane.isArchived ? qsTr("Install…") : qsTr("Update…")
                                        onClicked: pane.openUpdateRequested()
                                    }
                                }
                            }
                        }

                        // Dev Status
                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            spacing: 4
                            Label {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                text: qsTr("Game Status")
                                font.pixelSize: theme.textSize - 2
                                color: theme.muted
                            }
                            AppComboBox {
                                objectName: "catalogDevStatusCombo"
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                implicitHeight: 34
                                fontSize: theme.textSize - 1
                                accessibleLabel: qsTr("Game Status")
                                readonly property var items: [
                                    { value: "unknown", label: qsTr("Unknown") },
                                    { value: "ongoing", label: qsTr("Ongoing") },
                                    { value: "completed", label: qsTr("Completed") },
                                    { value: "on_hold", label: qsTr("On Hold") },
                                    { value: "abandoned", label: qsTr("Abandoned") }
                                ]
                                model: items
                                textRole: "label"
                                currentIndex: {
                                    const cur = pane.cat.dev_status || "unknown"
                                    for (let i = 0; i < items.length; ++i)
                                        if (items[i].value === cur) return i
                                    return 0
                                }
                                onActivated: function(idx) {
                                    if (idx >= 0 && idx < items.length)
                                        backend.updateCatalogField("dev_status", items[idx].value)
                                }
                            }
                        }

                        // Versions
                        GridLayout {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            columns: pane.compactCard ? 1 : 2
                            columnSpacing: 8
                            rowSpacing: 8

                            ColumnLayout {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                spacing: 4
                                Label { text: qsTr("Installed Version"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                                AppTextField {
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    implicitHeight: 32
                                    accessibleLabel: qsTr("Installed Version")
                                    placeholderText: "v1.0"
                                    text: pane.instVerDraft
                                    onTextEdited: pane.instVerDraft = text
                                    onEditingFinished: {
                                        const v = pane.instVerDraft.trim()
                                        if (pane.notesGid && v !== (pane.cat.installed_version || ""))
                                            backend.updateCatalogFieldForGid(pane.notesGid, "installed_version", v)
                                    }
                                }
                            }
                            ColumnLayout {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                spacing: 4
                                Label { text: qsTr("Latest Version"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                                AppTextField {
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    implicitHeight: 32
                                    accessibleLabel: qsTr("Latest Version")
                                    placeholderText: "v1.1"
                                    text: pane.latVerDraft
                                    onTextEdited: pane.latVerDraft = text
                                    onEditingFinished: {
                                        const v = pane.latVerDraft.trim()
                                        if (pane.notesGid && v !== (pane.cat.latest_version || ""))
                                            backend.updateCatalogFieldForGid(pane.notesGid, "latest_version", v)
                                    }
                                }
                            }
                        }

                        Flow {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            visible: pane.updateAvailable
                            spacing: 8
                            Rectangle {
                                implicitWidth: updLbl.implicitWidth + 14
                                implicitHeight: 24
                                radius: 12
                                color: Qt.rgba(theme.warning.r, theme.warning.g, theme.warning.b, 0.16)
                                border.width: 1
                                border.color: Qt.rgba(theme.warning.r, theme.warning.g, theme.warning.b, 0.5)
                                Label {
                                    id: updLbl
                                    anchors.centerIn: parent
                                    text: qsTr("Update Available")
                                    font.pixelSize: Math.max(10, theme.textSize - 3)
                                    font.weight: Font.DemiBold
                                    color: theme.warning
                                }
                            }
                            AppButton {
                                objectName: "catalogUpdateBtn"
                                primary: true
                                compact: true
                                iconName: "download"
                                text: qsTr("Update…")
                                onClicked: pane.openUpdateRequested()
                            }
                            AppButton {
                                objectName: "catalogIgnoreUpdateBtn"
                                compact: true
                                ghost: true
                                text: qsTr("Ignore Update")
                                onClicked: backend.ignoreLatestUpdate()
                            }
                            AppButton {
                                compact: true
                                text: qsTr("Mark Installed")
                                onClicked: backend.markInstalledVersionCurrent()
                            }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            visible: pane.updateIgnored
                            spacing: 8
                            Label {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                text: qsTr("Ignored: %1").arg(pane.cat.ignored_version || "")
                                elide: Text.ElideRight
                                font.pixelSize: theme.textSize - 2
                                color: theme.muted
                            }
                            AppButton {
                                objectName: "catalogClearIgnoredUpdateBtn"
                                compact: true
                                ghost: true
                                text: qsTr("Clear")
                                onClicked: backend.clearIgnoredUpdate()
                            }
                        }

                        // Developer + Dates
                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            spacing: 8

                            ColumnLayout {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                spacing: 4
                                Label { text: qsTr("Developer"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                                AppTextField {
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    implicitHeight: 32
                                    accessibleLabel: qsTr("Developer")
                                    text: pane.devDraft
                                    onTextEdited: pane.devDraft = text
                                    onEditingFinished: {
                                        const v = pane.devDraft.trim()
                                        if (pane.notesGid && v !== (pane.cat.developer || ""))
                                            backend.updateCatalogFieldForGid(pane.notesGid, "developer", v)
                                    }
                                }
                            }

                            GridLayout {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                columns: pane.compactCard ? 1 : 2
                                columnSpacing: 8
                                rowSpacing: 8

                                ColumnLayout {
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    spacing: 4
                                    Label { text: qsTr("Release Date"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                                    AppTextField {
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 0
                                        implicitHeight: 32
                                        accessibleLabel: qsTr("Release Date")
                                        placeholderText: "YYYY-MM-DD"
                                        text: pane.relDateDraft
                                        onTextEdited: pane.relDateDraft = text
                                        onEditingFinished: {
                                            const v = pane.relDateDraft.trim()
                                            if (pane.notesGid && v !== (pane.cat.release_date || ""))
                                                backend.updateCatalogFieldForGid(pane.notesGid, "release_date", v)
                                        }
                                    }
                                }
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    spacing: 4
                                    Label { text: qsTr("Updated Date"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                                    AppTextField {
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 0
                                        implicitHeight: 32
                                        accessibleLabel: qsTr("Updated Date")
                                        placeholderText: "YYYY-MM-DD"
                                        text: pane.updDateDraft
                                        onTextEdited: pane.updDateDraft = text
                                        onEditingFinished: {
                                            const v = pane.updDateDraft.trim()
                                            if (pane.notesGid && v !== (pane.cat.updated_date || ""))
                                                backend.updateCatalogFieldForGid(pane.notesGid, "updated_date", v)
                                        }
                                    }
                                }
                            }
                        }

                        // Synopsis
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            Label {
                                text: qsTr("Synopsis")
                                font.pixelSize: theme.textSize - 2
                                color: theme.muted
                            }
                            Rectangle {
                                Layout.fillWidth: true
                                implicitHeight: 82
                                radius: theme.controlRadius
                                color: theme.surfaceRecessed
                                border.width: synopsisArea.activeFocus ? 1.5 : 1
                                border.color: synopsisArea.activeFocus ? theme.accent : theme.borderStrong

                                ScrollView {
                                    anchors.fill: parent
                                    anchors.margins: 4
                                    clip: true
                                    TextArea {
                                        id: synopsisArea
                                        wrapMode: TextEdit.Wrap
                                        font.pixelSize: theme.textSize - 2
                                        color: theme.foreground
                                        placeholderText: qsTr("Short description…")
                                        placeholderTextColor: theme.muted
                                        background: null
                                        text: pane.synopsisDraft
                                        onTextChanged: if (!pane.loadingFields) pane.synopsisDraft = text
                                        onActiveFocusChanged: {
                                            if (!activeFocus && !pane.loadingFields && pane.notesGid
                                                && pane.synopsisDraft !== (pane.cat.synopsis || "")) {
                                                backend.updateCatalogFieldForGid(pane.notesGid, "synopsis", pane.synopsisDraft)
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }

            // =========================================================
            // Sources Card
            // =========================================================
            Rectangle {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                implicitHeight: srcCol.implicitHeight + 28
                radius: theme.panelRadius
                color: theme.surface
                border.width: 1
                border.color: theme.border
                clip: true

                ColumnLayout {
                    id: srcCol
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.margins: 14
                    spacing: 10

                    Label {
                        text: qsTr("Sources")
                        font.pixelSize: theme.textSize + 1
                        font.weight: Font.DemiBold
                        color: theme.foreground
                    }

                    Label {
                        visible: pane.curSources.length === 0
                        text: qsTr("No metadata yet.")
                        font.pixelSize: theme.textSize - 2
                        color: theme.muted
                    }

                    Repeater {
                        model: pane.curSources
                        Rectangle {
                            required property var modelData
                            required property int index
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            implicitHeight: sRow.implicitHeight + 14
                            radius: theme.controlRadius
                            color: theme.surfaceRecessed
                            border.width: 1
                            border.color: theme.borderSubtle
                            clip: true

                            GridLayout {
                                id: sRow
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.margins: 7
                                columns: pane.width < 520 ? 1 : 2
                                columnSpacing: 8
                                rowSpacing: 6

                                RowLayout {
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    spacing: 8

                                    Rectangle {
                                        implicitWidth: provLbl.implicitWidth + 12
                                        implicitHeight: 20
                                        radius: 4
                                        color: theme.surfaceElevated
                                        border.width: 1
                                        border.color: theme.borderStrong
                                        Label {
                                            id: provLbl
                                            anchors.centerIn: parent
                                            text: pane.providerLabel(modelData.provider || "manual")
                                            font.pixelSize: Math.max(10, theme.textSize - 3)
                                            font.weight: Font.DemiBold
                                            color: theme.accent
                                        }
                                    }

                                    Label {
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 0
                                        text: {
                                            const t = modelData.title || modelData.id || modelData.url || ""
                                            const v = modelData.version ? (" · " + modelData.version) : ""
                                            const d = (modelData.dev_status && modelData.dev_status !== "unknown")
                                                      ? (" · " + pane.devStatusLabel(modelData.dev_status))
                                                      : ""
                                            return t + v + d
                                        }
                                        elide: Text.ElideMiddle
                                        font.pixelSize: theme.textSize - 2
                                        color: theme.foreground
                                    }
                                }

                                Flow {
                                    Layout.fillWidth: pane.width < 520
                                    spacing: 6
                                    AppButton {
                                        compact: true
                                        visible: /^https?:\/\//i.test(String(modelData.url || ""))
                                        iconName: "external-link"
                                        text: qsTr("Open")
                                        onClicked: {
                                            const u = String(modelData.url || "")
                                            if (/^https?:\/\//i.test(u))
                                                Qt.openUrlExternally(u)
                                        }
                                    }
                                    AppButton {
                                        compact: true
                                        ghost: true
                                        iconName: "trash"
                                        text: qsTr("Remove")
                                        onClicked: backend.removeCatalogSource(index)
                                    }
                                }
                            }
                        }
                    }

                    GridLayout {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        columns: pane.width < 500 ? 1 : 3
                        columnSpacing: 6
                        rowSpacing: 6
                        AppComboBox {
                            Layout.fillWidth: pane.width < 500
                            Layout.preferredWidth: pane.width < 500 ? -1 : 118
                            Layout.minimumWidth: 0
                            implicitHeight: 32
                            fontSize: theme.textSize - 2
                            accessibleLabel: qsTr("Provider")
                            readonly property var items: [
                                { value: "auto", label: qsTr("Auto") },
                                { value: "f95zone", label: "F95zone" },
                                { value: "vndb", label: "VNDB" },
                                { value: "dlsite", label: "DLsite" },
                                { value: "ryuugames", label: "Ryuugames" },
                                { value: "kimochi", label: "Kimochi" },
                                { value: "manual", label: qsTr("Manual") }
                            ]
                            model: items
                            textRole: "label"
                            currentIndex: 0
                            onActivated: function(idx) {
                                if (idx >= 0 && idx < items.length)
                                    pane.sourceProviderDraft = items[idx].value
                            }
                        }
                        AppTextField {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            implicitHeight: 32
                            accessibleLabel: qsTr("URL or ID")
                            placeholderText: qsTr("Paste URL or ID (e.g. f95zone thread, v17, RJ01014447)")
                            text: pane.sourceRefDraft
                            onTextEdited: pane.sourceRefDraft = text
                            onAccepted: {
                                if (backend.addCatalogSource(pane.sourceProviderDraft, pane.sourceRefDraft))
                                    pane.sourceRefDraft = ""
                            }
                        }
                        AppButton {
                            text: qsTr("Link")
                            enabled: pane.sourceRefDraft.trim().length > 0
                            onClicked: {
                                if (backend.addCatalogSource(pane.sourceProviderDraft, pane.sourceRefDraft))
                                    pane.sourceRefDraft = ""
                            }
                        }
                    }
                }
            }
        }
    }
}

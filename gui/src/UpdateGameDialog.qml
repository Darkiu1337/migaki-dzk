import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Dialog {
    id: updDialog
    objectName: "updateGameDialog"
    modal: true
    focus: true
    anchors.centerIn: Overlay.overlay
    width: Math.min(Overlay.overlay ? Overlay.overlay.width - 32 : 720, 720)
    height: Math.min(Overlay.overlay ? Overlay.overlay.height - 32 : 680, 680)
    padding: 18
    property bool rightToLeft: false

    // Granular bindings: each section reads only its own signal so Repeaters never rebuild on idle polls or progress ticks.
    readonly property var st: backend.updateState || ({})
    readonly property var f95: backend.updateF95State || ({})
    readonly property var jobs: backend.updateJobsState || ({})
    readonly property string dialogGid: String(st.gid || "")
    readonly property var f95Groups: toJsArray(f95.groups)
    readonly property var allCascadeItems: toJsArray(backend.updateCascadeItems)
    readonly property bool hasF95Source: Boolean((st.f95Tid && String(st.f95Tid).length > 0) || (st.f95Url && String(st.f95Url).length > 0))

    // Per-game job status derived from backend.updateJobsState
    readonly property var activeJob: jobs.activeJob || ({})
    readonly property bool thisIsActive: dialogGid.length > 0 && String(activeJob.gid || "") === dialogGid
    readonly property var thisQueuedJob: findByGid(toJsArray(jobs.queuedJobs), dialogGid)
    readonly property bool thisIsQueued: Boolean(thisQueuedJob)
    readonly property var thisWatch: findByGid(toJsArray(jobs.pendingWatches), dialogGid)
    readonly property bool thisIsArmed: Boolean(thisWatch)
    readonly property var thisResult: {
        const resMap = jobs.resultsByGid || ({})
        return dialogGid.length > 0 && resMap[dialogGid] ? resMap[dialogGid] : ({})
    }
    readonly property bool thisBusy: thisIsActive || thisIsQueued
    readonly property int otherBgCount: Math.max(0, Number(jobs.activeCount || 0) - (thisIsActive ? 1 : 0) - (thisIsQueued ? 1 : 0) - (thisIsArmed ? 1 : 0))

    property string urlDraft: ""
    property string installDirDraft: ""
    property string lastSyncedInstallDir: ""
    property string passwordDraft: ""
    property string versionDraft: ""
    property bool migrateSaves: true
    property bool removeOld: true
    property bool deleteArchive: false
    property bool showOtherPlatforms: false
    property bool showOtherDownloads: false
    property string browserHint: ""
    property string lastSyncedGid: ""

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

    function findByGid(arr, gid) {
        if (!gid) return null
        for (let i = 0; i < arr.length; ++i) {
            if (String(arr[i].gid || "") === gid)
                return arr[i]
        }
        return null
    }

    function formatBytes(b) {
        const n = Number(b || 0)
        if (!isFinite(n) || n <= 0) return ""
        if (n >= 1073741824) return (n / 1073741824).toFixed(2) + " GB"
        if (n >= 1048576) return (n / 1048576).toFixed(1) + " MB"
        if (n >= 1024) return (n / 1024).toFixed(0) + " KB"
        return n + " B"
    }

    function formatEta(secs) {
        const s = Number(secs)
        if (!isFinite(s) || s < 0) return ""
        if (s >= 3600) return Math.floor(s / 3600) + "h " + Math.floor((s % 3600) / 60) + "m"
        if (s >= 60) return Math.floor(s / 60) + "m " + (s % 60) + "s"
        return s + "s"
    }

    function categoryLabel(cat) {
        if (cat === "compressed") return qsTr("Compressed")
        if (cat === "special") return qsTr("Special")
        if (cat === "patch") return qsTr("Patch")
        if (cat === "mod") return qsTr("Mod")
        if (cat === "walkthrough") return qsTr("Guide")
        if (cat === "extra") return qsTr("Extra")
        return qsTr("Main")
    }

    function platformLabel(plat) {
        if (plat === "mac") return "Mac"
        if (plat === "android") return "Android"
        if (plat === "other") return qsTr("Other")
        return "PC"
    }

    function visibleF95Groups() {
        const out = []
        for (let i = 0; i < f95Groups.length; ++i) {
            const g = f95Groups[i]
            if (showOtherPlatforms || g.platform === "pc")
                out.push(g)
        }
        return out
    }

    function hiddenPlatformCount() {
        let count = 0
        for (let i = 0; i < f95Groups.length; ++i) {
            if (f95Groups[i].platform !== "pc")
                count++
        }
        return count
    }

    readonly property var relevantCascadeItems: {
        const out = []
        for (let i = 0; i < allCascadeItems.length; ++i) {
            if (Boolean(allCascadeItems[i].isRelevant))
                out.push(allCascadeItems[i])
        }
        return out
    }
    readonly property var otherCascadeItems: {
        const out = []
        for (let i = 0; i < allCascadeItems.length; ++i) {
            if (!Boolean(allCascadeItems[i].isRelevant))
                out.push(allCascadeItems[i])
        }
        return out
    }

    function buildParams(extra) {
        const p = {
            gid: String(st.gid || backend.selectedGid || ""),
            installDir: installDirDraft.trim() || String(st.installDir || ""),
            version: versionDraft.trim(),
            password: passwordDraft,
            migrateSaves: migrateSaves,
            removeOld: removeOld,
            deleteArchive: deleteArchive,
            downloadBackend: String(st.downloadBackend || "auto")
        }
        if (extra) {
            for (const k in extra)
                p[k] = extra[k]
        }
        return p
    }

    function openForSelected() {
        urlDraft = ""
        installDirDraft = ""
        lastSyncedInstallDir = ""
        lastSyncedGid = ""
        passwordDraft = ""
        versionDraft = ""
        browserHint = ""
        showOtherPlatforms = false
        showOtherDownloads = false
        backend.prepareGameUpdate(backend.selectedGid || "")
        open()
    }

    onOpened: backend.setUpdateDialogOpen(true)
    onClosed: backend.setUpdateDialogOpen(false)

    onStChanged: {
        const gid = String(st.gid || "")
        const stDir = String(st.installDir || "")
        if (stDir !== lastSyncedInstallDir) {
            lastSyncedInstallDir = stDir
            installDirDraft = stDir
        }
        if (gid && gid !== lastSyncedGid) {
            lastSyncedGid = gid
            versionDraft = String(st.latestVersion || "")
            passwordDraft = String(f95.password || "")
        }
    }

    onF95Changed: {
        if (passwordDraft.length === 0 && f95.password && String(f95.password).length > 0)
            passwordDraft = String(f95.password)
        if (versionDraft.length === 0 && f95.version && String(f95.version).length > 0)
            versionDraft = String(f95.version)
    }

    Overlay.modal: Rectangle { color: theme.scrim }
    background: Rectangle {
        radius: theme.panelRadius
        color: theme.surfaceElevated
        border.width: 1
        border.color: theme.borderStrong
        clip: true
    }

    contentItem: ColumnLayout {
        spacing: 10
        LayoutMirroring.enabled: updDialog.rightToLeft
        LayoutMirroring.childrenInherit: true

        // Header
        RowLayout {
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            spacing: 8
            ColumnLayout {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                spacing: 2
                Label {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    elide: Text.ElideRight
                    text: qsTr("Update Game: %1").arg(String(updDialog.st.name || backend.selectedGame.name || ""))
                    font.pixelSize: theme.textSize + 3
                    font.weight: Font.DemiBold
                    color: theme.foreground
                }
                Label {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    elide: Text.ElideRight
                    visible: Boolean(updDialog.st.installedVersion || updDialog.st.latestVersion || updDialog.f95.version)
                    text: {
                        const iv = String(updDialog.st.installedVersion || "?")
                        const lv = String(updDialog.st.latestVersion || updDialog.f95.version || "?")
                        return iv + " → " + lv
                    }
                    font.pixelSize: theme.textSize - 2
                    color: theme.muted
                }
            }
            AppButton {
                ghost: true
                compact: true
                iconName: "x"
                text: qsTr("Close")
                onClicked: updDialog.close()
            }
        }

        // Scrollable Body
        Flickable {
            id: updFlick
            Layout.fillWidth: true
            Layout.fillHeight: true
            contentWidth: width
            contentHeight: updCol.implicitHeight + 8
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: AppScrollBar { id: updSb }

            ColumnLayout {
                id: updCol
                width: Math.max(0, updFlick.width - updSb.gutter)
                spacing: 12

                // Background multi-game summary banner (when other games are updating/armed)
                Rectangle {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    visible: updDialog.otherBgCount > 0
                    implicitHeight: bgLbl.implicitHeight + 12
                    radius: theme.controlRadius
                    color: Qt.rgba(theme.accentSecondary.r, theme.accentSecondary.g, theme.accentSecondary.b, 0.12)
                    border.width: 1
                    border.color: Qt.rgba(theme.accentSecondary.r, theme.accentSecondary.g, theme.accentSecondary.b, 0.35)
                    Label {
                        id: bgLbl
                        anchors.fill: parent
                        anchors.margins: 6
                        wrapMode: Text.Wrap
                        font.pixelSize: theme.textSize - 2
                        color: theme.foreground
                        text: qsTr("Other background updates: %1").arg(String(updDialog.jobs.summaryText || ""))
                    }
                }

                // ---------------------------------------------------------
                // 1. Install Destination & Options
                // ---------------------------------------------------------
                Rectangle {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    implicitHeight: destCol.implicitHeight + 22
                    radius: theme.panelRadius
                    color: theme.surface
                    border.width: 1
                    border.color: theme.border
                    clip: true

                    ColumnLayout {
                        id: destCol
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 11
                        spacing: 8

                        Label {
                            text: qsTr("Install Destination & Options")
                            font.pixelSize: theme.textSize - 1
                            font.weight: Font.DemiBold
                            color: theme.foreground
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            spacing: 6
                            AppTextField {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                implicitHeight: 32
                                accessibleLabel: qsTr("Install folder")
                                placeholderText: qsTr("Folder where game versions are extracted")
                                text: updDialog.installDirDraft
                                onTextEdited: updDialog.installDirDraft = text
                            }
                            AppButton {
                                text: qsTr("Browse…")
                                enabled: !updDialog.thisBusy
                                onClicked: backend.browseUpdateInstallDir()
                            }
                        }

                        Flow {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            spacing: 12
                            CheckBox {
                                enabled: !updDialog.thisBusy
                                checked: updDialog.migrateSaves
                                onToggled: updDialog.migrateSaves = checked
                                font.pixelSize: theme.textSize - 2
                                text: {
                                    const n = Number(updDialog.st.savesCount || 0)
                                    const sum = String(updDialog.st.savesSummary || "")
                                    if (n > 0)
                                        return qsTr("Migrate saves (%1)").arg(sum.length > 0 ? sum : (n + " files"))
                                    return qsTr("Migrate saves if found")
                                }
                            }
                            CheckBox {
                                enabled: !updDialog.thisBusy
                                checked: updDialog.removeOld
                                onToggled: updDialog.removeOld = checked
                                font.pixelSize: theme.textSize - 2
                                text: qsTr("Move old folder to Trash")
                            }
                            CheckBox {
                                enabled: !updDialog.thisBusy
                                checked: updDialog.deleteArchive
                                onToggled: updDialog.deleteArchive = checked
                                font.pixelSize: theme.textSize - 2
                                text: qsTr("Delete archive after install")
                            }
                        }

                        GridLayout {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            columns: updCol.width < 460 ? 1 : 2
                            columnSpacing: 8
                            rowSpacing: 6
                            ColumnLayout {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                spacing: 3
                                Label { text: qsTr("Target Version"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                                AppTextField {
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    implicitHeight: 30
                                    enabled: !updDialog.thisBusy
                                    placeholderText: qsTr("Auto-detect from archive")
                                    text: updDialog.versionDraft
                                    onTextEdited: updDialog.versionDraft = text
                                }
                            }
                            ColumnLayout {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                spacing: 3
                                Label { text: qsTr("Archive Password (optional)"); font.pixelSize: theme.textSize - 2; color: theme.muted }
                                AppTextField {
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    implicitHeight: 30
                                    enabled: !updDialog.thisBusy
                                    placeholderText: qsTr("Leave empty if none")
                                    text: updDialog.passwordDraft
                                    onTextEdited: updDialog.passwordDraft = text
                                }
                            }
                        }
                    }
                }

                // ---------------------------------------------------------
                // 2. F95zone Thread Downloads
                // ---------------------------------------------------------
                Rectangle {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    visible: updDialog.hasF95Source
                    implicitHeight: f95Col.implicitHeight + 22
                    radius: theme.panelRadius
                    color: theme.surface
                    border.width: 1
                    border.color: theme.border
                    clip: true

                    ColumnLayout {
                        id: f95Col
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 11
                        spacing: 8

                        Flow {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            spacing: 8
                            Label {
                                text: qsTr("F95zone Downloads")
                                font.pixelSize: theme.textSize - 1
                                font.weight: Font.DemiBold
                                color: theme.foreground
                            }
                            Rectangle {
                                visible: Boolean(updDialog.f95.cached)
                                implicitWidth: cacheLbl.implicitWidth + 10
                                implicitHeight: 18
                                radius: 9
                                color: theme.surfaceElevated
                                border.width: 1
                                border.color: theme.borderStrong
                                Label {
                                    id: cacheLbl
                                    anchors.centerIn: parent
                                    text: qsTr("Cached")
                                    font.pixelSize: Math.max(9, theme.textSize - 3.5)
                                    color: theme.muted
                                }
                            }
                            AppButton {
                                compact: true
                                iconName: "refresh"
                                enabled: !Boolean(updDialog.f95.loading)
                                text: Boolean(updDialog.f95.loading) ? qsTr("Loading…") : qsTr("Refresh")
                                onClicked: backend.refreshF95Downloads(true)
                            }
                            AppButton {
                                compact: true
                                ghost: true
                                iconName: "external-link"
                                text: qsTr("Open Thread")
                                onClicked: {
                                    const u = String(updDialog.st.f95Url || "")
                                    if (/^https?:\/\//i.test(u))
                                        Qt.openUrlExternally(u)
                                }
                            }
                        }

                        Label {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            visible: Boolean(updDialog.f95.error && String(updDialog.f95.error).length > 0)
                            wrapMode: Text.Wrap
                            text: String(updDialog.f95.error || "")
                            font.pixelSize: theme.textSize - 2
                            color: theme.warning
                        }

                        Label {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            visible: Boolean(updDialog.f95.staleWarning && String(updDialog.f95.staleWarning).length > 0)
                            wrapMode: Text.Wrap
                            text: String(updDialog.f95.staleWarning || "")
                            font.pixelSize: Math.max(9, theme.textSize - 3)
                            color: theme.muted
                        }

                        Rectangle {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            visible: updDialog.browserHint.length > 0
                            implicitHeight: hintLbl.implicitHeight + 12
                            radius: theme.controlRadius
                            color: Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.12)
                            border.width: 1
                            border.color: Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.35)
                            Label {
                                id: hintLbl
                                anchors.fill: parent
                                anchors.margins: 6
                                wrapMode: Text.Wrap
                                font.pixelSize: theme.textSize - 2
                                color: theme.foreground
                                text: updDialog.browserHint
                            }
                        }

                        Label {
                            Layout.fillWidth: true
                            visible: !Boolean(updDialog.f95.loading) && !updDialog.f95.error && updDialog.f95Groups.length === 0
                            text: qsTr("No download links found on this thread.")
                            font.pixelSize: theme.textSize - 2
                            color: theme.muted
                        }

                        Repeater {
                            model: updDialog.visibleF95Groups()
                            Rectangle {
                                required property var modelData
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                implicitHeight: grpCol.implicitHeight + 14
                                radius: theme.controlRadius
                                color: theme.surfaceRecessed
                                border.width: 1
                                border.color: theme.borderSubtle
                                clip: true

                                ColumnLayout {
                                    id: grpCol
                                    anchors.left: parent.left
                                    anchors.right: parent.right
                                    anchors.top: parent.top
                                    anchors.margins: 7
                                    spacing: 6

                                    Flow {
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 0
                                        spacing: 6
                                        Rectangle {
                                            implicitWidth: platLbl.implicitWidth + 10
                                            implicitHeight: 18
                                            radius: 4
                                            color: theme.surfaceElevated
                                            border.width: 1
                                            border.color: theme.borderStrong
                                            Label {
                                                id: platLbl
                                                anchors.centerIn: parent
                                                text: updDialog.platformLabel(String(modelData.platform || "pc"))
                                                font.pixelSize: Math.max(9, theme.textSize - 3.5)
                                                font.weight: Font.DemiBold
                                                color: theme.muted
                                            }
                                        }
                                        Rectangle {
                                            visible: modelData.category && modelData.category !== "main"
                                            implicitWidth: catLbl.implicitWidth + 10
                                            implicitHeight: 18
                                            radius: 4
                                            color: Qt.rgba(theme.accentSecondary.r, theme.accentSecondary.g, theme.accentSecondary.b, 0.16)
                                            border.width: 1
                                            border.color: Qt.rgba(theme.accentSecondary.r, theme.accentSecondary.g, theme.accentSecondary.b, 0.35)
                                            Label {
                                                id: catLbl
                                                anchors.centerIn: parent
                                                text: updDialog.categoryLabel(String(modelData.category || "main"))
                                                font.pixelSize: Math.max(9, theme.textSize - 3.5)
                                                font.weight: Font.DemiBold
                                                color: theme.accentSecondary
                                            }
                                        }
                                        Label {
                                            text: String(modelData.label || "")
                                            font.pixelSize: theme.textSize - 2
                                            font.weight: Font.DemiBold
                                            color: theme.foreground
                                        }
                                    }

                                    Flow {
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 0
                                        spacing: 6
                                        Repeater {
                                            model: updDialog.toJsArray(modelData.mirrors)
                                            AppButton {
                                                required property var modelData
                                                readonly property bool isDirect: Boolean(modelData.direct_downloadable)
                                                readonly property bool isSupported: Boolean(modelData.host_supported)
                                                compact: true
                                                primary: isDirect
                                                enabled: !updDialog.thisBusy
                                                iconName: isDirect ? "download" : "external-link"
                                                text: String(modelData.label || modelData.host_name || "Mirror")
                                                      + (isSupported && !isDirect ? " ★" : "")
                                                tooltip: isDirect
                                                         ? qsTr("Download & install directly from %1").arg(String(modelData.host_name || ""))
                                                         : qsTr("Open %1 link in browser (Cascade / Downloads will pick it up)").arg(String(modelData.host_name || ""))
                                                onClicked: {
                                                    const u = String(modelData.url || "")
                                                    if (isDirect) {
                                                        backend.startGameUpdate(updDialog.buildParams({ url: u }))
                                                    } else if (/^https?:\/\//i.test(u)) {
                                                        backend.noteUpdateMirrorOpened(updDialog.dialogGid)
                                                        Qt.openUrlExternally(u)
                                                        updDialog.browserHint = qsTr("Opened in browser — paste the final hoster link below or wait for Cascade / Downloads to pick up the file.")
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }

                        CheckBox {
                            visible: updDialog.hiddenPlatformCount() > 0
                            checked: updDialog.showOtherPlatforms
                            onToggled: updDialog.showOtherPlatforms = checked
                            font.pixelSize: theme.textSize - 2
                            text: qsTr("Show other platforms (Mac / Android) — %1").arg(updDialog.hiddenPlatformCount())
                        }
                    }
                }

                // ---------------------------------------------------------
                // 3. Direct URL / Cascade / Local Archive
                // ---------------------------------------------------------
                Rectangle {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    implicitHeight: srcCol.implicitHeight + 22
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
                        anchors.margins: 11
                        spacing: 10

                        Label {
                            text: qsTr("Install from URL, Cascade, or Archive")
                            font.pixelSize: theme.textSize - 1
                            font.weight: Font.DemiBold
                            color: theme.foreground
                        }

                        // URL input row
                        GridLayout {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            columns: updCol.width < 520 ? 1 : 3
                            columnSpacing: 6
                            rowSpacing: 6
                            AppTextField {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                implicitHeight: 32
                                enabled: !updDialog.thisBusy
                                accessibleLabel: qsTr("Download URL")
                                placeholderText: qsTr("Paste Gofile, Pixeldrain, MediaFire, Buzzheavier, or direct HTTPS URL")
                                text: updDialog.urlDraft
                                onTextEdited: updDialog.urlDraft = text
                            }
                            AppButton {
                                text: qsTr("Paste")
                                enabled: !updDialog.thisBusy
                                onClicked: {
                                    const clip = backend.clipboardText()
                                    if (clip.length > 0)
                                        updDialog.urlDraft = clip
                                }
                            }
                            AppButton {
                                primary: true
                                iconName: "download"
                                enabled: !updDialog.thisBusy && updDialog.urlDraft.trim().length > 0
                                text: qsTr("Download & Install")
                                onClicked: backend.startGameUpdate(updDialog.buildParams({ url: updDialog.urlDraft.trim() }))
                            }
                        }

                        // Local archive row
                        Flow {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            spacing: 6
                            AppButton {
                                iconName: "folder"
                                enabled: !updDialog.thisBusy
                                text: qsTr("Choose Archive…")
                                onClicked: backend.browseUpdateArchive()
                            }
                            Label {
                                visible: Boolean(updDialog.st.selectedArchive && String(updDialog.st.selectedArchive).length > 0)
                                text: {
                                    const p = String(updDialog.st.selectedArchive || "")
                                    return p.split("/").pop()
                                }
                                elide: Text.ElideMiddle
                                font.pixelSize: theme.textSize - 2
                                color: theme.foreground
                            }
                            AppButton {
                                primary: true
                                visible: Boolean(updDialog.st.selectedArchive && String(updDialog.st.selectedArchive).length > 0)
                                enabled: !updDialog.thisBusy
                                text: qsTr("Install Archive")
                                onClicked: backend.startGameUpdate(updDialog.buildParams({ archive: String(updDialog.st.selectedArchive || "") }))
                            }
                        }

                        // Cascade & recent downloads list (matched & active first; unrelated collapsed)
                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            visible: updDialog.allCascadeItems.length > 0
                            spacing: 6

                            RowLayout {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                spacing: 6
                                Label {
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    text: backend.cascadeAvailable
                                          ? qsTr("Cascade & Recent Downloads")
                                          : qsTr("Recent Downloads")
                                    font.pixelSize: theme.textSize - 2
                                    font.weight: Font.DemiBold
                                    color: theme.muted
                                }
                                AppButton {
                                    compact: true
                                    ghost: true
                                    iconName: "refresh"
                                    text: qsTr("Refresh")
                                    onClicked: backend.refreshCascadeDownloads()
                                }
                            }

                            Label {
                                Layout.fillWidth: true
                                visible: updDialog.relevantCascadeItems.length === 0 && updDialog.otherCascadeItems.length > 0
                                text: qsTr("No matching or active downloads for this game.")
                                font.pixelSize: Math.max(9, theme.textSize - 3)
                                color: theme.muted
                            }

                            Repeater {
                                model: updDialog.showOtherDownloads ? updDialog.allCascadeItems : updDialog.relevantCascadeItems
                                Rectangle {
                                    required property var modelData
                                    readonly property bool isDone: String(modelData.status || "") === "completed"
                                    readonly property string kind: String(modelData.matchKind || "other")
                                    readonly property bool isArmedThis: kind === "armed_this"
                                    readonly property bool isClaimedOther: Boolean(modelData.claimedByGid && String(modelData.claimedByGid) !== updDialog.dialogGid)
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    implicitHeight: ciCol.implicitHeight + 12
                                    radius: theme.controlRadius
                                    color: theme.surfaceRecessed
                                    border.width: 1
                                    border.color: isArmedThis
                                                  ? theme.accent
                                                  : (kind === "matched" || kind === "new_active" ? theme.success : theme.borderSubtle)
                                    clip: true

                                    ColumnLayout {
                                        id: ciCol
                                        anchors.left: parent.left
                                        anchors.right: parent.right
                                        anchors.top: parent.top
                                        anchors.margins: 6
                                        spacing: 4

                                        RowLayout {
                                            Layout.fillWidth: true
                                            Layout.minimumWidth: 0
                                            spacing: 8
                                            ColumnLayout {
                                                Layout.fillWidth: true
                                                Layout.minimumWidth: 0
                                                spacing: 2
                                                Label {
                                                    Layout.fillWidth: true
                                                    Layout.minimumWidth: 0
                                                    elide: Text.ElideMiddle
                                                    text: String(modelData.name || "")
                                                    font.pixelSize: theme.textSize - 2
                                                    font.weight: Font.Medium
                                                    color: isClaimedOther ? theme.muted : theme.foreground
                                                }
                                                Flow {
                                                    Layout.fillWidth: true
                                                    Layout.minimumWidth: 0
                                                    spacing: 6
                                                    Rectangle {
                                                        visible: isArmedThis || isClaimedOther || kind === "matched" || kind === "new_active"
                                                        implicitWidth: badgeLbl.implicitWidth + 8
                                                        implicitHeight: 16
                                                        radius: 4
                                                        color: isArmedThis
                                                               ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.18)
                                                               : (isClaimedOther
                                                                  ? theme.surfaceElevated
                                                                  : Qt.rgba(theme.success.r, theme.success.g, theme.success.b, 0.16))
                                                        Label {
                                                            id: badgeLbl
                                                            anchors.centerIn: parent
                                                            font.pixelSize: Math.max(9, theme.textSize - 4)
                                                            font.weight: Font.DemiBold
                                                            color: isArmedThis ? theme.accent : (isClaimedOther ? theme.muted : theme.success)
                                                            text: isArmedThis
                                                                  ? qsTr("Armed for this game")
                                                                  : (isClaimedOther
                                                                     ? qsTr("Queued for %1").arg(String(modelData.claimedByName || ""))
                                                                     : (kind === "new_active" ? qsTr("New download") : qsTr("Matches this game")))
                                                        }
                                                    }
                                                    Label {
                                                        text: {
                                                            const src = String(modelData.source || "") === "cascade" ? "Cascade" : qsTr("Downloads")
                                                            const sz = updDialog.formatBytes(modelData.size)
                                                            const stTxt = isDone ? qsTr("Ready") : String(modelData.status || "")
                                                            return [src, sz, stTxt].filter(Boolean).join(" · ")
                                                        }
                                                        font.pixelSize: Math.max(9, theme.textSize - 3.5)
                                                        color: theme.muted
                                                    }
                                                }
                                            }
                                            AppButton {
                                                compact: true
                                                primary: isDone || isArmedThis
                                                enabled: !updDialog.thisBusy && !isClaimedOther
                                                text: isDone
                                                      ? qsTr("Install")
                                                      : (isArmedThis ? qsTr("Disarm") : qsTr("Auto-install"))
                                                onClicked: {
                                                    if (isDone) {
                                                        backend.startGameUpdate(updDialog.buildParams({ archive: String(modelData.savePath || "") }))
                                                    } else if (isArmedThis) {
                                                        backend.disarmCascadeAutoInstall(updDialog.dialogGid)
                                                    } else {
                                                        backend.armCascadeAutoInstall(String(modelData.id || ""), updDialog.buildParams({}))
                                                    }
                                                }
                                            }
                                        }

                                        ProgressBar {
                                            Layout.fillWidth: true
                                            visible: !isDone && Number(modelData.size || 0) > 0
                                            from: 0
                                            to: 1
                                            value: Number(modelData.size || 0) > 0
                                                   ? Math.min(1, Number(modelData.received || 0) / Number(modelData.size || 1))
                                                   : 0
                                        }
                                    }
                                }
                            }

                            AppButton {
                                compact: true
                                ghost: true
                                visible: updDialog.otherCascadeItems.length > 0
                                text: updDialog.showOtherDownloads
                                      ? qsTr("Hide other downloads")
                                      : qsTr("Show other recent downloads (%1)").arg(updDialog.otherCascadeItems.length)
                                onClicked: updDialog.showOtherDownloads = !updDialog.showOtherDownloads
                            }
                        }
                    }
                }

                // ---------------------------------------------------------
                // 4. Per-Game Progress / Watch / Result Panel
                // ---------------------------------------------------------
                Rectangle {
                    id: progCard
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    readonly property string resPhase: String(updDialog.thisResult.phase || "")
                    readonly property string resErr: String(updDialog.thisResult.error || "")
                    readonly property bool hasResult: resPhase === "done" || resErr.length > 0
                    visible: updDialog.thisIsActive || updDialog.thisIsQueued || updDialog.thisIsArmed || hasResult
                    implicitHeight: progCol.implicitHeight + 22
                    radius: theme.panelRadius
                    color: resPhase === "done" && !updDialog.thisBusy && !updDialog.thisIsArmed
                           ? Qt.rgba(theme.success.r, theme.success.g, theme.success.b, 0.12)
                           : (resErr.length > 0 && !updDialog.thisBusy && !updDialog.thisIsArmed
                              ? Qt.rgba(theme.danger.r, theme.danger.g, theme.danger.b, 0.12)
                              : theme.surface)
                    border.width: 1
                    border.color: resPhase === "done" && !updDialog.thisBusy && !updDialog.thisIsArmed
                                  ? theme.success
                                  : (resErr.length > 0 && !updDialog.thisBusy && !updDialog.thisIsArmed
                                     ? theme.danger : theme.accent)
                    clip: true

                    ColumnLayout {
                        id: progCol
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 11
                        spacing: 6

                        RowLayout {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            spacing: 8
                            Label {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                wrapMode: Text.Wrap
                                font.pixelSize: theme.textSize - 1
                                font.weight: Font.DemiBold
                                color: progCard.resPhase === "done" && !updDialog.thisBusy && !updDialog.thisIsArmed
                                       ? theme.success
                                       : (progCard.resErr.length > 0 && !updDialog.thisBusy && !updDialog.thisIsArmed
                                          ? theme.danger : theme.foreground)
                                text: {
                                    if (updDialog.thisIsActive)
                                        return String(updDialog.activeJob.statusMessage || qsTr("Working…"))
                                    if (updDialog.thisIsQueued)
                                        return qsTr("Queued behind %1…").arg(String(updDialog.activeJob.gameName || ""))
                                    if (updDialog.thisIsArmed)
                                        return qsTr("Waiting for Cascade download to finish (%1)…").arg(String(updDialog.thisWatch.archiveName || ""))
                                    if (progCard.resErr.length > 0)
                                        return progCard.resErr
                                    if (progCard.resPhase === "done")
                                        return qsTr("Update complete!")
                                    return ""
                                }
                            }
                            AppButton {
                                compact: true
                                danger: updDialog.thisIsActive
                                visible: updDialog.thisIsActive || updDialog.thisIsQueued || updDialog.thisIsArmed
                                text: updDialog.thisIsArmed ? qsTr("Disarm") : qsTr("Cancel")
                                onClicked: backend.cancelGameUpdate(updDialog.dialogGid)
                            }
                        }

                        ProgressBar {
                            Layout.fillWidth: true
                            visible: updDialog.thisIsActive
                            indeterminate: Number(updDialog.activeJob.progress || 0) <= 0
                            from: 0
                            to: 1
                            value: Math.min(1, Math.max(0, Number(updDialog.activeJob.progress || 0)))
                        }

                        Label {
                            Layout.fillWidth: true
                            visible: updDialog.thisIsActive && (Number(updDialog.activeJob.receivedBytes || 0) > 0 || Number(updDialog.activeJob.speedBytes || 0) > 0)
                            font.pixelSize: theme.textSize - 2
                            color: theme.muted
                            text: {
                                const parts = []
                                const recv = updDialog.formatBytes(updDialog.activeJob.receivedBytes)
                                const tot = updDialog.formatBytes(updDialog.activeJob.totalBytes)
                                if (recv && tot) parts.push(recv + " / " + tot)
                                else if (recv) parts.push(recv)
                                const spd = updDialog.formatBytes(updDialog.activeJob.speedBytes)
                                if (spd) parts.push(spd + "/s")
                                const eta = updDialog.formatEta(updDialog.activeJob.etaSeconds)
                                if (eta) parts.push("ETA " + eta)
                                return parts.join(" · ")
                            }
                        }

                        Label {
                            Layout.fillWidth: true
                            visible: !updDialog.thisBusy && !updDialog.thisIsArmed && progCard.resPhase === "done"
                            wrapMode: Text.Wrap
                            font.pixelSize: theme.textSize - 2
                            color: theme.foreground
                            text: {
                                const r = updDialog.thisResult.result || ({})
                                const lines = []
                                if (r.folder) lines.push(qsTr("Folder: %1").arg(String(r.folder)))
                                if (r.installed_version) lines.push(qsTr("Version: %1").arg(String(r.installed_version)))
                                lines.push(qsTr("Saves migrated: %1").arg(Number(r.saves_copied || 0)))
                                if (r.old_folder_removed) lines.push(qsTr("Old folder moved to Trash."))
                                else if (r.old_folder_warning) lines.push(String(r.old_folder_warning))
                                return lines.join("\n")
                            }
                        }
                    }
                }
            }
        }
    }
}

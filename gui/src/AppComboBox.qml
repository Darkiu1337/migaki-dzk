import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window

// Bespoke desktop dropdown whose popup always opens cleanly below (or above if
// near the window edge), never covering the trigger control itself.
Item {
    id: root

    property var model: []
    property string textRole: ""
    property int currentIndex: -1
    property string displayText: ""
    property var labelForItem: null
    property int fontSize: theme.textSize - 1
    property string placeholderText: ""
    property string accessibleLabel: ""
    property int measuredMaxLabelWidth: 0
    readonly property int fitWidth: Math.max(120, measuredMaxLabelWidth + 48)

    signal activated(int index)

    TextMetrics {
        id: optionMetrics
        font.pixelSize: root.fontSize
        font.weight: Font.DemiBold
    }

    function recomputeLabelWidth() {
        let maxW = 0
        for (let i = 0; i < count; ++i) {
            optionMetrics.text = textForIndex(i)
            maxW = Math.max(maxW, optionMetrics.width, optionMetrics.advanceWidth)
        }
        measuredMaxLabelWidth = Math.ceil(maxW)
    }

    Component.onCompleted: recomputeLabelWidth()
    onModelChanged: recomputeLabelWidth()
    onCountChanged: recomputeLabelWidth()
    onFontSizeChanged: recomputeLabelWidth()
    onTextRoleChanged: recomputeLabelWidth()
    onLabelForItemChanged: recomputeLabelWidth()

    readonly property int count: {
        if (!model) return 0
        if (typeof model.length === "number") return model.length
        if (typeof model.count === "number") return model.count
        return 0
    }

    function itemAt(idx) {
        if (!model || idx < 0 || idx >= count)
            return undefined
        if (typeof model.get === "function")
            return model.get(idx)
        return model[idx]
    }

    function textForIndex(idx) {
        const item = itemAt(idx)
        if (item === undefined || item === null)
            return ""
        if (typeof labelForItem === "function")
            return String(labelForItem(item, idx))
        if (textRole && typeof item === "object" && item[textRole] !== undefined)
            return String(item[textRole])
        return String(item)
    }

    readonly property string currentText: textForIndex(currentIndex)
    readonly property string effectiveDisplayText: displayText.length > 0 ? displayText : (currentText.length > 0 ? currentText : placeholderText)

    implicitWidth: 120
    implicitHeight: 34
    opacity: enabled ? 1.0 : 0.45
    activeFocusOnTab: true
    Accessible.role: Accessible.ComboBox
    Accessible.name: root.accessibleLabel.length > 0 ? root.accessibleLabel : root.effectiveDisplayText
    Accessible.description: root.accessibleLabel.length > 0 ? root.effectiveDisplayText : ""
    Accessible.focusable: true

    function togglePopup() {
        if (!enabled || count === 0)
            return
        if (menuPopup.opened) {
            menuPopup.close()
        } else {
            recomputeLabelWidth()
            const win = root.Window.window
            const fullH = menuPopup.fullPopupHeight
            let chosenH = fullH
            let targetY = root.height + 5
            if (win && win.height > 0 && win.width > 0) {
                const bottomY = root.mapToItem(null, 0, root.height).y
                const topY = root.mapToItem(null, 0, 0).y
                const spaceBelow = Math.floor(win.height - bottomY - 17)
                const spaceAbove = Math.floor(topY - 17)
                if (fullH <= spaceBelow) {
                    chosenH = fullH
                    targetY = root.height + 5
                } else if (fullH <= spaceAbove) {
                    chosenH = fullH
                    targetY = -chosenH - 5
                } else if (spaceAbove > spaceBelow) {
                    chosenH = Math.max(44, spaceAbove)
                    targetY = -chosenH - 5
                } else {
                    chosenH = Math.max(44, spaceBelow)
                    targetY = root.height + 5
                }
            } else {
                const visRows = Math.min(count, 10)
                chosenH = Math.max(44, visRows * menuPopup.rowH + Math.max(0, visRows - 1) * menuPopup.rowSpacing + menuPopup.pad * 2)
            }
            const willScroll = fullH > chosenH
            const scrollExtra = willScroll ? (popupSb.implicitWidth + 6) : 0
            const naturalW = measuredMaxLabelWidth + 52 + scrollExtra
            const maxWinW = (win && win.width > 0) ? Math.max(160, Math.floor(win.width - 24)) : naturalW
            const chosenW = Math.min(maxWinW, Math.max(root.width, 160, naturalW))
            let targetX = 0
            if (win && win.width > 0) {
                const leftX = root.mapToItem(null, 0, 0).x
                if (leftX + chosenW > win.width - 12)
                    targetX = Math.max(-leftX + 12, win.width - 12 - leftX - chosenW)
            }
            menuPopup.targetHeight = chosenH
            menuPopup.targetWidth = chosenW
            menuPopup.x = targetX
            menuPopup.y = targetY
            menuPopup.open()
        }
    }

    Keys.onSpacePressed: function(event) { togglePopup(); event.accepted = true }
    Keys.onReturnPressed: function(event) { togglePopup(); event.accepted = true }
    Keys.onEnterPressed: function(event) { togglePopup(); event.accepted = true }
    Keys.onEscapePressed: function(event) { if (menuPopup.opened) { menuPopup.close(); event.accepted = true } }
    Keys.onDownPressed: function(event) {
        if (!menuPopup.opened && count > 0) {
            const base = currentIndex >= 0 ? currentIndex : 0
            const next = Math.min(count - 1, base + 1)
            if (next !== currentIndex)
                activated(next)
            event.accepted = true
        }
    }
    Keys.onUpPressed: function(event) {
        if (!menuPopup.opened && count > 0) {
            const base = currentIndex >= 0 ? currentIndex : 0
            const prev = Math.max(0, base - 1)
            if (prev !== currentIndex)
                activated(prev)
            event.accepted = true
        }
    }

    // Trigger box
    Rectangle {
        id: triggerBg
        anchors.fill: parent
        radius: theme.controlRadius
        color: menuPopup.opened
               ? theme.surfaceElevatedHover
               : (triggerHover.hovered ? theme.surfaceElevatedHover : theme.surfaceElevated)
        border.width: 1
        border.color: menuPopup.opened
                      ? theme.accent
                      : (triggerHover.hovered || root.activeFocus ? theme.borderStrong : theme.borderSubtle)

        Behavior on color { ColorAnimation { duration: 95 } }
        Behavior on border.color { ColorAnimation { duration: 95 } }

        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 11
            anchors.rightMargin: 10
            spacing: 8

            Label {
                Layout.fillWidth: true
                text: root.effectiveDisplayText
                elide: Text.ElideRight
                font.pixelSize: root.fontSize
                font.weight: Font.Medium
                color: (root.currentIndex >= 0 || root.displayText.length > 0)
                       ? theme.foreground
                       : theme.muted
            }

            AppIcon {
                id: chevron
                name: "chevron-down"
                size: 13
                Layout.preferredWidth: 13
                Layout.preferredHeight: 13
                rotation: menuPopup.opened ? 180 : 0
                Behavior on rotation { NumberAnimation { duration: 110; easing.type: Easing.OutCubic } }
                color: menuPopup.opened
                       ? theme.accent
                       : (triggerHover.hovered ? theme.foreground : theme.textMuted)
            }
        }
    }

    HoverHandler {
        id: triggerHover
        enabled: root.enabled
        cursorShape: root.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
    }

    function setWindowPopupOpen(open) {
        const w = root.Window.window
        if (!w)
            return
        try {
            if (open) {
                w.comboPopupOpen = true
                w.comboPopupOwner = root
            } else if (w.comboPopupOwner === root) {
                w.comboPopupOpen = false
                w.comboPopupOwner = null
            }
        } catch (e) {}
    }

    TapHandler {
        enabled: root.enabled
        onTapped: {
            const w = root.Window.window
            if (w && w.comboPopupOpen && w.comboPopupOwner !== root)
                return
            root.forceActiveFocus()
            root.togglePopup()
        }
    }

    // Floating dropdown list — always opens cleanly below (or above near bottom edge)
    Popup {
        id: menuPopup
        objectName: "comboPopup"
        focus: true
        modal: true
        dim: false
        readonly property int rowH: 32
        readonly property int rowSpacing: 2
        readonly property int pad: 5
        readonly property int fullContentHeight: root.count > 0 ? (root.count * rowH + Math.max(0, root.count - 1) * rowSpacing) : 34
        readonly property int fullPopupHeight: Math.max(44, fullContentHeight + pad * 2)
        property int targetHeight: fullPopupHeight
        property int targetWidth: Math.max(root.width, 160)
        readonly property bool needsScroll: fullPopupHeight > height

        width: targetWidth
        height: targetHeight
        x: 0
        y: root.height + 5
        padding: pad
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutsideParent

        enter: Transition {
            NumberAnimation { property: "opacity"; from: 0.0; to: 1.0; duration: 85; easing.type: Easing.OutCubic }
        }
        exit: Transition {
            NumberAnimation { property: "opacity"; from: 1.0; to: 0.0; duration: 60 }
        }

        background: Rectangle {
            radius: theme.panelRadius
            color: theme.surface
            border.width: 1
            border.color: theme.borderStrong
        }

        contentItem: ListView {
            id: listView
            objectName: "comboListView"
            clip: true
            focus: true
            activeFocusOnTab: false
            model: root.model
            spacing: menuPopup.rowSpacing
            interactive: menuPopup.needsScroll
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: AppScrollBar {
                id: popupSb
                objectName: "comboScrollBar"
                policy: menuPopup.needsScroll ? ScrollBar.AsNeeded : ScrollBar.AlwaysOff
            }

            function moveCurrent(delta) {
                if (root.count <= 0) return
                const base = currentIndex >= 0 ? currentIndex : (root.currentIndex >= 0 ? root.currentIndex : 0)
                const next = Math.max(0, Math.min(root.count - 1, base + delta))
                currentIndex = next
                positionViewAtIndex(next, ListView.Contain)
            }

            function commitCurrent() {
                if (root.count <= 0)
                    return
                const idx = currentIndex >= 0 ? currentIndex
                                              : (root.currentIndex >= 0 ? root.currentIndex : 0)
                if (idx >= 0 && idx < root.count)
                    root.activated(idx)
            }

            Keys.onDownPressed: function(event) { moveCurrent(1); event.accepted = true }
            Keys.onUpPressed: function(event) { moveCurrent(-1); event.accepted = true }
            Keys.onPressed: function(event) {
                if (event.key === Qt.Key_Home && root.count > 0) {
                    currentIndex = 0; positionViewAtIndex(0, ListView.Beginning); event.accepted = true
                } else if (event.key === Qt.Key_End && root.count > 0) {
                    currentIndex = root.count - 1; positionViewAtIndex(root.count - 1, ListView.End); event.accepted = true
                }
            }
            Keys.onReturnPressed: function(event) {
                commitCurrent()
                menuPopup.close(); event.accepted = true
            }
            Keys.onEnterPressed: function(event) {
                commitCurrent()
                menuPopup.close(); event.accepted = true
            }
            Keys.onEscapePressed: function(event) { menuPopup.close(); event.accepted = true }

            delegate: Item {
                id: optRow
                required property int index
                required property var modelData
                readonly property bool isCurrent: index === (menuPopup.opened ? listView.currentIndex : root.currentIndex)
                readonly property string itemLabel: root.textForIndex(index)

                width: listView.width - (menuPopup.needsScroll ? popupSb.gutter : 0)
                height: menuPopup.rowH

                Rectangle {
                    anchors.fill: parent
                    radius: theme.controlRadius
                    color: optRow.isCurrent
                           ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.14)
                           : (optHover.hovered ? theme.surfaceHover
                                               : Qt.rgba(theme.foreground.r, theme.foreground.g, theme.foreground.b, 0))
                    border.width: optRow.isCurrent ? 1 : 0
                    border.color: Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.35)

                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 10
                        anchors.rightMargin: 10
                        spacing: 8

                        Label {
                            Layout.fillWidth: true
                            text: optRow.itemLabel
                            elide: Text.ElideRight
                            font.pixelSize: root.fontSize
                            font.weight: optRow.isCurrent ? Font.DemiBold : Font.Normal
                            color: optRow.isCurrent ? theme.accent : theme.foreground
                        }

                        Rectangle {
                            visible: optRow.isCurrent
                            Layout.preferredWidth: 6
                            Layout.preferredHeight: 6
                            radius: 3
                            color: theme.accent
                        }
                    }
                }

                HoverHandler {
                    id: optHover
                    cursorShape: Qt.PointingHandCursor
                }

                TapHandler {
                    onTapped: {
                        listView.currentIndex = optRow.index
                        root.activated(optRow.index)
                        // Keep the modal popup/guard alive through this event so
                        // releasing the mouse cannot activate the control behind.
                        Qt.callLater(function() {
                            if (menuPopup.opened)
                                menuPopup.close()
                        })
                    }
                }
            }
        }

        onOpened: {
            root.setWindowPopupOpen(true)
            if (root.currentIndex >= 0 && root.currentIndex < root.count) {
                listView.currentIndex = root.currentIndex
                listView.positionViewAtIndex(root.currentIndex, ListView.Contain)
            } else {
                listView.currentIndex = root.count > 0 ? 0 : -1
            }
            listView.forceActiveFocus()
            Qt.callLater(function() {
                if (menuPopup.opened)
                    listView.forceActiveFocus()
            })
        }
        onClosed: {
            listView.currentIndex = root.currentIndex
            root.forceActiveFocus()
            Qt.callLater(function() { root.setWindowPopupOpen(false) })
        }
    }
}

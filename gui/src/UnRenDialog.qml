import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts

// Native Linux UnRenPy submenu dialog for Ren'Py games (extract .rpa,
// decompile .rpyc/.rpymc, and toggle reversible UnRen tweaks).
Dialog {
    id: root
    objectName: "unrenDialog"

    required property bool rightToLeft

    property bool overwriteFiles: false
    property bool tryHarder: false

    readonly property var rpTools: (backend.selectedTools && backend.selectedTools.renpy) ? backend.selectedTools.renpy : ({})
    readonly property var unren: (rpTools && rpTools.unren) ? rpTools.unren : ({})
    readonly property var tweaks: (unren && unren.tweaks) ? unren.tweaks : ({})

    width: Math.min(640, parent ? parent.width - 40 : 640)
    height: Math.min(600, parent ? parent.height - 40 : 600)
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
        spacing: 12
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
                    text: qsTr("UnRenPy — Ren'Py Extractor & Tweaks")
                    font.pixelSize: theme.textSize + 3
                    font.weight: Font.DemiBold
                    color: theme.foreground
                }
                Label {
                    Layout.fillWidth: true
                    elide: Text.ElideMiddle
                    text: qsTr("%1 .rpa · %2 .rpyc · %3 .rpy · %4/4 tweaks active")
                              .arg(root.unren.rpa_count || 0)
                              .arg(root.unren.rpyc_count || 0)
                              .arg(root.unren.rpy_count || 0)
                              .arg(root.unren.active_tweak_count || 0)
                    font.pixelSize: theme.textSize - 2
                    color: theme.muted
                }
            }

            BusyIndicator {
                visible: backend.unrenBusy || backend.toolsBusy
                running: visible && root.visible && (backend.unrenBusy || backend.toolsBusy)
                Layout.preferredWidth: 18
                Layout.preferredHeight: 18
            }

            AppButton {
                text: qsTr("Close")
                onClicked: root.close()
            }
        }

        // Scrollable content
        Flickable {
            Layout.fillWidth: true
            Layout.fillHeight: true
            contentWidth: width
            contentHeight: contentCol.implicitHeight + 6
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: AppScrollBar { id: unrenSb }

            ColumnLayout {
                id: contentCol
                width: Math.max(0, parent.width - unrenSb.gutter)
                spacing: 10

                // --- Extraction & Decompilation ---
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: extractCol.implicitHeight + 18
                    radius: theme.panelRadius
                    color: theme.surface
                    border.width: 1
                    border.color: theme.borderSubtle

                    ColumnLayout {
                        id: extractCol
                        anchors.fill: parent
                        anchors.margins: 9
                        spacing: 8

                        Label {
                            text: qsTr("Archive Extraction & Decompilation")
                            font.weight: Font.DemiBold
                            font.pixelSize: theme.textSize - 1
                            color: theme.foreground
                        }

                        Flow {
                            Layout.fillWidth: true
                            spacing: 6

                            AppButton {
                                text: qsTr("1. Extract RPA Archives")
                                enabled: !backend.unrenBusy && (root.unren.rpa_count || 0) > 0
                                onClicked: backend.runUnrenAction("extract", root.overwriteFiles, root.tryHarder)
                            }
                            AppButton {
                                text: qsTr("2. Decompile .rpyc Scripts")
                                enabled: !backend.unrenBusy && (root.unren.rpyc_count || 0) > 0
                                onClicked: backend.runUnrenAction("decompile", root.overwriteFiles, root.tryHarder)
                            }
                            AppButton {
                                text: qsTr("Extract + Decompile")
                                enabled: !backend.unrenBusy && ((root.unren.rpa_count || 0) > 0 || (root.unren.rpyc_count || 0) > 0)
                                onClicked: backend.runUnrenAction("extract_decompile", root.overwriteFiles, root.tryHarder)
                            }
                            AppButton {
                                primary: true
                                text: qsTr("Run Full UnRen (All)")
                                enabled: !backend.unrenBusy
                                onClicked: backend.runUnrenAction("full", root.overwriteFiles, root.tryHarder)
                            }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 14

                            CheckBox {
                                text: qsTr("Overwrite existing extracted/decompiled files")
                                font.pixelSize: theme.textSize - 2
                                checked: root.overwriteFiles
                                onToggled: root.overwriteFiles = checked
                            }
                            CheckBox {
                                text: qsTr("Try harder (deobfuscate)")
                                font.pixelSize: theme.textSize - 2
                                checked: root.tryHarder
                                onToggled: root.tryHarder = checked
                            }
                            Item { Layout.fillWidth: true }
                        }
                    }
                }

                // --- Reversible UnRen Tweaks (Options 3-6) ---
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: tweaksCol.implicitHeight + 18
                    radius: theme.panelRadius
                    color: theme.surface
                    border.width: 1
                    border.color: theme.borderSubtle

                    ColumnLayout {
                        id: tweaksCol
                        anchors.fill: parent
                        anchors.margins: 9
                        spacing: 7

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 6
                            Label {
                                text: qsTr("Reversible Game Tweaks")
                                font.weight: Font.DemiBold
                                font.pixelSize: theme.textSize - 1
                                color: theme.foreground
                            }
                            Item { Layout.fillWidth: true }
                            AppButton {
                                text: qsTr("Enable All")
                                enabled: !backend.unrenBusy && !backend.toolsBusy
                                onClicked: backend.runUnrenAction("tweaks_on", false, false)
                            }
                            AppButton {
                                text: qsTr("Disable All")
                                enabled: !backend.unrenBusy && !backend.toolsBusy
                                onClicked: backend.runUnrenAction("tweaks_off", false, false)
                            }
                        }

                        Repeater {
                            model: [
                                {
                                    key: "unren_dev",
                                    title: qsTr("3. Console & Developer Menu (Shift+O / Shift+D)"),
                                    desc: qsTr("Creates game/unren-dev.rpy to unlock Ren'Py console and dev menu.")
                                },
                                {
                                    key: "unren_quick",
                                    title: qsTr("4. Quick Save & Quick Load (F5 / F9)"),
                                    desc: qsTr("Creates game/unren-quick.rpy binding F5 to Quick Save and F9 to Quick Load.")
                                },
                                {
                                    key: "unren_skip",
                                    title: qsTr("5. Force Skip Unseen Content (Ctrl / Tab)"),
                                    desc: qsTr("Creates game/unren-skip.rpy allowing fast-skipping unread text.")
                                },
                                {
                                    key: "unren_rollback",
                                    title: qsTr("6. Force Rollback (Scroll Wheel / PgUp)"),
                                    desc: qsTr("Creates game/unren-rollback.rpy to unblock rollback and mouse wheel rewind.")
                                }
                            ]

                            Rectangle {
                                required property var modelData
                                Layout.fillWidth: true
                                implicitHeight: twRow.implicitHeight + 10
                                radius: theme.controlRadius
                                color: theme.background
                                border.width: 1
                                border.color: theme.borderSubtle

                                RowLayout {
                                    id: twRow
                                    anchors.fill: parent
                                    anchors.leftMargin: 10
                                    anchors.rightMargin: 10
                                    anchors.topMargin: 5
                                    anchors.bottomMargin: 5
                                    spacing: 10

                                    ColumnLayout {
                                        Layout.fillWidth: true
                                        spacing: 1
                                        Label {
                                            text: modelData.title
                                            font.weight: Font.DemiBold
                                            font.pixelSize: theme.textSize - 1
                                            color: theme.foreground
                                        }
                                        Label {
                                            Layout.fillWidth: true
                                            text: modelData.desc
                                            wrapMode: Text.Wrap
                                            font.pixelSize: theme.textSize - 2
                                            color: theme.muted
                                        }
                                    }

                                    AppSwitch {
                                        label: modelData.title
                                        enabled: !backend.unrenBusy && !backend.toolsBusy
                                        checked: Boolean(root.tweaks && root.tweaks[modelData.key] && root.tweaks[modelData.key].active)
                                        onToggled: function(val) { backend.toggleTool(modelData.key, val) }
                                    }
                                }
                            }
                        }
                    }
                }

                // --- Output Log ---
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: 150
                    radius: theme.panelRadius
                    color: theme.surface
                    border.width: 1
                    border.color: theme.borderSubtle

                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: 8
                        spacing: 4

                        RowLayout {
                            Layout.fillWidth: true
                            Label {
                                text: qsTr("UnRenPy Log")
                                font.weight: Font.DemiBold
                                font.pixelSize: theme.textSize - 2
                                color: theme.muted
                            }
                            Item { Layout.fillWidth: true }
                            AppButton {
                                text: qsTr("Clear")
                                onClicked: backend.clearUnrenLog()
                            }
                        }

                        Flickable {
                            id: unrenLogFlick
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            clip: true
                            contentWidth: width
                            contentHeight: Math.max(height, unrenLogArea.implicitHeight)
                            boundsBehavior: Flickable.StopAtBounds
                            ScrollBar.vertical: AppScrollBar { id: unrenLogSb }
                            TextArea {
                                id: unrenLogArea
                                width: Math.max(0, unrenLogFlick.width - unrenLogSb.gutter)
                                height: implicitHeight
                                readOnly: true
                                wrapMode: TextEdit.Wrap
                                padding: 0
                                font.family: theme.monoFont
                                font.pixelSize: Math.max(10, theme.textSize - 3)
                                color: theme.foreground
                                background: null
                                text: backend.unrenLog || qsTr("Select an action above to extract archives, decompile scripts, or apply tweaks.")
                            }
                        }
                    }
                }
            }
        }
    }
}

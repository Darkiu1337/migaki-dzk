import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Sleek desktop shader variant card styled with Migaki's indigo & cyan/violet palette.
Rectangle {
    id: card

    required property string variantId
    required property string badge
    required property string tier
    required property string resolution
    required property int cost
    required property string note
    required property bool selected

    signal clicked()
    readonly property string humanName: variantId.indexOf("Clear") === 0
                                        ? variantId.replace(/_/g, " ")
                                        : qsTr("Restore %1").arg(variantId.replace(/_/g, " "))
    property string accessibleName: humanName

    activeFocusOnTab: true
    Accessible.role: Accessible.Button
    Accessible.name: accessibleName.length > 0 ? accessibleName : humanName
    Accessible.description: note
    Accessible.focusable: true
    Keys.onReturnPressed: function(event) { card.clicked(); event.accepted = true }
    Keys.onEnterPressed: function(event) { card.clicked(); event.accepted = true }
    Keys.onSpacePressed: function(event) { card.clicked(); event.accepted = true }

    clip: true
    implicitHeight: contentCol.implicitHeight + 16
    radius: theme.controlRadius
    color: selected
           ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, theme.light ? 0.13 : 0.14)
           : (cardHover.hovered ? theme.surfaceElevatedHover : theme.surfaceElevated)
    border.width: card.activeFocus ? 2 : 1
    border.color: card.activeFocus
                  ? theme.accent
                  : (selected
                     ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.65)
                     : (cardHover.hovered ? theme.borderStrong : theme.borderSubtle))

    HoverHandler {
        id: cardHover
        cursorShape: Qt.PointingHandCursor
    }
    TapHandler {
        onTapped: card.clicked()
    }

    ColumnLayout {
        id: contentCol
        anchors.fill: parent
        anchors.leftMargin: 11
        anchors.rightMargin: 11
        anchors.topMargin: 8
        anchors.bottomMargin: 8
        spacing: 4

        RowLayout {
            Layout.fillWidth: true
            spacing: 6

            Rectangle {
                implicitWidth: primaryBadgeLbl.implicitWidth + 10
                implicitHeight: 18
                radius: Math.max(3, theme.controlRadius - 2)
                readonly property string tag: card.badge === "SOFT" ? "CNN" : card.badge
                color: tag === "3D"
                       ? Qt.rgba(theme.accentSecondary.r, theme.accentSecondary.g, theme.accentSecondary.b, 0.18)
                       : Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.16)

                Label {
                    id: primaryBadgeLbl
                    anchors.centerIn: parent
                    text: parent.tag
                    font.pixelSize: Math.max(9, theme.textSize - 3)
                    font.weight: Font.DemiBold
                    font.letterSpacing: 0.4
                    color: parent.tag === "3D" ? theme.accentSecondary : theme.accent
                }
            }

            Rectangle {
                visible: card.badge === "SOFT"
                implicitWidth: softBadgeLbl.implicitWidth + 10
                implicitHeight: 18
                radius: Math.max(3, theme.controlRadius - 2)
                color: Qt.rgba(theme.colors.cyan.r, theme.colors.cyan.g, theme.colors.cyan.b, 0.16)

                Label {
                    id: softBadgeLbl
                    anchors.centerIn: parent
                    text: "SOFT"
                    font.pixelSize: Math.max(9, theme.textSize - 3)
                    font.weight: Font.DemiBold
                    font.letterSpacing: 0.4
                    color: theme.colors.cyan
                }
            }

            Label {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                Layout.maximumWidth: implicitWidth
                elide: Text.ElideRight
                text: card.variantId.indexOf("Clear") === 0
                      ? card.variantId.replace(/_/g, " ")
                      : qsTr("Restore %1").arg(card.variantId.replace(/_/g, " "))
                font.pixelSize: theme.textSize - 1
                font.weight: Font.DemiBold
                color: theme.foreground
            }

            Label {
                Layout.minimumWidth: 0
                elide: Text.ElideRight
                text: "(" + card.localizedTier + ")"
                font.pixelSize: theme.textSize - 2
                color: theme.muted
            }

            Item { Layout.fillWidth: true; Layout.minimumWidth: 0 }

            Label {
                text: {
                    void translator.language
                    return card.resolution === "Native 3D" ? qsTr("Native 3D") : card.resolution
                }
                font.pixelSize: theme.textSize - 2
                color: theme.muted
            }

            Row {
                spacing: 2
                Repeater {
                    model: 8
                    Rectangle {
                        required property int index
                        width: 3
                        height: 10
                        radius: 1.5
                        color: index < card.cost
                               ? (card.cost >= 6 ? theme.warning : theme.accent)
                               : Qt.rgba(theme.muted.r, theme.muted.g, theme.muted.b, 0.22)
                    }
                }
            }
        }

        Label {
            Layout.fillWidth: true
            text: card.localizedNote
            wrapMode: Text.Wrap
            font.pixelSize: theme.textSize - 2
            color: theme.muted
        }
    }

    readonly property string localizedTier: {
        void translator.language
        switch (card.tier) {
        case "Light": return qsTr("Light")
        case "Balanced": return qsTr("Balanced")
        case "Sharp": return qsTr("Sharp")
        case "Very Large": return qsTr("Very Large")
        case "Ultra": return qsTr("Ultra")
        case "Restore": return qsTr("Restore")
        case "Restore + AA": return qsTr("Restore + AA")
        case "Restore Vivid": return qsTr("Restore Vivid")
        default: return card.tier
        }
    }

    readonly property string localizedNote: {
        void translator.language
        switch (card.variantId) {
        case "S": return qsTr("Lightest neural network; fast on integrated GPUs and small windows.")
        case "M": return qsTr("Balanced sharpness and speed; great default for 720p/768p visual novels.")
        case "L": return qsTr("Strong line and texture reconstruction; ideal for 1080p visual novels.")
        case "VL": return qsTr("Larger network for fine high-res detail; high GPU cost.")
        case "UL": return qsTr("Heaviest network; maximum quality and VRAM/GPU usage.")
        case "Soft_S": return qsTr("Soft-tuned light network for aliased or downscaled art.")
        case "Soft_M": return qsTr("Soft-tuned balanced network; reduces ringing on gradients.")
        case "Soft_L": return qsTr("Soft-tuned strong network for soft artwork and blurred backgrounds.")
        case "Soft_VL": return qsTr("Soft-tuned very large network; heavy GPU cost.")
        case "Soft_UL": return qsTr("Soft-tuned ultra network; heaviest GPU cost.")
        case "Clear_Restore": return qsTr("3D: deband + denoised luma sharpen + edge-stopped clarity.")
        case "Clear_Restore_AA": return qsTr("3D: deband + SMAA + denoised sharpen + edge-stopped clarity.")
        case "Clear_Restore_Vivid": return qsTr("3D: deband + denoised sharpen + clarity + gentle vibrance.")
        default: return card.note
        }
    }
}

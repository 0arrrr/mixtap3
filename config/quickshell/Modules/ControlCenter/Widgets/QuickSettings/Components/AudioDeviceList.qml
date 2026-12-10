import QtQuick
import QtQuick.Layouts
import qs.Core
import qs.Core.Components
import qs.Core.Services

// Accordion list of audio devices (sinks or sources) under a slider.
Item {
    id: root

    property var model: []
    property var currentNode: null
    property bool isInput: false
    property bool expanded: false

    signal selected

    Layout.fillWidth: true
    Layout.preferredHeight: expanded ? listCol.implicitHeight : 0
    implicitHeight: Layout.preferredHeight
    clip: true
    visible: Layout.preferredHeight > 0 || expanded

    Behavior on Layout.preferredHeight {
        NumberAnimation {
            duration: Constants.animNormal
            easing.type: Easing.OutCubic
        }

    }

    ColumnLayout {
        id: listCol

        width: parent.width
        spacing: Constants.sizeXs

        ThemedText {
            visible: root.model.length === 0
            text: "Sin dispositivos"
            color: Theme.muted
            customSize: Constants.sizeSm
            Layout.fillWidth: true
            horizontalAlignment: Text.AlignHCenter
        }

        Repeater {
            model: root.model

            delegate: Rectangle {
                id: row

                required property var modelData
                readonly property bool isCurrent: modelData === root.currentNode

                Layout.fillWidth: true
                implicitHeight: Constants.size3Xl + Constants.sizeSm
                radius: Constants.sizeSm
                color: rowHover.hovered ? Theme.bgSecondary : Theme.bgTertiary
                border.width: 1
                border.color: isCurrent ? Theme.accent : Theme.border

                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: Constants.sizeSm
                    anchors.rightMargin: Constants.sizeSm
                    spacing: Constants.sizeSm

                    SvgIcon {
                        icon: AudioService.deviceIcon(row.modelData, root.isInput)
                        iconColor: row.isCurrent ? Theme.accent : Theme.fg
                        iconSize: Constants.sizeLg
                        flat: true
                        Layout.alignment: Qt.AlignVCenter
                    }

                    ThemedText {
                        text: AudioService.deviceLabel(row.modelData)
                        color: row.isCurrent ? Theme.accent : Theme.fg
                        font.bold: row.isCurrent
                        customSize: Constants.sizeSm
                        Layout.fillWidth: true
                        Layout.alignment: Qt.AlignVCenter
                        elide: Text.ElideRight
                    }

                }

                HoverHandler {
                    id: rowHover

                    cursorShape: Qt.PointingHandCursor
                }

                TapHandler {
                    onTapped: {
                        if (root.isInput)
                            AudioService.setDefaultSource(row.modelData);
                        else
                            AudioService.setDefaultSink(row.modelData);

                        root.selected();
                    }
                }

            }

        }

    }

}

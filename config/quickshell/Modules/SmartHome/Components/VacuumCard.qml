import QtQuick
import QtQuick.Layouts
import qs.Core
import qs.Core.Components

Card {
    id: root

    property var device: ({
    })
    property bool busy: false
    readonly property bool online: device.online !== false
    readonly property var suctionLevels: ["gentle", "normal", "strong"]

    // Nothing here waits to be sent; the property keeps the cards uniform.
    readonly property bool interacting: false

    signal command(var args)

    function _send(args) {
        root.command(["vacuum", "--device=" + root.device.name].concat(args));
    }

    cardRadius: Constants.sizeLg
    opacity: online ? 1 : 0.5
    implicitHeight: body.implicitHeight + contentPadding * 2

    ColumnLayout {
        id: body

        anchors.left: parent.left
        anchors.right: parent.right
        spacing: Constants.sizeMd

        RowLayout {
            Layout.fillWidth: true
            spacing: Constants.sizeMd

            SvgIcon {
                icon: "robot-vacuum"
                flat: true
                iconSize: Constants.size2Xl
                iconColor: (root.online && root.device.cleaning) ? Theme.accent : Theme.muted
            }

            ColumnLayout {
                spacing: 0
                Layout.fillWidth: true

                ThemedText {
                    text: root.device.name || ""
                    font.bold: true
                    customSize: Constants.sizeMd
                    elide: Text.ElideRight
                    Layout.fillWidth: true
                }

                ThemedText {
                    text: !root.online ? (root.device.error || "Offline") : ((root.device.cleaning ? "Cleaning" : (root.device.status || "Unknown")) + (root.device.battery !== null && root.device.battery !== undefined ? " · " + root.device.battery + "%" : ""))
                    color: Theme.muted
                    elide: Text.ElideRight
                    Layout.fillWidth: true
                }

            }

            Rectangle {
                width: Constants.sizeXs
                height: Constants.sizeXs
                radius: width / 2
                color: root.online ? Theme.accent : Theme.muted
            }

        }

        RowLayout {
            visible: root.online
            Layout.fillWidth: true
            spacing: Constants.sizeXs

            ThemedButton {
                text: "Start"
                disabled: root.busy
                onClicked: root._send(["start"])
            }

            ThemedButton {
                text: "Pause"
                disabled: root.busy
                onClicked: root._send(["pause"])
            }

            ThemedButton {
                text: "Dock"
                disabled: root.busy
                onClicked: root._send(["dock"])
            }

        }

        RowLayout {
            visible: root.online && root.device.suction !== null && root.device.suction !== undefined
            Layout.fillWidth: true
            spacing: Constants.sizeXs

            ThemedText {
                text: "Suction"
                font.bold: true
                color: Theme.muted
                Layout.rightMargin: Constants.sizeXs
            }

            Repeater {
                model: root.suctionLevels

                ThemedButton {
                    required property string modelData

                    text: modelData
                    textColor: modelData === root.device.suction ? Theme.accent : Theme.fg
                    disabled: root.busy
                    onClicked: root._send(["suction", modelData])
                }

            }

        }

    }

}

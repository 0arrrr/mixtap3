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
    // Light colours are data sent to the bulb, not UI chrome.
    readonly property var presets: ["#ff3b30", "#ff9500", "#ffd60a", "#34c759", "#00c7be", "#0a84ff", "#bf5af2", "#ff2d92"]
    property string _pendingColor: ""
    // True while the slider is held or a brightness command is waiting to be sent.
    readonly property bool interacting: brightnessSlider.pressed || _brightnessTimer.running

    signal command(var args)

    function _send(args) {
        root.command(["light", "--device=" + root.device.name].concat(args));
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
                icon: "lightbulb"
                flat: true
                iconSize: Constants.size2Xl
                iconColor: (root.online && root.device.on) ? Theme.accent : Theme.muted
            }

            ThemedText {
                text: root.device.name || ""
                font.bold: true
                customSize: Constants.sizeMd
                Layout.fillWidth: true
                elide: Text.ElideRight
            }

            Rectangle {
                width: Constants.sizeXs
                height: Constants.sizeXs
                radius: width / 2
                color: root.online ? Theme.accent : Theme.muted
            }

            ThemedButton {
                visible: root.online
                text: root.device.on ? "On" : "Off"
                disabled: root.busy
                onClicked: root._send([root.device.on ? "off" : "on"])
            }

        }

        ThemedText {
            visible: !root.online
            text: root.device.error || "Offline"
            color: Theme.muted
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }

        ThemedSlider {
            id: brightnessSlider

            visible: root.online
            label: "Brightness"
            from: 1
            to: 100
            value: root.device.brightness !== undefined ? root.device.brightness : 0
            enabled: !root.busy && root.device.on === true
            onMoved: (val) => {
                _brightnessTimer.val = Math.round(val);
                _brightnessTimer.restart();
            }

            // Sent shortly after the last move, so a drag sends one command.
            Timer {
                id: _brightnessTimer

                property int val: 0

                interval: 400
                onTriggered: root._send(["brightness", String(val)])
            }

        }

        RowLayout {
            visible: root.online
            Layout.fillWidth: true
            spacing: Constants.sizeXs

            ThemedText {
                text: "Colour"
                font.bold: true
                color: Theme.muted
                Layout.rightMargin: Constants.sizeXs
            }

            Rectangle {
                width: Constants.size2Xl
                height: Constants.size2Xl
                radius: width / 2
                color: root.device.color || Theme.muted
                border.width: 2
                border.color: Theme.border
                visible: root.device.mode === "colour"
            }

            Repeater {
                model: [Theme.accent.toString(), Theme.accentComplementary.toString()].concat(root.presets)

                Rectangle {
                    required property string modelData

                    width: Constants.sizeXl
                    height: Constants.sizeXl
                    radius: width / 2
                    color: modelData
                    border.width: 1
                    border.color: Theme.border
                    opacity: root.busy ? 0.5 : 1

                    MouseArea {
                        anchors.fill: parent
                        enabled: !root.busy
                        cursorShape: Qt.PointingHandCursor
                        onClicked: {
                            // Theme colours may carry an alpha channel; send #rrggbb.
                            let c = Qt.color(parent.modelData);
                            const hex = (v) => ("0" + Math.round(v * 255).toString(16)).slice(-2);
                            root._send(["color", "#" + hex(c.r) + hex(c.g) + hex(c.b)]);
                        }
                    }

                }

            }

            Item {
                Layout.fillWidth: true
            }

            ThemedButton {
                text: "White"
                disabled: root.busy
                onClicked: root._send(["white"])
            }

        }

    }

}

import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import qs.Core
import qs.Core.Components

// One fan channel: a slider that sets a fixed speed through the
// CoolerControl daemon (persisted by the daemon itself) and an
// "Auto" button that hands the channel back to the hardware default.
Item {
    id: root

    required property var fan
    property bool isVisible: true

    signal actionDone()

    readonly property string helper: Quickshell.shellDir + "/Scripts/system/hwcontrol.py"
    readonly property bool controllable: !!(fan && fan.controllable)
    readonly property int effectiveValue: {
        if (!fan)
            return 50;

        if (fan.mode === "manual" && fan.speed_fixed !== null && fan.speed_fixed !== undefined)
            return fan.speed_fixed;

        if (fan.duty !== null && fan.duty !== undefined)
            return Math.round(fan.duty);

        return 50;
    }

    property int pendingValue: 0
    property bool dragging: false

    implicitWidth: fanRow.implicitWidth
    implicitHeight: fanRow.implicitHeight

    function applyValue(val) {
        root.pendingValue = Math.round(val);
        if (!setThrottle.running)
            setThrottle.start();

    }

    ColumnLayout {
        id: fanRow

        anchors.fill: parent
        spacing: Constants.size2Xs

        RowLayout {
            Layout.fillWidth: true
            spacing: Constants.sizeSm

            ThemedText {
                text: (fan ? fan.label : "") + (fan && fan.device_name ? " · " + fan.device_name : "")
                customSize: Constants.sizeMd
                font.bold: true
                color: Theme.fg
                Layout.fillWidth: true
                elide: Text.ElideRight
            }

            ThemedText {
                text: {
                    if (!fan)
                        return "";

                    let parts = [];
                    if (fan.rpm !== null && fan.rpm !== undefined)
                        parts.push(Math.round(fan.rpm) + " RPM");

                    if (fan.mode === "manual")
                        parts.push("manual");
                    else if (fan.mode === "profile")
                        parts.push("curve");

                    return parts.join(" • ");
                }
                customSize: Constants.sizeXs
                color: Theme.muted
            }

            ThemedButton {
                text: "Auto"
                visible: root.controllable && fan && fan.mode !== "default"
                Layout.preferredWidth: 56
                onClicked: autoProcess.running = true
            }

        }

        ThemedSlider {
            id: slider

            Layout.fillWidth: true
            icon: "fan"
            value: root.dragging ? root.pendingValue : root.effectiveValue
            enabled: root.controllable
            showValue: root.controllable
            onPressedChanged: {
                root.dragging = pressed;
                if (!pressed)
                    root.actionDone();

            }
            onMoved: (val) => {
                root.applyValue(val);
            }
        }

    }

    Timer {
        id: setThrottle

        interval: 180
        repeat: false
        onTriggered: {
            if (!setProcess.running) {
                setProcess.command = [root.helper, "fan-set", fan.device_uid, fan.channel, String(root.pendingValue)];
                setProcess.running = true;
            } else {
                restart();
            }
        }
    }

    Process {
        id: setProcess

        onRunningChanged: {
            if (!running)
                root.actionDone();

        }
    }

    Process {
        id: autoProcess

        command: [root.helper, "fan-auto", fan ? fan.device_uid : "", fan ? fan.channel : ""]
        onRunningChanged: {
            if (!running)
                root.actionDone();

        }
    }

}

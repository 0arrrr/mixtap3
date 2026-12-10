import QtQuick
import QtQuick.Dialogs
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import qs.Core
import qs.Core.Components

// One OpenRGB device: mode chips plus a colour picker. Changes are
// saved by the helper and re-applied at login (mixtap3-hwcontrol
// user service), so they survive reboots.
Item {
    id: root

    required property var device
    property var savedEntry: ({})
    property bool isVisible: true
    property string errorText: ""

    signal actionDone()

    readonly property string helper: Quickshell.shellDir + "/Scripts/system/hwcontrol.py"
    readonly property string presetColors: "#FF0000,#FF8000,#FFFF00,#00FF00,#00FFFF,#0000FF,#8000FF,#FF00FF,#FFFFFF"

    implicitWidth: rgbRow.implicitWidth
    implicitHeight: rgbRow.implicitHeight

    function applyMode(mode) {
        root.errorText = "";
        rgbProcess.command = [root.helper, "rgb-set", "--device", String(device.index), "--mode", mode];
        rgbProcess.running = true;
    }

    function applyColor(hex) {
        root.errorText = "";
        rgbProcess.command = [root.helper, "rgb-set", "--device", String(device.index), "--color", hex];
        rgbProcess.running = true;
    }

    ColumnLayout {
        id: rgbRow

        anchors.fill: parent
        spacing: Constants.sizeSm

        RowLayout {
            Layout.fillWidth: true
            spacing: Constants.sizeSm

            SvgIcon {
                icon: "color-palette"
                iconSize: 18
                flat: true
                Layout.alignment: Qt.AlignVCenter
            }

            ThemedText {
                text: device ? device.name : ""
                customSize: Constants.sizeMd
                font.bold: true
                color: Theme.fg
                Layout.fillWidth: true
                elide: Text.ElideRight
            }

            ThemedText {
                text: device ? device.type : ""
                customSize: Constants.sizeXs
                color: Theme.muted
            }

        }

        Flow {
            Layout.fillWidth: true
            spacing: Constants.sizeXs
            visible: device && device.modes && device.modes.length > 0

            Repeater {
                model: device ? device.modes : []

                Rectangle {
                    required property string modelData

                    readonly property bool isActive: device && modelData === device.active_mode

                    width: modeLabel.implicitWidth + Constants.sizeLg * 2
                    height: modeLabel.implicitHeight + Constants.sizeSm * 2
                    radius: height / 2
                    color: isActive ? Theme.accent : Theme.bgTertiary
                    scale: modeMouse.pressed ? 0.96 : 1

                    ThemedText {
                        id: modeLabel

                        anchors.centerIn: parent
                        text: parent.modelData
                        customSize: Constants.sizeXs
                        font.bold: parent.isActive
                        color: parent.isActive ? Theme.bg : Theme.fg
                    }

                    MouseArea {
                        id: modeMouse

                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.applyMode(parent.modelData)
                    }

                }

            }

        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Constants.sizeXs

            Repeater {
                model: root.presetColors.split(",")

                Rectangle {
                    required property string modelData

                    width: Constants.sizeLg + 4
                    height: width
                    radius: width / 2
                    color: modelData
                    border.width: 1
                    border.color: Theme.border
                    scale: swatchMouse.pressed ? 0.9 : 1

                    MouseArea {
                        id: swatchMouse

                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.applyColor(parent.modelData.replace("#", ""))
                    }

                }

            }

            Rectangle {
                width: Constants.sizeLg + 4
                height: width
                radius: width / 2
                color: customMouse.containsMouse ? Theme.bgTertiary : Theme.bgSecondary
                border.width: 1
                border.color: Theme.accent

                SvgIcon {
                    anchors.centerIn: parent
                    icon: "plus"
                    iconSize: 14
                    flat: true
                }

                MouseArea {
                    id: customMouse

                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: colorDialog.open()
                }

            }

            ThemedText {
                text: savedEntry && savedEntry.color ? "#" + savedEntry.color : ""
                customSize: Constants.sizeXs
                color: Theme.muted
                visible: text !== ""
            }

        }

        ThemedText {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            text: root.errorText
            customSize: Constants.sizeXs
            color: Theme.accent
            visible: text !== ""
        }

    }

    ColorDialog {
        id: colorDialog

        title: "RGB colour"
        onAccepted: root.applyColor(Qt.colorEqual(selectedColor, "transparent") ? "000000" : selectedColor.toString().replace("#", "").slice(0, 6))
    }

    Process {
        id: rgbProcess

        stdout: SplitParser {
            onRead: (data) => {
                if (!data)
                    return ;

                try {
                    let parsed = JSON.parse(data.trim());
                    if (parsed.ok === false && parsed.error)
                        root.errorText = String(parsed.error).split("\n").pop().trim().slice(0, 160);
                } catch (e) {
                }
            }
        }
        onRunningChanged: {
            if (!running)
                root.actionDone();

        }
    }

}

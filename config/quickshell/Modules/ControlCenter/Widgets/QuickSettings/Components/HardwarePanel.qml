import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import qs.Core
import qs.Core.Components

// Fans & RGB page of the Control Center (hwcontrol component).
// One status poll feeds both sections; fan/RGB actions re-poll when
// they finish so readouts stay truthful without a tight loop.
Item {
    id: root

    property bool isVisible: false
    property var fans: []
    property var rgbDevices: []
    property var rgbState: ({})
    property bool ccAvailable: false
    property bool rgbAvailable: false

    readonly property string helper: Quickshell.shellDir + "/Scripts/system/hwcontrol.py"

    implicitWidth: panelCol.implicitWidth
    implicitHeight: panelCol.implicitHeight

    function refresh() {
        if (!statusProcess.running)
            statusProcess.running = true;

    }

    Flickable {
        anchors.fill: parent
        contentHeight: panelCol.implicitHeight
        boundsBehavior: Flickable.StopAtBounds
        clip: true

        ColumnLayout {
            id: panelCol

            width: parent.width
            spacing: Constants.sizeLg

            // ---- Fans -------------------------------------------------
            ColumnLayout {
                Layout.fillWidth: true
                spacing: Constants.sizeSm
                visible: root.ccAvailable && root.fans.length > 0

                ThemedText {
                    text: "Fans"
                    customSize: Constants.sizeMd
                    font.bold: true
                    color: Theme.fg
                }

                Card {
                    Layout.fillWidth: true
                    cardRadius: Constants.sizeSm
                    useBorder: false
                    backgroundColor: Theme.bgSecondary
                    contentPadding: Constants.sizeLg

                    ColumnLayout {
                        anchors.fill: parent
                        spacing: Constants.sizeMd

                        Repeater {
                            model: root.fans

                            FanControlRow {
                                required property var modelData

                                Layout.fillWidth: true
                                fan: modelData
                                isVisible: root.isVisible
                                onActionDone: root.refresh()
                            }

                        }

                    }

                }

            }

            ThemedText {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                customSize: Constants.sizeSm
                color: Theme.muted
                visible: !root.ccAvailable
                text: "CoolerControl daemon is not running. Enable the RGB & Fans component or run: sudo systemctl enable --now coolercontrold"
            }

            ThemedText {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                customSize: Constants.sizeSm
                color: Theme.muted
                visible: root.ccAvailable && root.fans.length === 0
                text: "No controllable fans detected yet. On many AM5 boards the SuperIO driver (nct6687) must be loaded first — see `mixtap3 doctor`."
            }

            // ---- RGB --------------------------------------------------
            ColumnLayout {
                Layout.fillWidth: true
                spacing: Constants.sizeSm
                visible: root.rgbAvailable && root.rgbDevices.length > 0

                ThemedText {
                    text: "RGB"
                    customSize: Constants.sizeMd
                    font.bold: true
                    color: Theme.fg
                }

                Card {
                    Layout.fillWidth: true
                    cardRadius: Constants.sizeSm
                    useBorder: false
                    backgroundColor: Theme.bgSecondary
                    contentPadding: Constants.sizeLg

                    ColumnLayout {
                        anchors.fill: parent
                        spacing: Constants.sizeLg

                        Repeater {
                            model: root.rgbDevices

                            RgbDeviceRow {
                                required property var modelData

                                Layout.fillWidth: true
                                device: modelData
                                savedEntry: root.rgbState[String(modelData.index)] || root.rgbState[modelData.name] || ({})
                                isVisible: root.isVisible
                                onActionDone: root.refresh()
                            }

                        }

                    }

                }

            }

            ThemedText {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                customSize: Constants.sizeSm
                color: Theme.muted
                visible: !root.rgbAvailable
                text: "OpenRGB is not available. Install it with the RGB & Fans component (mixtap3 components)."
            }

            ThemedText {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                customSize: Constants.sizeSm
                color: Theme.muted
                visible: root.rgbAvailable && root.rgbDevices.length === 0
                text: "OpenRGB detected no RGB devices."
            }

        }

    }

    Timer {
        interval: 4000
        running: root.isVisible
        repeat: true
        triggeredOnStart: true
        onTriggered: root.refresh()
    }

    Process {
        id: statusProcess

        command: [root.helper, "status"]
        stdout: SplitParser {
            onRead: (data) => {
                if (!data)
                    return ;

                try {
                    let parsed = JSON.parse(data.trim());
                    root.fans = parsed.fans || [];
                    root.ccAvailable = !!(parsed.coolercontrol || {}).available;
                    root.rgbDevices = ((parsed.rgb || {}).devices || []);
                    root.rgbAvailable = !!(parsed.rgb || {}).available;
                    root.rgbState = parsed.rgb_state || ({});
                } catch (e) {
                }
            }
        }

    }

}

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import qs.Core
import qs.Core.Components
import qs.Core.Services
import qs.Core.Windows
import qs.Modules.Settings.Components
import qs.Modules.SmartHome.Components

AppWindow {
    id: root

    property var devices: []
    property bool loaded: false
    property bool installed: true
    property bool configured: true
    property bool syncTheme: false
    property string syncMode: "wallpaper"
    property string customColor: "#ff6a00"
    property bool offOnShutdown: true
    property bool loginRequested: false
    readonly property bool showLogin: loaded && installed && (!configured || loginRequested)
    readonly property var swatches: ["#ff3b30", "#ff9500", "#ffd60a", "#34c759", "#00c7be", "#0a84ff", "#bf5af2", "#ff2d92", "#ffffff"]
    property string errorText: ""
    property bool busy: false
    property var _queue: []
    property bool _isStatusCall: false
    property var _lastArgs: []

    // Run one backend call. Calls never overlap: actions are queued, a poll
    // is dropped while something else runs.
    function run(args) {
        if (busy) {
            if (args[0] !== "status")
                _queue.push(args);

            return ;
        }
        busy = true;
        _lastArgs = args;
        _isStatusCall = args[0] === "status";
        proc.command = ["python3", Quickshell.shellDir + "/Scripts/tuya/mixtap3_tuya.py"].concat(args);
        proc.running = true;
    }

    function refresh() {
        run(["status"]);
    }

    // True while a card has a slider held or a command waiting to be sent.
    function _anyInteracting() {
        for (let i = 0; i < cards.count; i++) {
            let holder = cards.itemAt(i);
            if (holder && holder.item && holder.item.interacting === true)
                return true;

        }
        return false;
    }

    // Assigning a new array rebuilds every card, which would cancel a drag
    // and drop a pending brightness command. So skip identical lists and
    // wait for the next poll while a card is being used.
    function _setDevices(list) {
        if (JSON.stringify(list) === JSON.stringify(devices))
            return ;

        if (_anyInteracting())
            return ;

        devices = list;
    }

    function _handle(res) {
        if (!res) {
            errorText = "No valid answer from the Tuya helper";
            return ;
        }
        if (res.ok === false) {
            errorText = res.error || "Command failed";
            return ;
        }
        errorText = "";
        if (_isStatusCall) {
            installed = res.installed !== false;
            configured = res.configured !== false;
            syncTheme = res.sync_theme === true;
            syncMode = res.sync_mode || "wallpaper";
            customColor = res.custom_color || "#ff6a00";
            offOnShutdown = res.off_on_shutdown !== false;
            _setDevices(res.devices || []);
            loaded = true;
        } else if (_lastArgs[0] === "config") {
            // Show the saved value at once, then confirm with a status call.
            if (res.sync_mode !== undefined)
                syncMode = res.sync_mode;

            if (res.custom_color !== undefined)
                customColor = res.custom_color;

            _queue.push(["status"]);
        } else if (res.devices) {
            // Merge the returned device states into the list.
            let merged = devices.slice();
            for (let d of res.devices) {
                let i = merged.findIndex((m) => m.name === d.name);
                if (i >= 0)
                    merged[i] = d;
                else
                    merged.push(d);
            }
            _setDevices(merged);
        }
    }

    widgetId: "smarthome"
    windowTitle: "Mixtap3 Smart home"
    contentPadding: 0
    onIsOpenChanged: {
        if (isOpen) {
            loaded = false;
            errorText = "";
            refresh();
        } else {
            loginRequested = false;
            login.cancel();
        }
    }

    function _hexColor(c) {
        const hex = (v) => ("0" + Math.round(v * 255).toString(16)).slice(-2);
        return "#" + hex(c.r) + hex(c.g) + hex(c.b);
    }

    function _setCustomColor(text) {
        let t = text.trim();
        if (!/^#?[0-9a-fA-F]{6}$/.test(t))
            return false;

        run(["config", "custom_color", t.charAt(0) === "#" ? t : "#" + t]);
        return true;
    }

    Process {
        id: proc

        onExited: {
            let res = null;
            try {
                res = JSON.parse(out.text);
            } catch (e) {
                res = null;
            }
            root._handle(res);
            root.busy = false;
            if (root._queue.length > 0)
                root.run(root._queue.shift());
        }

        stdout: StdioCollector {
            id: out
        }

    }

    Timer {
        interval: 10000
        repeat: true
        running: root.isOpen
        onTriggered: root.refresh()
    }

    ColumnLayout {
        Layout.fillWidth: true
        Layout.fillHeight: true
        spacing: 0

        AppHeader {
            title: "Smart home"
            category: "TUYA"
            subtitle: root.loaded ? root.devices.length + (root.devices.length === 1 ? " device" : " devices") : "Loading..."
            showDivider: false
        }

        ThemedText {
            visible: root.errorText !== ""
            text: root.errorText
            color: Theme.accentComplementary
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
            Layout.leftMargin: Constants.sizeLg
            Layout.rightMargin: Constants.sizeLg
            Layout.bottomMargin: Constants.sizeXs
        }

        ThemedText {
            visible: !root.loaded && root.errorText === ""
            text: "Loading devices..."
            color: Theme.muted
            Layout.alignment: Qt.AlignHCenter
            Layout.topMargin: Constants.size2Xl
        }

        ThemedText {
            visible: root.loaded && !root.installed
            text: "Install python-tinytuya (enable the Tuya devices component)"
            color: Theme.muted
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
            Layout.margins: Constants.sizeLg
        }

        TuyaLogin {
            id: login

            visible: root.showLogin
            canClose: root.configured
            Layout.fillWidth: true
            Layout.fillHeight: true
            onClosed: root.loginRequested = false
            onFinished: {
                root.loginRequested = false;
                root.loaded = false;
                root.refresh();
            }
        }

        ThemedText {
            visible: root.loaded && root.installed && root.configured && !root.showLogin && root.devices.length === 0
            text: "No devices found"
            color: Theme.muted
            Layout.alignment: Qt.AlignHCenter
            Layout.topMargin: Constants.size2Xl
        }

        ScrollView {
            id: scroll

            visible: root.loaded && root.installed && root.configured && !root.showLogin
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.leftMargin: Constants.sizeLg
            Layout.rightMargin: Constants.sizeLg
            contentWidth: availableWidth
            clip: true

            ColumnLayout {
                width: scroll.availableWidth
                spacing: Constants.sizeMd

                Repeater {
                    id: cards

                    model: root.devices

                    Loader {
                        required property var modelData

                        Layout.fillWidth: true
                        sourceComponent: modelData.type === "vacuum" ? vacuumComp : lightComp

                        Component {
                            id: lightComp

                            LightCard {
                                device: modelData
                                busy: root.busy
                                onCommand: (args) => root.run(args)
                            }

                        }

                        Component {
                            id: vacuumComp

                            VacuumCard {
                                device: modelData
                                busy: root.busy
                                onCommand: (args) => root.run(args)
                            }

                        }

                    }

                }

                Divider {
                }

                SettingToggle {
                    label: "Sync light with wallpaper"
                    bindTarget: root
                    bindProperty: "syncTheme"
                    enabled: !root.busy
                    onToggled: (value) => root.run(["config", "sync_theme", value ? "on" : "off"])
                }

                SettingSegmented {
                    label: "Light colour"
                    description: "Applies to lights that are on"
                    enabled: root.syncTheme && !root.busy
                    opacity: enabled ? 1 : 0.5
                    model: [{
                        "text": "Wallpaper",
                        "value": "wallpaper"
                    }, {
                        "text": "Complementary",
                        "value": "complementary"
                    }, {
                        "text": "Custom",
                        "value": "custom"
                    }]
                    currentValue: root.syncMode
                    onActivated: (val) => root.run(["config", "sync_mode", val])
                }

                RowLayout {
                    visible: root.syncMode === "custom"
                    enabled: root.syncTheme && !root.busy
                    opacity: enabled ? 1 : 0.5
                    Layout.fillWidth: true
                    spacing: Constants.sizeXs

                    Repeater {
                        model: [Theme.accent.toString()].concat(root.swatches)

                        Rectangle {
                            required property string modelData
                            readonly property string hex: root._hexColor(Qt.color(modelData))

                            width: Constants.size2Xl
                            height: Constants.size2Xl
                            radius: width / 2
                            color: modelData
                            border.width: hex === root.customColor ? 3 : 1
                            border.color: hex === root.customColor ? Theme.fg : Theme.border

                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: root.run(["config", "custom_color", parent.hex])
                            }

                        }

                    }

                    Item {
                        Layout.fillWidth: true
                    }

                    ThemedTextField {
                        id: hexField

                        Layout.fillWidth: false
                        Layout.preferredWidth: 110
                        placeholderText: "#rrggbb"
                        text: root.customColor

                        Connections {
                            function onAccepted() {
                                root._setCustomColor(hexField.textField.text);
                            }

                            target: hexField.textField
                        }

                    }

                }

                SettingToggle {
                    label: "Turn lights off on shutdown"
                    description: "When the computer powers off or restarts"
                    bindTarget: root
                    bindProperty: "offOnShutdown"
                    enabled: !root.busy
                    onToggled: (value) => root.run(["config", "off_on_shutdown", value ? "on" : "off"])
                }

                SettingRowTemplate {
                    label: "Smart Life account"
                    description: "Log in again to refresh the devices and keys"

                    ThemedButton {
                        text: "Log in again"
                        disabled: root.busy
                        onClicked: root.loginRequested = true
                    }

                }

            }

        }

        Item {
            Layout.fillHeight: true
            visible: !scroll.visible && !root.showLogin
        }

    }

}

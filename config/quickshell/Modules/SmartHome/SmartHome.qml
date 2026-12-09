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
            _setDevices(res.devices || []);
            loaded = true;
        } else if (_lastArgs[0] === "config") {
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
        }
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

        ThemedText {
            visible: root.loaded && root.installed && !root.configured
            text: "Run the tinytuya wizard, then: python3 ~/.config/quickshell/Scripts/tuya/mixtap3_tuya.py import devices.json — see docs/SMART_HOME.md"
            color: Theme.muted
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
            Layout.margins: Constants.sizeLg
        }

        ThemedText {
            visible: root.loaded && root.installed && root.configured && root.devices.length === 0
            text: "No devices found"
            color: Theme.muted
            Layout.alignment: Qt.AlignHCenter
            Layout.topMargin: Constants.size2Xl
        }

        ScrollView {
            id: scroll

            visible: root.loaded && root.installed && root.configured && root.devices.length > 0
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

            }

        }

        Item {
            Layout.fillHeight: true
            visible: !scroll.visible
        }

        RowLayout {
            visible: root.loaded && root.installed && root.configured
            Layout.fillWidth: true
            Layout.margins: Constants.sizeLg
            spacing: Constants.sizeMd

            SettingToggle {
                label: "Sync light with wallpaper"
                bindTarget: root
                bindProperty: "syncTheme"
                enabled: !root.busy
                onToggled: (value) => root.run(["config", "sync_theme", value ? "on" : "off"])
            }

        }

    }

}

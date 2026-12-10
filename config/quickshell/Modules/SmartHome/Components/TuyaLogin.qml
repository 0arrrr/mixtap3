import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import qs.Core
import qs.Core.Components

// Smart Life QR login. Drives tuya_qr_login.py in --json mode: check which
// interpreter has the SDK, set the SDK up when it is missing, then log in.
// Keys and tokens never reach QML: the helper imports the devices itself.
Item {
    id: root

    // Offer a way back (when the user already has devices).
    property bool canClose: false
    // idle | checking | setup | requesting | qr | importing | error
    property string state: "idle"
    property string userCode: ""
    property string statusText: ""
    property string formError: ""
    property var matrix: []
    property int remaining: 0
    property string _python: ""
    property string _next: ""
    property bool _stopping: false
    readonly property string _script: Quickshell.shellDir + "/Scripts/tuya/tuya_qr_login.py"
    readonly property bool _working: state === "checking" || state === "setup" || state === "requesting" || state === "importing"

    signal finished(int devices)
    signal closed()

    function _validCode(code) {
        return /^[A-Za-z0-9]+$/.test(code);
    }

    function _start(command, env) {
        _next = "";
        proc.environment = env || ({
        });
        proc.command = command;
        proc.running = true;
    }

    function start() {
        // A cancelled process may still be exiting; its exit must not hit the new run.
        if (proc.running)
            return ;

        let code = userCode.trim();
        if (!_validCode(code)) {
            formError = "Enter your User Code (letters and digits only).";
            return ;
        }
        formError = "";
        userCode = code;
        matrix = [];
        statusText = "Checking the Tuya login component...";
        state = "checking";
        _stopping = false;
        _start(["python3", _script, "--json", "--check"]);
    }

    function _runLogin() {
        state = "requesting";
        statusText = "Requesting the QR code...";
        // The User Code goes through the environment, not the command line.
        _start([_python, _script, "--json", "--timeout", "180"], {
            "MIXTAP3_TUYA_USER_CODE": userCode
        });
    }

    function cancel() {
        _stopping = true;
        _next = "";
        countdown.stop();
        if (proc.running)
            proc.running = false;

        matrix = [];
        state = "idle";
        statusText = "";
        formError = "";
    }

    function _event(ev) {
        if (!ev || !ev.event)
            return ;

        if (ev.event === "check") {
            _python = ev.python || "python3";
            _next = ev.ready ? "login" : "setup";
        } else if (ev.event === "setup") {
            state = "setup";
            statusText = "Preparing the Tuya login (first time only)...";
        } else if (ev.event === "setup_done") {
            _python = ev.python || _python;
            _next = "login";
        } else if (ev.event === "qr") {
            matrix = ev.matrix || [];
            state = "qr";
            statusText = "Scan with the Smart Life app (Me, scan icon at the top right) and confirm.";
        } else if (ev.event === "waiting") {
            remaining = Math.round(ev.timeout || 180);
            countdown.restart();
        } else if (ev.event === "done") {
            countdown.stop();
            matrix = [];
            state = "idle";
            statusText = "";
            root.finished(ev.devices || 0);
        } else if (ev.event === "error") {
            countdown.stop();
            matrix = [];
            state = "error";
            statusText = ev.message || "Login failed.";
        }
    }

    Process {
        id: proc

        onExited: {
            if (root._stopping)
                return ;

            if (root.state === "error" || root.state === "idle")
                return ;

            if (root._next === "setup") {
                root._next = "";
                root.state = "setup";
                root.statusText = "Preparing the Tuya login (first time only)...";
                proc.command = ["python3", root._script, "--json", "--setup"];
                proc.running = true;
            } else if (root._next === "login") {
                root._runLogin();
            } else {
                countdown.stop();
                root.matrix = [];
                root.state = "error";
                root.statusText = "The login stopped unexpectedly.";
            }
        }

        stdout: SplitParser {
            onRead: (data) => {
                let line = data.trim();
                if (line === "")
                    return ;

                try {
                    root._event(JSON.parse(line));
                } catch (e) {
                }
            }
        }

    }

    Timer {
        id: countdown

        interval: 1000
        repeat: true
        onTriggered: {
            if (root.remaining > 0)
                root.remaining--;

        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Constants.sizeLg
        spacing: Constants.sizeMd

        // Step 1: explain and ask for the User Code.
        ColumnLayout {
            visible: root.state === "idle"
            Layout.fillWidth: true
            spacing: Constants.sizeMd

            ThemedText {
                text: "Log in to Smart Life"
                font.bold: true
                customSize: Constants.sizeLg
            }

            ThemedText {
                text: "Mixtap3 controls your Tuya lights and vacuums on your local network. To get their keys once, log in with a QR code. In the Smart Life app open Me > Settings > Account and Security > User Code, then type the code below."
                color: Theme.muted
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }

            ThemedTextField {
                id: userField

                label: "User Code"
                placeholderText: "e.g. AB12CD34"
                showSubmitHint: false
                text: root.userCode

                Connections {
                    function onTextChanged() {
                        root.userCode = userField.textField.text;
                    }

                    function onAccepted() {
                        root.start();
                    }

                    target: userField.textField
                }

            }

            ThemedText {
                visible: root.formError !== ""
                text: root.formError
                color: Theme.accentComplementary
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }

            RowLayout {
                spacing: Constants.sizeMd

                ThemedButton {
                    text: "Generate QR"
                    disabled: root.userCode.trim() === "" || proc.running
                    onClicked: root.start()
                }

                ThemedButton {
                    visible: root.canClose
                    text: "Back"
                    textColor: Theme.muted
                    onClicked: root.closed()
                }

            }

        }

        // Step 2: progress, QR, errors.
        ColumnLayout {
            visible: root.state !== "idle"
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignHCenter
            spacing: Constants.sizeMd

            Rectangle {
                id: qrBox

                // Integer module size keeps the edges crisp for the phone camera.
                readonly property int modules: root.matrix.length
                readonly property int quiet: 4
                readonly property int cell: modules > 0 ? Math.max(4, Math.floor(260 / (modules + 2 * quiet))) : 0

                visible: root.state === "qr" && modules > 0
                Layout.alignment: Qt.AlignHCenter
                implicitWidth: (modules + 2 * quiet) * cell
                implicitHeight: implicitWidth
                color: "white"
                radius: Constants.size2Xs

                Canvas {
                    id: qrCanvas

                    anchors.fill: parent
                    onPaint: {
                        let ctx = getContext("2d");
                        ctx.fillStyle = "#ffffff";
                        ctx.fillRect(0, 0, width, height);
                        ctx.fillStyle = "#000000";
                        let rows = root.matrix;
                        for (let y = 0; y < rows.length; y++) {
                            for (let x = 0; x < rows[y].length; x++) {
                                if (rows[y][x] === "1")
                                    ctx.fillRect((x + qrBox.quiet) * qrBox.cell, (y + qrBox.quiet) * qrBox.cell, qrBox.cell, qrBox.cell);

                            }
                        }
                    }

                    Connections {
                        function onMatrixChanged() {
                            qrCanvas.requestPaint();
                        }

                        target: root
                    }

                }

            }

            ThemedText {
                text: root.statusText
                color: root.state === "error" ? Theme.accentComplementary : Theme.fg
                wrapMode: Text.WordWrap
                horizontalAlignment: Text.AlignHCenter
                Layout.fillWidth: true
            }

            ThemedText {
                visible: root.state === "qr" && root.remaining > 0
                text: "Waiting for the scan... " + root.remaining + " s left"
                color: Theme.muted
                Layout.alignment: Qt.AlignHCenter
            }

            RowLayout {
                Layout.alignment: Qt.AlignHCenter
                spacing: Constants.sizeMd

                ThemedButton {
                    visible: root.state === "error"
                    text: "Retry"
                    disabled: proc.running
                    onClicked: root.start()
                }

                ThemedButton {
                    text: root.state === "error" ? "Back" : "Cancel"
                    textColor: Theme.muted
                    onClicked: root.cancel()
                }

            }

        }

        Item {
            Layout.fillHeight: true
        }

    }

}

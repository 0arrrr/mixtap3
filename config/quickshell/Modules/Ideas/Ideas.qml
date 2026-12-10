import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import qs.Core
import qs.Core.Components
import qs.Core.Services
import qs.Core.Windows
import qs.Modules.Ideas.Components

AppWindow {
    id: root

    readonly property var columns: [{
        "status": "todo",
        "label": "Ideas"
    }, {
        "status": "plan",
        "label": "Plan"
    }, {
        "status": "accepted",
        "label": "Accepted"
    }, {
        "status": "rejected",
        "label": "Rejected"
    }, {
        "status": "done",
        "label": "Done"
    }]
    property var cards: []
    property var agents: []
    property bool loaded: false
    property string errorText: ""
    property bool busy: false
    property var _queue: []
    property var _lastArgs: []
    // Detail panel: "" = closed, "new" = creating, otherwise a card id.
    property string selectedId: ""
    property bool confirmDelete: false
    property string logText: ""
    property string errLogText: ""
    property string errorFrom: ""
    property string _cardsJson: ""
    readonly property bool anyRunning: cards.some((c) => !!c.running)
    readonly property var selectedCard: {
        for (let c of cards) {
            if (c.id === selectedId)
                return c;

        }
        return null;
    }
    // Installed agents, plus the open card's agent when it is not installed,
    // so saving never silently switches it.
    readonly property var agentChoices: {
        let list = agents.slice();
        let own = selectedCard ? selectedCard.agent : "";
        if (own && !list.some((a) => a.id === own))
            list.push({
            "id": own,
            "label": own + " (not installed)"
        });

        return list;
    }
    readonly property var agentLabels: agentChoices.map((a) => a.label)

    // One backend call at a time; a poll is dropped while something runs.
    function run(args) {
        if (busy) {
            if (args[0] !== "list" && args[0] !== "log")
                _queue.push(args);

            return ;
        }
        busy = true;
        _lastArgs = args;
        proc.command = ["python3", Quickshell.shellDir + "/Modules/Ideas/scripts/mixtap3_ideas.py"].concat(args);
        proc.running = true;
    }

    // Run a mutation, then reload the board.
    function act(args) {
        run(args);
        _queue.push(["list"]);
    }

    function refresh() {
        run(["list"]);
    }

    function agentLabel(id) {
        for (let a of agentChoices) {
            if (a.id === id)
                return a.label;

        }
        return id || "";
    }

    function agentIndex(id) {
        for (let i = 0; i < agentChoices.length; i++) {
            if (agentChoices[i].id === id)
                return i;

        }
        return 0;
    }

    function cardsFor(status) {
        return cards.filter((c) => c.status === status);
    }

    // Returns false when the call failed. A background poll never clears an
    // error raised by an action.
    function _handle(res) {
        let cmd = _lastArgs[0];
        let poll = cmd === "list" || cmd === "log" || cmd === "agents";
        if (!res || res.ok === false) {
            errorText = res ? (res.error || "Command failed") : "No valid answer from the Ideas helper";
            errorFrom = poll ? "poll" : "action";
            return false;
        }
        if (!poll || errorFrom === "poll") {
            errorText = "";
            errorFrom = "";
        }
        if (cmd === "list") {
            // Only reassign on a change: it rebuilds every card.
            let json = JSON.stringify(res.cards || []);
            if (json !== _cardsJson) {
                _cardsJson = json;
                cards = res.cards || [];
            }
            loaded = true;
        } else if (cmd === "agents") {
            agents = res.agents || [];
        } else if (cmd === "log") {
            logText = res.log || "";
            errLogText = res.err || "";
        } else if (cmd === "add" && res.card) {
            selectedId = "";
        }
        return true;
    }

    function openCard(card) {
        confirmDelete = false;
        logText = "";
        errLogText = "";
        selectedId = card.id;
        titleField.text = card.title || "";
        notesArea.text = card.notes || "";
        workdirField.text = card.workdir || "";
        feedbackField.text = "";
        agentSelect.currentIndex = agentIndex(card.agent);
        run(["log", card.id]);
    }

    function openNew() {
        confirmDelete = false;
        logText = "";
        selectedId = "new";
        titleField.text = "";
        notesArea.text = "";
        workdirField.text = "";
        feedbackField.text = "";
        agentSelect.currentIndex = 0;
    }

    function selectedAgentId() {
        return agentChoices.length > 0 ? agentChoices[Math.max(0, Math.min(agentSelect.currentIndex, agentChoices.length - 1))].id : "";
    }

    // Edit args for the open card, to persist the fields before an action.
    function saveArgs() {
        return ["edit", selectedId, "--title", titleField.text, "--notes", notesArea.text, "--workdir", workdirField.text, "--agent", selectedAgentId()];
    }

    function actionOnSelected(args) {
        run(saveArgs());
        _queue.push(args);
        _queue.push(["list"]);
    }

    widgetId: "ideas"
    windowTitle: "Mixtap3 Ideas"
    contentPadding: 0
    onIsOpenChanged: {
        if (isOpen) {
            loaded = false;
            errorText = "";
            selectedId = "";
            run(["agents"]);
            _queue.push(["list"]);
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
            let ok = root._handle(res);
            root.busy = false;
            // A failed save/action must not run the actions queued behind it.
            if (!ok && root._lastArgs[0] !== "list" && root._lastArgs[0] !== "log" && root._lastArgs[0] !== "agents")
                root._queue = [["list"]];

            if (root._queue.length > 0)
                root.run(root._queue.shift());

        }

        stdout: StdioCollector {
            id: out
        }

    }

    Timer {
        interval: 2000
        repeat: true
        running: root.isOpen && root.anyRunning
        onTriggered: {
            root.refresh();
            // refresh() made busy true, so queue the log fetch behind it.
            if (root.selectedCard && root.selectedCard.running && root._queue.length === 0)
                root._queue.push(["log", root.selectedId]);

        }
    }

    Item {
        Layout.fillWidth: true
        Layout.fillHeight: true

        ColumnLayout {
            anchors.fill: parent
            spacing: 0

            AppHeader {
                title: "Ideas"
                category: "BOARD"
                subtitle: root.loaded ? root.cards.length + (root.cards.length === 1 ? " idea" : " ideas") : "Loading..."

                ThemedButton {
                    text: "New idea"
                    disabled: root.agents.length === 0
                    onClicked: root.openNew()
                }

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
                visible: root.loaded && root.agents.length === 0
                text: "No AI agent found: enable Claude Code or OpenCode (mixtap3 components enable claude-code). You can still view and delete ideas."
                color: Theme.muted
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
                Layout.leftMargin: Constants.sizeLg
                Layout.rightMargin: Constants.sizeLg
                Layout.bottomMargin: Constants.sizeXs
            }

            RowLayout {
                visible: root.loaded
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.leftMargin: Constants.sizeLg
                Layout.rightMargin: Constants.sizeLg
                Layout.bottomMargin: Constants.sizeLg
                spacing: Constants.sizeMd

                Repeater {
                    model: root.columns

                    ColumnLayout {
                        id: column

                        required property var modelData
                        readonly property var items: root.cardsFor(modelData.status)

                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        Layout.preferredWidth: 1
                        spacing: Constants.sizeSm

                        RowLayout {
                            spacing: Constants.sizeXs

                            ThemedText {
                                text: column.modelData.label
                                font.weight: Font.Bold
                                color: Theme.fg
                            }

                            ThemedText {
                                text: column.items.length
                                color: Theme.muted
                            }

                        }

                        ScrollView {
                            id: colScroll

                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            contentWidth: availableWidth
                            clip: true

                            ColumnLayout {
                                width: colScroll.availableWidth
                                spacing: Constants.sizeSm

                                Repeater {
                                    model: column.items

                                    IdeaCard {
                                        required property var modelData

                                        idea: modelData
                                        agentLabel: root.agentLabel(modelData.agent)
                                        onOpened: root.openCard(modelData)
                                    }

                                }

                            }

                        }

                    }

                }

            }

        }

        // Detail panel
        Rectangle {
            anchors.fill: parent
            visible: root.selectedId !== ""
            color: Theme.shadow

            MouseArea {
                anchors.fill: parent
                onClicked: root.selectedId = ""
            }

            Card {
                id: panel

                readonly property var c: root.selectedCard
                readonly property string st: c ? c.status : "new"
                readonly property bool isRunning: c ? !!c.running : false

                anchors.centerIn: parent
                width: Math.min(parent.width - Constants.sizeXl * 2, 760)
                height: Math.min(parent.height - Constants.sizeXl * 2, 640)
                backgroundColor: Theme.opaqueBg
                contentPadding: Constants.sizeLg

                MouseArea {
                    anchors.fill: parent
                }

                ScrollView {
                    id: panelScroll

                    anchors.fill: parent
                    contentWidth: availableWidth
                    clip: true

                    ColumnLayout {
                        width: panelScroll.availableWidth
                        spacing: Constants.sizeMd

                        RowLayout {
                            Layout.fillWidth: true

                            ThemedText {
                                text: panel.c ? "Idea " + panel.c.id + "  -  " + panel.st : "New idea"
                                customSize: Constants.sizeLg
                                font.weight: Font.Bold
                                Layout.fillWidth: true
                            }

                            SvgIconButton {
                                icon: "x"
                                flat: true
                                onClicked: root.selectedId = ""
                            }

                        }

                        ThemedTextField {
                            id: titleField

                            label: "Title"
                            placeholderText: "What is the idea?"
                            showSubmitHint: false
                            enabled: !panel.isRunning
                        }

                        ColumnLayout {
                            spacing: Constants.sizeXs
                            Layout.fillWidth: true

                            ThemedText {
                                text: "Notes"
                                font.bold: true
                            }

                            Rectangle {
                                Layout.fillWidth: true
                                Layout.preferredHeight: 110
                                color: Theme.isDark ? Theme.bgSecondary : Theme.bg
                                radius: Constants.sizeXs
                                border.width: 1
                                border.color: notesArea.activeFocus ? Theme.accent : Theme.border

                                ScrollView {
                                    anchors.fill: parent
                                    anchors.margins: Constants.sizeXs

                                    TextArea {
                                        id: notesArea

                                        wrapMode: TextEdit.Wrap
                                        selectByMouse: true
                                        enabled: !panel.isRunning
                                        color: Theme.fg
                                        placeholderText: "Details, constraints, links..."
                                        placeholderTextColor: Theme.muted
                                        font.family: Constants.fontFamily
                                        font.pixelSize: Math.round(Constants.sizeSm * SettingsService.fontScale)
                                        background: null
                                    }

                                }

                            }

                        }

                        ThemedTextField {
                            id: workdirField

                            label: "Project directory"
                            placeholderText: "Absolute path. Empty = a private scratch folder"
                            showSubmitHint: false
                            enabled: !panel.isRunning
                        }

                        ThemedSelect {
                            id: agentSelect

                            label: "Agent"
                            model: root.agentLabels
                            comboWidth: 220
                            enabled: !panel.isRunning
                        }

                        ColumnLayout {
                            visible: !!panel.c && (panel.c.plan || "") !== ""
                            spacing: Constants.sizeXs
                            Layout.fillWidth: true

                            ThemedText {
                                text: "Plan"
                                font.bold: true
                            }

                            Rectangle {
                                Layout.fillWidth: true
                                Layout.preferredHeight: 200
                                color: Theme.bgSecondary
                                radius: Constants.sizeXs

                                ScrollView {
                                    anchors.fill: parent
                                    anchors.margins: Constants.sizeXs

                                    TextArea {
                                        readOnly: true
                                        selectByMouse: true
                                        wrapMode: TextEdit.Wrap
                                        text: panel.c ? panel.c.plan : ""
                                        color: Theme.fg
                                        font.family: Constants.fontFamily
                                        font.pixelSize: Math.round(Constants.sizeSm * SettingsService.fontScale)
                                        background: null
                                    }

                                }

                            }

                        }

                        ColumnLayout {
                            visible: !!panel.c && (panel.c.result || "") !== ""
                            spacing: Constants.sizeXs
                            Layout.fillWidth: true

                            ThemedText {
                                text: "Result"
                                font.bold: true
                            }

                            TextArea {
                                readOnly: true
                                selectByMouse: true
                                wrapMode: TextEdit.Wrap
                                text: panel.c ? panel.c.result : ""
                                color: Theme.fg
                                font.family: Constants.fontFamily
                                font.pixelSize: Math.round(Constants.sizeSm * SettingsService.fontScale)
                                background: null
                                Layout.fillWidth: true
                            }

                        }

                        ThemedText {
                            visible: !!panel.c && (panel.c.error || "") !== ""
                            text: panel.c ? panel.c.error : ""
                            color: Theme.accentComplementary
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                        }

                        ThemedTextField {
                            id: feedbackField

                            visible: panel.st === "plan" || panel.st === "rejected" || panel.st === "accepted"
                            label: "Feedback for a new plan (optional)"
                            placeholderText: "What should change?"
                            showSubmitHint: false
                            enabled: !panel.isRunning
                        }

                        ColumnLayout {
                            visible: !!panel.c && (root.logText !== "" || root.errLogText !== "")
                            spacing: Constants.sizeXs
                            Layout.fillWidth: true

                            ThemedText {
                                text: "Agent log (tail)"
                                font.bold: true
                            }

                            Rectangle {
                                Layout.fillWidth: true
                                Layout.preferredHeight: 120
                                color: Theme.bgTertiary
                                radius: Constants.sizeXs

                                ScrollView {
                                    anchors.fill: parent
                                    anchors.margins: Constants.sizeXs

                                    TextArea {
                                        readOnly: true
                                        selectByMouse: true
                                        wrapMode: TextEdit.Wrap
                                        text: {
                                            let t = root.logText + (root.errLogText !== "" ? "\n[stderr]\n" + root.errLogText : "");
                                            return t.length > 4000 ? t.slice(-4000) : t;
                                        }
                                        color: Theme.muted
                                        font.family: Constants.fontFamily
                                        font.pixelSize: Math.round(Constants.sizeXs * SettingsService.fontScale) + 2
                                        background: null
                                    }

                                }

                            }

                        }

                        Flow {
                            Layout.fillWidth: true
                            spacing: Constants.sizeSm

                            ThemedButton {
                                visible: !panel.c
                                text: "Create"
                                disabled: titleField.text.trim() === ""
                                onClicked: root.act(["add", titleField.text, "--notes", notesArea.text, "--workdir", workdirField.text, "--agent", root.selectedAgentId()])
                            }

                            ThemedButton {
                                visible: !!panel.c && !panel.isRunning
                                text: "Save"
                                disabled: titleField.text.trim() === ""
                                onClicked: root.act(root.saveArgs())
                            }

                            ThemedButton {
                                visible: panel.st === "todo" && !panel.isRunning
                                text: "Generate plan"
                                disabled: titleField.text.trim() === ""
                                onClicked: root.actionOnSelected(["plan", root.selectedId, "--agent", root.selectedAgentId()])
                            }

                            ThemedButton {
                                visible: panel.st === "plan" && !panel.isRunning
                                text: "Accept"
                                onClicked: root.act(["move", root.selectedId, "accepted"])
                            }

                            ThemedButton {
                                visible: panel.st === "plan" && !panel.isRunning
                                text: "Reject"
                                textColor: Theme.accentComplementary
                                onClicked: root.act(["move", root.selectedId, "rejected"])
                            }

                            ThemedButton {
                                visible: (panel.st === "plan" || panel.st === "accepted") && !panel.isRunning
                                text: "Re-plan"
                                onClicked: root.actionOnSelected(["plan", root.selectedId, "--agent", root.selectedAgentId(), "--feedback", feedbackField.text])
                            }

                            ThemedButton {
                                visible: panel.st === "accepted" && !panel.isRunning
                                text: "Implement"
                                onClicked: root.actionOnSelected(["implement", root.selectedId, "--agent", root.selectedAgentId()])
                            }

                            ThemedButton {
                                visible: panel.st === "rejected" && !panel.isRunning
                                text: "Re-plan with feedback"
                                onClicked: root.actionOnSelected(["plan", root.selectedId, "--agent", root.selectedAgentId(), "--feedback", feedbackField.text])
                            }

                            ThemedButton {
                                visible: (panel.st === "rejected" || panel.st === "done") && !panel.isRunning
                                text: "Back to ideas"
                                onClicked: root.act(["move", root.selectedId, "todo"])
                            }

                            ThemedButton {
                                visible: panel.isRunning
                                text: "Cancel run"
                                textColor: Theme.accentComplementary
                                onClicked: root.act(["cancel", root.selectedId])
                            }

                            ThemedButton {
                                visible: !!panel.c
                                text: root.confirmDelete ? "Confirm delete" : "Delete"
                                textColor: Theme.accentComplementary
                                onClicked: {
                                    if (!root.confirmDelete) {
                                        root.confirmDelete = true;
                                        return ;
                                    }
                                    let id = root.selectedId;
                                    root.selectedId = "";
                                    root.act(["delete", id]);
                                }
                            }

                        }

                    }

                }

            }

        }

    }

}

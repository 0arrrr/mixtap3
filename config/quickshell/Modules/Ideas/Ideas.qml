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
    readonly property var languages: [{
        "id": "es",
        "label": "Español"
    }, {
        "id": "en",
        "label": "English"
    }]
    readonly property var languageLabels: languages.map((l) => l.label)
    // true = render plan/result as Markdown, false = raw text.
    property bool markdownView: true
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
    // Drag state: the card being dragged, where it came from, and the column
    // currently under the pointer.
    property string dragCardId: ""
    property string dragFromStatus: ""
    property string dropStatus: ""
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

    function cardById(id) {
        for (let c of cards) {
            if (c.id === id)
                return c;

        }
        return null;
    }

    // A hue per column: Ideas keeps the theme accent, later columns rotate away
    // from it. Rejected is the complementary colour so it reads as a warning.
    function statusHueOffset(status) {
        if (status === "plan")
            return 0.33;

        if (status === "accepted")
            return 0.66;

        if (status === "done")
            return 0.85;

        return 0;
    }

    function statusStrongColor(status) {
        if (status === "rejected")
            return Theme.accentComplementary;

        return Qt.hsla((Theme.accent.hslHue + statusHueOffset(status)) % 1, Math.max(0.45, Math.min(0.85, Theme.accent.hslSaturation)), Theme.isDark ? 0.62 : 0.45, 1);
    }

    // What the result pill should say for a card: "" (nothing), "ok" or "error".
    function pillOutcome(card) {
        if (!card)
            return "";

        // A present outcome (even "") wins; only legacy cards without the
        // field derive it from the stored error/result, so a failed plan
        // run does not show the implementation pill.
        if (card.outcome !== undefined && card.outcome !== null)
            return card.outcome;

        return card.error ? "error" : (card.result ? "ok" : "");
    }

    function pillAccentColor(ok) {
        if (!ok)
            return Theme.accentComplementary;

        return Qt.hsla((Theme.accent.hslHue + 0.66) % 1, Math.max(0.45, Math.min(0.85, Theme.accent.hslSaturation)), Theme.isDark ? 0.62 : 0.45, 1);
    }

    function isValidDrop(card, target) {
        if (!card || card.running || target === "" || target === card.status)
            return false;

        if (target === "done")
            return card.status === "accepted";

        if (target === "accepted")
            return !!card.plan;

        // todo, plan and rejected accept any card that is not already there.
        return target === "todo" || target === "plan" || target === "rejected";
    }

    // Run the step the user dropped a card on, or put it where they dropped it.
    function dropCard(card, target) {
        if (card && isValidDrop(card, target)) {
            if (target === "todo") {
                act(["move", card.id, "todo"]);
            } else if (target === "plan") {
                if (!card.plan)
                    act(["plan", card.id, "--agent", card.agent || "", "--language", card.language || "es"]);
                else
                    act(["move", card.id, "plan"]);
            } else if (target === "accepted") {
                act(["move", card.id, "accepted"]);
            } else if (target === "rejected") {
                act(["move", card.id, "rejected"]);
            } else if (target === "done") {
                // isValidDrop only lets an Accepted card reach Done.
                act(["implement", card.id, "--agent", card.agent || "", "--language", card.language || "es"]);
            }
        } else if (card && target === "done" && target !== card.status && !card.running) {
            errorText = "Only an Accepted idea can be dropped into Done — that starts implementation.";
            errorFrom = "action";
        }
        dragCardId = "";
        dropStatus = "";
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
        languageSelect.currentIndex = languageIndex(card.language);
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
        languageSelect.currentIndex = 0;
    }

    function languageIndex(id) {
        for (let i = 0; i < languages.length; i++) {
            if (languages[i].id === (id || "es"))
                return i;

        }
        return 0;
    }

    function selectedLanguageId() {
        return languages[Math.max(0, Math.min(languageSelect.currentIndex, languages.length - 1))].id;
    }

    function selectedAgentId() {
        return agentChoices.length > 0 ? agentChoices[Math.max(0, Math.min(agentSelect.currentIndex, agentChoices.length - 1))].id : "";
    }

    // Edit args for the open card, to persist the fields before an action.
    function saveArgs() {
        return ["edit", selectedId, "--title", titleField.text, "--notes", notesArea.text, "--workdir", workdirField.text, "--agent", selectedAgentId(), "--language", selectedLanguageId()];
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

            ThemedText {
                visible: root.loaded
                text: "Drag a card to the next column to run that step — or click it for details."
                color: Theme.muted
                customSize: Constants.sizeXs + 1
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

                    Rectangle {
                        id: columnBox

                        required property var modelData
                        readonly property string columnStatus: modelData.status
                        readonly property var items: root.cardsFor(modelData.status)
                        readonly property var draggedCard: root.cardById(root.dragCardId)
                        readonly property bool dropHover: root.dropStatus === columnStatus && root.dragCardId !== ""
                        readonly property bool dropValid: root.isValidDrop(draggedCard, columnStatus)
                        readonly property color statusColor: root.statusStrongColor(columnStatus)

                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        Layout.preferredWidth: 1
                        radius: Constants.sizeSm
                        color: dropHover ? (dropValid ? Qt.rgba(statusColor.r, statusColor.g, statusColor.b, 0.12) : Qt.rgba(Theme.accentComplementary.r, Theme.accentComplementary.g, Theme.accentComplementary.b, 0.10)) : "transparent"
                        border.width: dropHover ? 2 : 1
                        border.color: dropHover ? (dropValid ? statusColor : Theme.accentComplementary) : Theme.border

                        ColumnLayout {
                            anchors.fill: parent
                            anchors.margins: Constants.sizeSm
                            spacing: Constants.sizeSm

                            RowLayout {
                                spacing: Constants.sizeXs

                                Rectangle {
                                    implicitWidth: Constants.sizeSm + 2
                                    implicitHeight: implicitWidth
                                    radius: implicitWidth / 2
                                    color: columnBox.statusColor
                                }

                                ThemedText {
                                    text: columnBox.modelData.label
                                    font.weight: Font.Bold
                                    color: Theme.fg
                                }

                                ThemedText {
                                    text: columnBox.items.length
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
                                        model: columnBox.items

                                        IdeaCard {
                                            required property var modelData

                                            idea: modelData
                                            baseColor: columnBox.statusColor
                                            dragLayer: boardDragLayer
                                            agentLabel: root.agentLabel(modelData.agent)
                                            onOpened: {
                                                root.dragCardId = "";
                                                root.dropStatus = "";
                                                root.openCard(modelData);
                                            }
                                            onDragBegan: {
                                                root.dragCardId = modelData.id;
                                                root.dragFromStatus = columnBox.columnStatus;
                                                root.dropStatus = "";
                                            }
                                            onDragReleased: root.dropCard(root.cardById(root.dragCardId), root.dropStatus)
                                            onDragCanceled: {
                                                root.dragCardId = "";
                                                root.dropStatus = "";
                                            }
                                        }

                                    }

                                }

                            }

                        }

                        // Declared after the content so it sits on top. It only
                        // reacts to the idea-card drag; clicks and scrolling pass
                        // through, as in the bar layout editor.
                        DropArea {
                            anchors.fill: parent
                            keys: ["mixtap3-idea-card"]
                            onEntered: root.dropStatus = columnBox.columnStatus
                            onPositionChanged: root.dropStatus = columnBox.columnStatus
                            onExited: {
                                if (root.dropStatus === columnBox.columnStatus)
                                    root.dropStatus = "";
                            }
                        }

                        Behavior on color {
                            ColorAnimation {
                                duration: Constants.animFast
                            }
                        }

                        Behavior on border.color {
                            ColorAnimation {
                                duration: Constants.animFast
                            }
                        }

                    }

                }

            }

        }

        // Cards lifted for drag & drop live here, above the columns. The id
        // must not be "dragLayer": inside a delegate, `dragLayer: dragLayer`
        // would resolve to IdeaCard's own property instead of this item.
        Item {
            id: boardDragLayer

            anchors.fill: parent
            z: 50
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
                readonly property string outcome: root.pillOutcome(c)
                readonly property bool pillOk: outcome === "ok" || (st === "done" && !!c && !c.error)
                readonly property bool showPill: (st === "done" && outcome !== "") || outcome === "error"
                readonly property color pillAccent: root.pillAccentColor(pillOk)
                readonly property color installOkAccent: root.pillAccentColor(true)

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

                            Rectangle {
                                id: panelPill

                                visible: panel.showPill
                                implicitWidth: panelPillRow.implicitWidth + Constants.sizeSm * 2
                                implicitHeight: panelPillRow.implicitHeight + Constants.size2Xs
                                radius: height / 2
                                color: panel.pillOk ? Qt.rgba(panel.pillAccent.r, panel.pillAccent.g, panel.pillAccent.b, 0.25) : Qt.rgba(Theme.accentComplementary.r, Theme.accentComplementary.g, Theme.accentComplementary.b, 0.18)
                                border.width: 1
                                border.color: panel.pillAccent

                                RowLayout {
                                    id: panelPillRow

                                    anchors.centerIn: parent
                                    spacing: Constants.sizeXs

                                    SvgIcon {
                                        icon: panel.pillOk ? "check" : "warning"
                                        flat: true
                                        iconSize: Constants.sizeSm
                                        iconColor: panel.pillAccent
                                    }

                                    ThemedText {
                                        text: panel.pillOk ? "Implemented" : "Failed"
                                        customSize: Constants.sizeXs + 1
                                        font.weight: Font.Bold
                                        color: panel.pillAccent
                                    }

                                }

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

                        ThemedSelect {
                            id: languageSelect

                            label: "Idioma / Language"
                            model: root.languageLabels
                            comboWidth: 220
                            enabled: !panel.isRunning
                        }

                        ColumnLayout {
                            visible: !!panel.c && (panel.c.plan || "") !== ""
                            spacing: Constants.sizeXs
                            Layout.fillWidth: true

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Constants.sizeSm

                                ThemedText {
                                    text: "Plan"
                                    font.bold: true
                                    Layout.fillWidth: true
                                }

                                ThemedButton {
                                    text: root.markdownView ? "Vista previa / Texto" : "Texto / Vista previa"
                                    onClicked: root.markdownView = !root.markdownView
                                }

                            }

                            Rectangle {
                                Layout.fillWidth: true
                                Layout.preferredHeight: 320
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
                                        textFormat: root.markdownView ? TextEdit.MarkdownText : TextEdit.PlainText
                                        onLinkActivated: (url) => Qt.openUrlExternally(url)
                                        color: Theme.fg
                                        palette.link: Theme.accent
                                        palette.text: Theme.fg
                                        palette.base: Theme.bgSecondary
                                        font.family: Constants.fontFamily
                                        font.pixelSize: Math.round(Constants.sizeSm * SettingsService.fontScale)
                                        background: null
                                    }

                                }

                            }

                        }

                        ColumnLayout {
                            readonly property string installStatus: panel.c ? (panel.c.install_status || "") : ""
                            readonly property string installEval: panel.c ? (panel.c.install_eval || "") : ""
                            readonly property bool hasInstall: !!panel.c && (installEval !== "" || installStatus === "saved" || installStatus === "error" || installStatus === "pending")
                            visible: hasInstall
                            spacing: Constants.sizeXs
                            Layout.fillWidth: true

                            ThemedText {
                                text: "Instalación desde cero"
                                font.bold: true
                            }

                            ThemedText {
                                visible: !!panel.c && (panel.c.install_reason || "") !== ""
                                text: panel.c ? (panel.c.install_reason || "") : ""
                                color: Theme.muted
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                            }

                            Repeater {
                                model: panel.c ? (panel.c.install_files || []) : []

                                ThemedText {
                                    required property var modelData

                                    text: modelData
                                    customSize: Constants.sizeXs + 1
                                    color: Theme.muted
                                    elide: Text.ElideMiddle
                                    Layout.fillWidth: true
                                }

                            }

                            ThemedText {
                                visible: !!panel.c && panel.c.install_status === "saved"
                                text: "Guardado ✓ commit " + (panel.c ? (panel.c.install_commit || "") : "")
                                color: panel.installOkAccent
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                            }

                            ThemedText {
                                visible: !!panel.c && panel.c.install_status === "error"
                                text: panel.c ? (panel.c.install_error || "") : ""
                                color: Theme.accentComplementary
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                            }

                            ThemedButton {
                                visible: !panel.isRunning && panel.st !== "done" && !!panel.c && (panel.c.install_eval || "") === "installable"
                                text: panel.c && panel.c.save_for_install ? "No guardar en instalación" : "Guardar en instalación"
                                onClicked: root.act(["save-install", panel.c.id, (panel.c && panel.c.save_for_install) ? "off" : "on"])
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
                                textFormat: root.markdownView ? TextEdit.MarkdownText : TextEdit.PlainText
                                onLinkActivated: (url) => Qt.openUrlExternally(url)
                                color: Theme.fg
                                palette.link: Theme.accent
                                palette.text: Theme.fg
                                palette.base: Theme.bgSecondary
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
                                onClicked: root.act(["add", titleField.text, "--notes", notesArea.text, "--workdir", workdirField.text, "--agent", root.selectedAgentId(), "--language", root.selectedLanguageId()])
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
                                onClicked: root.actionOnSelected(["plan", root.selectedId, "--agent", root.selectedAgentId(), "--language", root.selectedLanguageId()])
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
                                onClicked: root.actionOnSelected(["plan", root.selectedId, "--agent", root.selectedAgentId(), "--language", root.selectedLanguageId(), "--feedback", feedbackField.text])
                            }

                            ThemedButton {
                                visible: panel.st === "accepted" && !panel.isRunning
                                text: "Implement"
                                onClicked: root.actionOnSelected(["implement", root.selectedId, "--agent", root.selectedAgentId(), "--language", root.selectedLanguageId()])
                            }

                            ThemedButton {
                                visible: panel.st === "rejected" && !panel.isRunning
                                text: "Re-plan with feedback"
                                onClicked: root.actionOnSelected(["plan", root.selectedId, "--agent", root.selectedAgentId(), "--language", root.selectedLanguageId(), "--feedback", feedbackField.text])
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

import QtQuick
import Quickshell
import Quickshell.Hyprland
import Quickshell.Services.Notifications
import qs.Core
import qs.Core.Services

QtObject {
    id: root

    property Notification notification
    property var openAction: null
    property string notificationId
    property string summary: ""
    property string body: ""
    property string appName: "System"
    property string appIcon: ""
    property string desktopEntry: ""
    property int senderPid: 0
    property string image: ""
    property int urgency: NotificationUrgency.Normal
    property double timestamp: new Date().getTime()
    property bool popup: true
    property bool isDnd: false
    property bool closed: false
    property bool isTransient: summary === "Volume" || summary === "Brightness" || summary === "Microphone" || summary === "Power Menu" || body.includes("Taking shot in")
    property real progress: 1
    property var locks: ({
    })
    readonly property bool isLocked: Object.keys(locks).length > 0
    readonly property bool isObscured: {
        let isIslandHostPopup = AppState.isWidgetOpen("dashboard") || AppState.isWidgetOpen("controlCenter") || AppState.isWidgetOpen("music") || AppState.isWidgetOpen("launcher") || AppState.isWidgetOpen("clipboard") || AppState.isWidgetOpen("wallpaper");
        if (SettingsService.barIslandMode)
            return isIslandHostPopup || AppState.isIslandOpen;

        if (SettingsService.barConvexMode)
            return AppState.isWidgetOpen("music") || AppState.isConvexOpen;

        return false;
    }
    property NumberAnimation progressAnim
    readonly property Connections
    conn: Connections {
        function onClosed() {
            root.close();
        }

        function onSummaryChanged() {
            root.summary = root.notification.summary;
            root.startProgress();
        }

        function onBodyChanged() {
            root.body = root.notification.body;
            root.startProgress();
        }

        function onAppIconChanged() {
            root.appIcon = root.notification.appIcon;
        }

        function onAppNameChanged() {
            root.appName = root.notification.appName;
        }

        function onImageChanged() {
            root.image = root.notification.image;
        }

        function onUrgencyChanged() {
            root.urgency = root.notification.urgency;
            root.startProgress();
        }

        target: root.notification
    }

    function startProgress() {
        if (popup && (!isDnd || urgency === 2) && !closed && urgency !== 2 && !isObscured && !isLocked) {
            progress = 1;
            progressAnim.restart();
        }
    }

    function lock(item) {
        let key = typeof item === "string" ? item : "default";
        let newLocks = Object.assign({
        }, locks);
        newLocks[key] = true;
        locks = newLocks;
        if (progressAnim.running)
            progressAnim.pause();

    }

    function unlock(item) {
        let key = typeof item === "string" ? item : "default";
        let newLocks = Object.assign({
        }, locks);
        delete newLocks[key];
        locks = newLocks;
        if (Object.keys(newLocks).length === 0 && popup && !root.closed && urgency !== 2 && !isObscured) {
            if (progressAnim.paused)
                progressAnim.resume();
            else if (!progressAnim.running && progress > 0)
                progressAnim.restart();
        }
    }

    function refreshSender() {
        if (!notification)
            return ;

        desktopEntry = notification.desktopEntry ? String(notification.desktopEntry) : "";
        let pid = 0;
        try {
            const hints = notification.hints;
            if (hints && hints["sender-pid"] !== undefined)
                pid = parseInt(hints["sender-pid"]);

        } catch (e) {
            pid = 0;
        }
        senderPid = isNaN(pid) || pid < 0 ? 0 : pid;
    }

    function normalizeName(value) {
        return String(value || "").toLowerCase().replace(/[.\-_\s]/g, "");
    }

    function lastSegment(value) {
        const parts = String(value || "").toLowerCase().split(".");
        return parts[parts.length - 1];
    }

    // Does `name` (desktop entry or app name) designate the window class `cls`?
    function nameMatches(name, cls, allowIncludes) {
        if (!name || !cls)
            return false;

        const a = String(name).toLowerCase();
        const b = String(cls).toLowerCase();
        if (a === b)
            return true;

        const la = lastSegment(a);
        const lb = lastSegment(b);
        if (la === b || a === lb || la === lb)
            return true;

        const na = normalizeName(a);
        const nb = normalizeName(b);
        if (na.length > 0 && (na === nb || normalizeName(la) === nb || na === normalizeName(lb)))
            return true;

        if (allowIncludes && na.length >= 4 && nb.length > 0 && nb.includes(na))
            return true;

        return false;
    }

    function focusAppWindow() {
        if (!desktopEntry && senderPid <= 0 && (appName === "System" || appName === ""))
            return false;

        if (typeof Hyprland.refreshToplevels === "function")
            Hyprland.refreshToplevels();

        const tops = Hyprland.toplevels ? Hyprland.toplevels.values : [];
        const summaryLower = String(summary || "").toLowerCase();
        let bestScore = 0;
        let bestAddr = "";
        for (let i = 0; i < tops.length; i++) {
            const top = tops[i];
            if (!top)
                continue;

            const ipc = top.lastIpcObject || {
            };
            const appId = top.wayland && top.wayland.appId ? String(top.wayland.appId) : "";
            const cls = ipc.class ? String(ipc.class) : "";
            const title = String(top.title || ipc.title || "");
            let score = 0;
            if (senderPid > 0 && parseInt(ipc.pid) === senderPid)
                score = 100;
            else if (desktopEntry && (nameMatches(desktopEntry, cls, false) || nameMatches(desktopEntry, appId, false)))
                score = 50;
            else if (appName && (nameMatches(appName, cls, true) || nameMatches(appName, appId, true)))
                score = 20;
            if (score === 0)
                continue;

            if (summaryLower.length > 0 && title.toLowerCase().includes(summaryLower))
                score += 1;

            if (score > bestScore) {
                let addr = String(top.address || ipc.address || "");
                if (addr.length > 0 && !addr.startsWith("0x"))
                    addr = "0x" + addr;

                if (!/^0x[0-9a-fA-F]+$/.test(addr))
                    continue;

                bestScore = score;
                bestAddr = addr;
            }
        }
        if (!bestAddr)
            return false;

        Hyprland.dispatch(Hyprland.usingLua ? 'hl.dsp.focus({window="address:' + bestAddr + '"})' : 'focuswindow address:' + bestAddr);
        return true;
    }

    // Click handler: run the internal action, or the app's default action
    // and bring its window to the front. Returns true if anything happened.
    function activate() {
        if (openAction) {
            openAction();
            return true;
        }
        let acted = false;
        if (notification) {
            try {
                const actions = notification.actions || [];
                for (let i = 0; i < actions.length; i++) {
                    if (actions[i] && actions[i].identifier === "default") {
                        actions[i].invoke();
                        acted = true;
                        break;
                    }
                }
            } catch (e) {
            }
        }
        const focused = focusAppWindow();
        return acted || focused;
    }

    function close() {
        if (closed)
            return ;

        closed = true;
        popup = false;
        locks = ({
        });
        progressAnim.stop();
        if (notification)
            notification.dismiss();

    }

    onIsObscuredChanged: {
        if (!isObscured) {
            startProgress();
        } else {
            if (progressAnim.running) {
                progressAnim.stop();
                progress = 1;
            }
        }
    }
    Component.onCompleted: {
        if (notification) {
            notificationId = notification.id;
            summary = notification.summary;
            body = notification.body;
            appIcon = notification.appIcon;
            appName = notification.appName;
            image = notification.image;
            urgency = notification.urgency;
            refreshSender();
        }
        startProgress();
    }

    progressAnim: NumberAnimation {
        target: root
        property: "progress"
        from: 1
        to: 0
        duration: {
            if (root.summary === "Power Menu")
                return 10000;

            if (root.summary === "Volume" || root.summary === "Brightness" || root.summary === "Microphone")
                return 1500;

            return 5000;
        }
        onFinished: {
            if (!root.isLocked)
                root.popup = false;

        }
    }

}

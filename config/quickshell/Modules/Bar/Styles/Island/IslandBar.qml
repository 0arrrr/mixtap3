import QtQuick
import Quickshell
import qs.Core
import qs.Core.Services
import qs.Modules.Bar

Item {
    id: islandBar

    required property var notificationService
    property var mainPanelWidget: null
    readonly property string currentPanel: AppState.activeWidget
    readonly property bool isHostPanel: SettingsService.barIslandMode && (currentPanel === "dashboard" || currentPanel === "controlCenter" || currentPanel === "notificationsCenter" || currentPanel === "music" || currentPanel === "calendar" || currentPanel === "systemUsage" || currentPanel === "launcher" || currentPanel === "clipboard" || currentPanel === "wallpaper" || currentPanel === "screenshot" || currentPanel === "powerMenu" || currentPanel.startsWith("systemTray_"))
    property string activePanelName: ""
    readonly property string effectivePanel: (AppState.activeWidget !== "" && islandBar.isHostPanel) ? AppState.activeWidget : activePanelName
    property bool isOpen: false
    property bool isRemoving: false
    readonly property bool hasPlayingMedia: MprisService.activePlayer !== null && (((MprisService.activePlayer.trackTitle || "").trim() !== "") || ((MprisService.activePlayer.trackArtist || "").trim() !== ""))
    readonly property bool hasTray: leftPill.ids.indexOf("tray") !== -1 || centerPill.ids.indexOf("tray") !== -1 || rightPill.ids.indexOf("tray") !== -1
    property string currentIslandTarget: ""
    readonly property string activeIslandTarget: (isOpen || isRemoving) && currentIslandTarget !== "" ? currentIslandTarget : getTargetPill(effectivePanel)
    readonly property bool isOverlayActive: isOpen || (leftPill.openProgress > 0.001) || (centerPill.openProgress > 0.001) || (rightPill.openProgress > 0.001) || isRemoving
    readonly property bool needsFocus: (effectivePanel === "launcher" || effectivePanel === "clipboard" || effectivePanel === "wallpaper" || effectivePanel === "powerMenu" || effectivePanel === "screenshot")
    readonly property bool hasActiveNotifications: centerPill.hasActiveNotifications
    readonly property real notifProgress: centerPill.notifProgress
    readonly property bool isOccupied: isOverlayActive || hasActiveNotifications
    readonly property var activeItem: {
        if (activeIslandTarget === "left")
            return leftPill.activeItem;

        if (activeIslandTarget === "right")
            return rightPill.activeItem;

        return centerPill.activeItem;
    }
    // Bar Style Interface
    readonly property real leftWidth: 0
    readonly property real rightWidth: 0
    property string lastIslandLayout: JSON.stringify(SettingsService.barLayouts ? SettingsService.barLayouts.island : null)
    readonly property bool singlePill: SettingsService.islandSinglePill
    // Span of the visible pills: from the first (left or center) to the last (right or center).
    readonly property real spanX: singlePill ? centerPill.x : ((leftPill && leftPill.hasContent) ? leftPill.x : centerPill.x)
    readonly property real spanEnd: singlePill ? (centerPill.x + centerPill.width) : ((rightPill && rightPill.hasContent) ? (rightPill.x + rightPill.width) : (centerPill.x + centerPill.width))
    readonly property real centerX: spanX
    readonly property real centerWidth: singlePill ? centerPill.width : Math.max(0, spanEnd - spanX)
    readonly property bool isExpanded: false
    readonly property string activeBarStyle: "island"
    // Geometry exposed for popupSurface mask
    readonly property real blockX: {
        if (activeIslandTarget === "left")
            return islandBar.x + leftPill.x + (leftPill.isTranslated ? -4 : 0);

        if (activeIslandTarget === "right")
            return islandBar.x + rightPill.x + (rightPill.isTranslated ? 4 : 0);

        return islandBar.x + centerPill.x;
    }
    readonly property real blockY: {
        if (activeIslandTarget === "left")
            return leftPill.y + (leftPill.isTranslated ? (SettingsService.barAtBottom ? -4 : 4) : 0);

        if (activeIslandTarget === "right")
            return rightPill.y + (rightPill.isTranslated ? (SettingsService.barAtBottom ? -4 : 4) : 0);

        return centerPill.y + (centerPill.isTranslated ? (SettingsService.barAtBottom ? -4 : 4) : 0);
    }
    readonly property real blockWidth: {
        if (activeIslandTarget === "left")
            return leftPill.width;

        if (activeIslandTarget === "right")
            return rightPill.width;

        return centerPill.width;
    }
    readonly property real blockHeight: {
        if (activeIslandTarget === "left")
            return leftPill.height;

        if (activeIslandTarget === "right")
            return rightPill.height;

        return centerPill.height;
    }
    readonly property real currentHeight: Math.max(leftPill.height + (leftPill.isTranslated ? 4 : 0), Math.max(centerPill.height + (centerPill.isTranslated ? 4 : 0), rightPill.height + (rightPill.isTranslated ? 4 : 0)))
    readonly property real totalIdleWidth: singlePill ? centerPill.width : Math.max(0, spanEnd - spanX)
    readonly property int idleSpacing: 5
    readonly property int pillGap: 10
    readonly property int edgeMargin: 16
    // Shared idle geometry so every pill keeps the same height, radius and glyph scale.
    // 36px keeps the pills compact without shrinking the artwork.
    readonly property real idleHeight: Constants.islandBarHeight
    readonly property real idleRadius: idleHeight / 2
    readonly property real idleGlyph: Constants.sizeXl

    function getTargetPill(panel) {
        if (singlePill)
            return panel === "" ? "" : "center";

        if (panel.startsWith("systemTray_"))
            return "center";

        // A panel expands from the first left/right pill whose widgets open it.
        let zones = ["left", "right"];
        for (let z = 0; z < zones.length; z++) {
            let pill = zones[z] === "left" ? leftPill : rightPill;
            if (!pill.hasContent)
                continue;

            let ids = pill.ids;
            for (let i = 0; i < ids.length; i++) {
                let info = BarWidgetCatalog.info(ids[i]);
                // The automatic item only claims the panel it shows right now.
                let opens = ids[i] === "mediaOrControl" ? [islandBar.hasPlayingMedia ? "music" : "controlCenter"] : (info && info.opens ? info.opens : []);
                if (opens.indexOf(panel) !== -1)
                    return zones[z];

            }
        }
        if (panel === "music" || panel === "controlCenter")
            return "center";

        if (panel === "dashboard" || panel === "calendar" || panel === "systemUsage" || panel === "launcher" || panel === "clipboard" || panel === "wallpaper" || panel === "notificationsCenter" || panel === "screenshot" || panel === "powerMenu")
            return "center";

        return "";
    }

    function syncDimensions() {
        if (!isOccupied && totalIdleWidth > 0) {
            AppState.barIslandWidth = totalIdleWidth;
            AppState.islandWidth = totalIdleWidth;
            AppState.barIslandHeight = idleHeight;
            AppState.islandHeight = idleHeight;
        }
    }

    function requestFocus() {
        if (!needsFocus)
            return ;

        let it = activeItem;
        if (it) {
            if (it.resetLauncher)
                it.resetLauncher();
            else if (it.resetClipboard)
                it.resetClipboard();
            else if (it.resetWallpaperSelector)
                it.resetWallpaperSelector();
            else if (it.resetPowerMenu)
                it.resetPowerMenu();
            else if (it.resetScreenCapture)
                it.resetScreenCapture();
            if (it.initialFocusItem) {
                if (it.initialFocusItem.textField)
                    it.initialFocusItem.textField.forceActiveFocus();
                else
                    it.initialFocusItem.forceActiveFocus();
            } else {
                it.forceActiveFocus();
            }
        }
    }

    function triggerFocus() {
        focusTimer.restart();
    }

    function updateContent(newPanel) {
        if (!SettingsService.barIslandMode) {
            closeImmediately();
            return ;
        }
        let target = getTargetPill(newPanel);
        if (target === "") {
            if (isOpen || isRemoving)
                close();

            return ;
        }
        let comp = islandComponents.getComponent(newPanel);
        if (!comp)
            return ;

        currentIslandTarget = target;
        activePanelName = newPanel;
        isRemoving = false;
        AppState.islandClosing = false;
        isOpen = true;
        AppState.isIslandOpen = true;
        leftPill.openProgress = (target === "left") ? 1 : 0;
        centerPill.openProgress = (target === "center") ? 1 : 0;
        rightPill.openProgress = (target === "right") ? 1 : 0;
    }

    function close() {
        if (!isOpen && !isRemoving)
            return ;

        isRemoving = true;
        AppState.islandClosing = true;
        isOpen = false;
        leftPill.openProgress = 0;
        centerPill.openProgress = 0;
        rightPill.openProgress = 0;
        if (!HyprlandService.enableAnimations)
            finishClosing();

    }

    function checkFinishClosing() {
        if (isRemoving && leftPill.openProgress === 0 && centerPill.openProgress === 0 && rightPill.openProgress === 0)
            finishClosing();

    }

    function finishClosing() {
        if (isRemoving) {
            isRemoving = false;
            AppState.islandClosing = false;
            currentIslandTarget = "";
            activePanelName = "";
            AppState.isIslandOpen = false;
            if (AppState.activeWidget === effectivePanel || isHostPanel)
                AppState.activeWidget = "";

            if (hasActiveNotifications && !centerPill.isRemovingNotif)
                centerPill.restartDisplayTimer();

        }
    }

    function closeImmediately() {
        isRemoving = false;
        AppState.islandClosing = false;
        isOpen = false;
        currentIslandTarget = "";
        leftPill.openProgress = 0;
        centerPill.openProgress = 0;
        rightPill.openProgress = 0;
        activePanelName = "";
        AppState.isIslandOpen = false;
        if (SettingsService.barIslandMode && isHostPanel)
            AppState.activeWidget = "";

    }

    Keys.forwardTo: {
        if (!needsFocus || !activeItem || !activeItem.initialFocusItem)
            return [];

        let it = activeItem.initialFocusItem;
        return it.textField ? [it.textField, it] : [it];
    }
    Keys.enabled: isOpen && needsFocus
    Keys.onEscapePressed: close()
    anchors.left: parent ? parent.left : undefined
    anchors.right: parent ? parent.right : undefined
    anchors.top: parent ? parent.top : undefined
    implicitHeight: currentHeight
    height: currentHeight
    onTotalIdleWidthChanged: syncDimensions()
    onCurrentHeightChanged: syncDimensions()
    Component.onCompleted: syncDimensions()
    onHasActiveNotificationsChanged: {
        if (SettingsService.barIslandMode) {
            let active = hasActiveNotifications && !centerPill.isRemovingNotif;
            AppState.hasActiveNotification = active;
            AppState.activeNotificationWidth = active ? centerPill.notifW : 0;
            AppState.activeNotificationHeight = active ? centerPill.notifH : 0;
        }
    }

    Timer {
        id: focusTimer

        interval: 30
        repeat: false
        onTriggered: {
            islandBar.requestFocus();
            focusRetryTimer.restart();
        }
    }

    Timer {
        id: focusRetryTimer

        interval: 90
        repeat: false
        onTriggered: islandBar.requestFocus()
    }

    IslandComponents {
        id: islandComponents

        islandBar: islandBar
        notificationService: islandBar.notificationService
    }

    Connections {
        function onActiveWidgetChanged() {
            if (SettingsService.barIslandMode)
                updateContent(AppState.activeWidget);

        }

        target: AppState
    }

    Connections {
        function onBarIslandModeChanged() {
            if (!SettingsService.barIslandMode)
                closeImmediately();
            else
                updateContent(AppState.activeWidget);
        }

        function onBarLayoutsChanged() {
            let seen = JSON.stringify(SettingsService.barLayouts ? SettingsService.barLayouts.island : null);
            if (seen === islandBar.lastIslandLayout)
                return ;

            islandBar.lastIslandLayout = seen;
            if (islandBar.isOpen || islandBar.isRemoving)
                islandBar.closeImmediately();

            if (AppState.activeWidget.startsWith("systemTray_") && !islandBar.hasTray)
                AppState.closeWidget(AppState.activeWidget);

            islandBar.syncDimensions();
        }

        function onBarPositionChanged() {
            if (islandBar.isOpen || islandBar.isRemoving)
                islandBar.closeImmediately();
        }

        function onIslandSinglePillChanged() {
            if (islandBar.isOpen || islandBar.isRemoving)
                islandBar.closeImmediately();

            islandBar.syncDimensions();
        }

        target: SettingsService
    }

    // MAIN THREE-ISLAND CONTAINER
    Item {
        id: islandContainer

        anchors.left: parent ? parent.left : undefined
        anchors.right: parent ? parent.right : undefined
        anchors.top: parent ? parent.top : undefined
        height: islandBar.currentHeight

        IslandLeftPill {
            id: leftPill

            islandBar: islandBar
            islandComponents: islandComponents
            centerPill: centerPill
            visible: !islandBar.singlePill && leftPill.hasContent
        }

        IslandCenterPill {
            id: centerPill

            islandBar: islandBar
            islandComponents: islandComponents
            islandContainer: islandContainer
            notificationService: islandBar.notificationService
        }

        IslandRightPill {
            id: rightPill

            islandBar: islandBar
            islandComponents: islandComponents
            islandContainer: islandContainer
            centerPill: centerPill
            visible: !islandBar.singlePill && rightPill.hasContent
        }

    }

}

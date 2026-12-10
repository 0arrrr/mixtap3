import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import Quickshell.Widgets
import qs.Core
import qs.Core.Components
import qs.Core.Services
import qs.Modules.WallpaperSelector.Components

Item {
    id: root

    property var widget: null
    property var pendingEntry: null
    // Request intent snapshots. A request captures source/query/colour at
    // the moment it is made; results are only applied while that context
    // is still the model's context, so switching source mid-load can
    // never apply stale items or execute with the wrong source.
    property var desiredRequest: null
    property var inFlightReq: null
    property var modelContext: null
    property alias initialFocusItem: searchField
    property int visibleCards: 4
    property int nextPageValue: 0
    property bool appendMode: false
    property bool resetting: false
    property string selectedColor: ""
    // Active source: "wallcrad", "wallspic" or "wallhalla". All three
    // filter by the selected colour (Wallcrad server-side, the others
    // in their scripts by dominant/palette colour distance).
    property string source: "wallcrad"
    readonly property int sourceBarHeight: 30
    readonly property int cardItemWidth: 240
    readonly property int cardItemHeight: 162
    readonly property int searchBarHeight: 38
    readonly property int cardSpacing: Constants.sizeLg
    readonly property int layoutSpacing: Constants.sizeLg
    // Closed enum of Wallcrad's colour search (hex without #). These are
    // API values, not theme colours.
    readonly property var colorChoices: [
        "333399", "336600", "424153", "660000", "663300", "663399", "666600",
        "669900", "990000", "993399", "996633", "999900", "999999", "cc0000",
        "cc3333", "ea4c88", "0066cc", "0099cc", "66cccc", "77cc33", "cccc33",
        "ffff00", "ffcc33", "ff9900", "ff6600", "cc6633", "000000", "cccccc",
        "ffffff"
    ]

    function ensureVisible(index) {
        if (index < 0 || index >= filteredModel.count)
            return ;

        let spacing = root.cardSpacing;
        let step = root.cardItemWidth + spacing;
        let cardsPerView = root.visibleCards;
        let maxScroll = Math.max(0, (filteredModel.count - cardsPerView) * step);
        let currentX = wallView.contentX;
        let firstVisibleIndex = Math.floor((currentX + 5) / step);
        let lastVisibleIndex = firstVisibleIndex + cardsPerView - 1;
        let targetX = currentX;
        if (index < firstVisibleIndex)
            targetX = index * step;
        else if (index > lastVisibleIndex)
            targetX = (index - cardsPerView + 1) * step;
        targetX = Math.max(0, Math.min(targetX, maxScroll));
        if (Math.abs(targetX - currentX) > 1) {
            scrollAnim.stop();
            scrollAnim.from = currentX;
            scrollAnim.to = targetX;
            scrollAnim.start();
        }

        // Near the end, request the next Wallcrad page (covers arrow keys and
        // clicking a card close to the edge). A running search debounce wins:
        // it will reset to page 1 with the new query, and appends resume after.
        if (!searchDebounce.running && root.nextPageValue > 0 && index >= filteredModel.count - 4)
            root.requestPage(root.nextPageValue, true);
    }

    function selectIndex(idx) {
        if (filteredModel.count === 0)
            return ;

        let newIdx = Math.max(0, Math.min(idx, filteredModel.count - 1));
        wallView.currentIndex = newIdx;
        root.ensureVisible(newIdx);
    }

    function handleKey(event) {
        if (event.key === Qt.Key_Right) {
            root.selectIndex(wallView.currentIndex + 1);
            event.accepted = true;
        } else if (event.key === Qt.Key_Left) {
            root.selectIndex(wallView.currentIndex - 1);
            event.accepted = true;
        } else if (event.key === Qt.Key_Down || event.key === Qt.Key_PageDown) {
            root.selectIndex(wallView.currentIndex + 4);
            event.accepted = true;
        } else if (event.key === Qt.Key_Up || event.key === Qt.Key_PageUp) {
            root.selectIndex(wallView.currentIndex - 4);
            event.accepted = true;
        } else if (event.key === Qt.Key_Home) {
            root.selectIndex(0);
            event.accepted = true;
        } else if (event.key === Qt.Key_End) {
            root.selectIndex(filteredModel.count - 1);
            event.accepted = true;
        } else if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter) {
            let idx = wallView.currentIndex >= 0 ? wallView.currentIndex : 0;
            if (filteredModel.count > idx) {
                let wall = filteredModel.get(idx);
                setWallpaper(wall);
                event.accepted = true;
            }
        } else if (event.key === Qt.Key_Escape) {
            if (root.widget && root.widget.close !== undefined)
                root.widget.close();
            else if (root.widget && root.widget.isOpen !== undefined)
                root.widget.isOpen = false;
            else
                AppState.activeWidget = "";
            event.accepted = true;
        }
    }

    function scriptForSource(src) {
        return src === "wallspic" ? "wallspic.py" : src === "wallhalla" ? "wallhalla.py" : "wallcrad.py";
    }

    function sourceScript() {
        return root.scriptForSource(root.source);
    }

    function makeRequest(page, append) {
        return {
            "page": page,
            "append": append,
            "source": root.source,
            "query": searchField.text.trim(),
            "color": root.selectedColor
        };
    }

    function sameRequest(a, b) {
        return a && b && a.page === b.page && a.append === b.append && a.source === b.source && a.query === b.query && a.color === b.color;
    }

    function sameContext(a, b) {
        return a && b && a.source === b.source && a.query === b.query && a.color === b.color;
    }

    function startRequest(req) {
        root.inFlightReq = req;
        root.appendMode = req.append;
        loadWallpapersProc.lines = [];
        loadWallpapersProc.nextPageValue = 0;
        let command = ["python3", Quickshell.shellDir + "/Modules/WallpaperSelector/scripts/" + root.scriptForSource(req.source), "list", "--page", String(req.page)];
        if (req.query !== "")
            command.push("--query", req.query);

        if (req.color !== "")
            command.push("--color", req.color);

        loadWallpapersProc.command = command;
        loadWallpapersProc.running = true;
    }

    function requestPage(page, append) {
        let req = root.makeRequest(page, append);
        // An append only makes sense against the model it was taken from;
        // if the context moved on (source switch, new query/colour), it
        // becomes a page-1 replace of the new context instead.
        if (req.append && root.modelContext && !root.sameContext(req, root.modelContext)) {
            req.page = 1;
            req.append = false;
        }
        if (loadWallpapersProc.running) {
            // Never kill an in-flight request: keep the latest intent and
            // run it when the current load finishes. Identical duplicates
            // are dropped (some hosts call resetWallpaperSelector() twice
            // on open; re-running the same page-1 replace used to reset
            // scroll/selection to the start when it finally ran).
            if (root.sameRequest(req, root.inFlightReq) || root.sameRequest(req, root.desiredRequest))
                return ;

            root.desiredRequest = req;
            return ;
        }
        root.startRequest(req);
    }

    // Replace path only (page 1 / new query / new colour): rebuild the
    // filtered model from scratch and position on the current wallpaper.
    // Appends must NOT go through here: clearing filteredModel resets the
    // ListView's currentIndex/contentX, which is what made reaching the
    // end of a page visibly restart from the first photo. Infinite scroll
    // appends to both models in place instead (see loadWallpapersProc).
    function syncFilteredModel() {
        scrollAnim.stop();
        wallView.contentX = 0;
        filteredModel.clear();
        for (let i = 0; i < wallModel.count; i++) {
            filteredModel.append(wallModel.get(i));
        }
        if (WallpaperManager.currentWallpaper) {
            for (let j = 0; j < filteredModel.count; j++) {
                if (filteredModel.get(j).name === WallpaperManager.currentWallpaper) {
                    wallView.currentIndex = j;
                    let spacing = Constants.sizeLg;
                    let step = root.cardItemWidth + spacing;
                    let cardsPerView = 4;
                    let maxScroll = Math.max(0, (filteredModel.count - cardsPerView) * step);
                    let initialX = (j >= cardsPerView) ? ((j - cardsPerView + 1) * step) : 0;
                    wallView.contentX = Math.max(0, Math.min(initialX, maxScroll));
                    return ;
                }
            }
        }
        if (filteredModel.count > 0)
            wallView.currentIndex = 0;
        else
            wallView.currentIndex = -1;
    }

    function closeSelector() {
        if (root.widget && root.widget.close !== undefined)
            root.widget.close();
        else if (root.widget && root.widget.isOpen !== undefined)
            root.widget.isOpen = false;
        else
            AppState.activeWidget = "";
    }

    function applyEntry(entry, finalPath) {
        let path = (finalPath && finalPath !== "") ? finalPath : entry.rawPath;
        let parts = path.split('/');
        let wallName = parts[parts.length - 1];
        WallpaperManager.applyWallpaperWithSync(wallName, path);
        closeSelector();
    }

    // Entries come from Wallcrad: rawPath is the destination under
    // ~/Pictures/Wallpapers (where WallpaperManager expects it after a
    // restart) and downloadUrl the original download. The script fixes the
    // real extension, transcodes AVIF to JPEG and, if the original returns
    // 403 (Turnstile), falls back to the CDN preview, printing the final path
    // on stdout. Offline entries carry a plain path as downloadUrl and are
    // applied directly.
    function setWallpaper(entry) {
        if (!entry || !entry.rawPath || downloadProc.running)
            return ;

        if (entry.downloadUrl && entry.downloadUrl.charAt(0) === "/") {
            applyEntry(entry);
            return ;
        }
        pendingEntry = entry;
        downloadProc.command = ["python3", Quickshell.shellDir + "/Modules/WallpaperSelector/scripts/" + root.sourceScript(), "download", entry.downloadUrl, entry.rawPath, entry.fallbackUrl || ""];
        downloadProc.running = true;
    }

    function sourceLabel(id) {
        return id === "wallspic" ? "Wallspic" : id === "wallhalla" ? "Wallhalla" : "Wallcrad";
    }

    function setSource(newSource) {
        if (root.source === newSource)
            return ;

        root.source = newSource;
        // Keep the selected colour: every source filters by it now
        // (Wallcrad on the server, Wallspic/Wallhalla in their scripts).
        searchDebounce.stop();
        root.modelContext = null;
        root.nextPageValue = 0;
        wallModel.clear();
        filteredModel.clear();
        wallView.currentIndex = -1;
        root.requestPage(1, false);
        searchField.forceActiveFocus();
    }

    function resetWallpaperSelector() {
        scrollAnim.stop();
        searchDebounce.stop();
        wallView.contentX = 0;
        root.resetting = true;
        searchField.text = "";
        root.resetting = false;
        root.selectedColor = "";
        root.modelContext = null;
        root.nextPageValue = 0;
        wallModel.clear();
        filteredModel.clear();
        root.requestPage(1, false);
        searchField.forceActiveFocus();
    }

    implicitWidth: (visibleCards * cardItemWidth) + Math.max(0, (visibleCards - 1) * cardSpacing)
    implicitHeight: searchBarHeight + layoutSpacing + sourceBarHeight + layoutSpacing + colorFlow.implicitHeight + layoutSpacing + cardItemHeight
    width: implicitWidth
    height: implicitHeight
    focus: true
    Keys.priority: Keys.BeforeItem
    Keys.onPressed: (event) => {
        return root.handleKey(event);
    }
    Component.onCompleted: {
        resetWallpaperSelector();
    }

    NumberAnimation {
        id: scrollAnim

        target: wallView
        property: "contentX"
        duration: Constants.animSlow
        easing.type: Easing.OutQuint
    }

    ListModel {
        id: wallModel
    }

    ListModel {
        id: filteredModel
    }

    Timer {
        id: searchDebounce

        interval: 400
        repeat: false
        onTriggered: root.requestPage(1, false)
    }

    Process {
        id: loadWallpapersProc

        property var lines: []
        property int nextPageValue: 0

        command: []
        onExited: function(exitCode) {
            let newLines = lines;
            lines = [];
            let nextPage = nextPageValue;
            nextPageValue = 0;
            let finished = root.inFlightReq;
            root.inFlightReq = null;
            let desired = root.desiredRequest;
            root.desiredRequest = null;
            let prevNextPage = root.nextPageValue;

            // Superseded by a newer intent from another context (source
            // switch, new query/colour while loading): discard these
            // results entirely and run the latest intent instead. Applying
            // them anyway was the "switching stops the images" bug — stale
            // items landed in the cleared model and the follow-up request
            // then ran with whatever source was current by then.
            if (desired && finished && !root.sameContext(desired, finished)) {
                root.startRequest(desired);
                return ;
            }
            if (!finished)
                return ;

            let wasAppend = finished.append && root.modelContext && root.sameContext(finished, root.modelContext);
            if (wasAppend) {
                // Infinite scroll: append in place to both models. Search
                // is server-side, so filteredModel always mirrors wallModel
                // and appending the same items to both keeps them in sync
                // WITHOUT clearing filteredModel — a clear() resets the
                // ListView to the first photo on every page boundary.
                // currentIndex/contentX are untouched, delegates survive.
                let known = {};
                for (let k = 0; k < wallModel.count; k++) {
                    known[wallModel.get(k).rawPath] = true;
                }
                for (let i = 0; i < newLines.length; i++) {
                    if (!known[newLines[i].rawPath]) {
                        wallModel.append(newLines[i]);
                        filteredModel.append(newLines[i]);
                        known[newLines[i].rawPath] = true;
                    }
                }
            } else {
                wallModel.clear();
                for (let j = 0; j < newLines.length; j++) {
                    wallModel.append(newLines[j]);
                }
                root.modelContext = finished;
            }
            root.nextPageValue = nextPage;
            if (wasAppend && newLines.length === 0 && nextPage === 0) {
                // Empty append with no next page: the fetch failed (the
                // script prints only "#next 0"). Keep the previous page
                // number so reaching the end again retries instead of
                // pagination dying for good. A genuine last page returns
                // items with nextPage 0, so it is not affected.
                root.nextPageValue = prevNextPage;
            }
            if (!wasAppend)
                root.syncFilteredModel();

            if (desired && !root.sameRequest(desired, finished)) {
                // Same-context intent queued behind this load (e.g. an
                // append requested while its replace was still loading).
                root.startRequest(desired);
            } else if (wasAppend && newLines.length > 0 && filteredModel.count > 0 && !searchDebounce.running && root.nextPageValue > 0 && wallView.currentIndex >= filteredModel.count - 4) {
                // The user reached the end while this page was loading:
                // keep paginating. The newLines>0 condition prevents a
                // tight retry loop when the API keeps failing (see the
                // restore above).
                root.requestPage(root.nextPageValue, true);
            }
        }

        stdout: SplitParser {
            onRead: function(data) {
                let linesArr = data.split('\n');
                for (let i = 0; i < linesArr.length; i++) {
                    // Split the raw line so a legitimately empty trailing
                    // field is not lost; trim each field afterwards.
                    let line = linesArr[i];
                    let trimmed = line.trim();
                    if (trimmed === "")
                        continue;

                    // Meta: #next <next page or 0>
                    if (trimmed.indexOf("#next\t") === 0) {
                        let next = parseInt(trimmed.split('\t')[1]);
                        loadWallpapersProc.nextPageValue = isNaN(next) ? 0 : next;
                        continue;
                    }

                    // TSV: title, thumb, download, dest_filename, search_text, res_label, preview
                    let f = line.split('\t').map(function(part) {
                        return part.trim();
                    });
                    if (f.length < 4)
                        continue;

                    let title = f[0];
                    let preview = f[1];
                    let downloadUrl = f[2];
                    let destName = f[3];
                    let search = f.length > 4 ? f[4] : title.toLowerCase();
                    let resLabel = f.length > 5 ? f[5] : "";
                    let fallbackUrl = f.length > 6 ? f[6] : "";
                    let localPath = (downloadUrl.charAt(0) === "/") ? downloadUrl : (Quickshell.env("HOME") + "/Pictures/Wallpapers/" + destName);
                    loadWallpapersProc.lines.push({
                        "filePath": preview,
                        "rawPath": localPath,
                        "name": resLabel !== "" ? (title + " · " + resLabel) : title,
                        "downloadUrl": downloadUrl,
                        "searchText": search,
                        "fallbackUrl": fallbackUrl
                    });
                }
            }
        }

    }

    Process {
        id: downloadProc

        onExited: function(exitCode) {
            let entry = root.pendingEntry;
            root.pendingEntry = null;
            if (exitCode === 0 && entry) {
                let output = downloadOutput.text.trim().split('\n').filter(function(line) {
                    return line.trim() !== "";
                });
                let finalPath = output.length > 0 ? output[output.length - 1].trim() : entry.rawPath;
                root.applyEntry(entry, finalPath);
            }
        }

        stdout: StdioCollector {
            id: downloadOutput

            waitForEnd: true
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: root.layoutSpacing

        Item {
            id: topSearchContainer

            Layout.fillWidth: true
            Layout.preferredHeight: 38
            visible: !SettingsService.searchAtBottom
        }

        Item {
            id: sourceBarContainer

            Layout.fillWidth: true
            Layout.preferredHeight: root.sourceBarHeight

            Row {
                anchors.centerIn: parent
                spacing: Constants.sizeSm

                Repeater {
                    model: [
                        {
                            "id": "wallcrad",
                            "label": "Wallcrad"
                        },
                        {
                            "id": "wallspic",
                            "label": "Wallspic"
                        },
                        {
                            "id": "wallhalla",
                            "label": "Wallhalla"
                        }
                    ]

                    delegate: Rectangle {
                        id: sourceButton

                        required property var modelData
                        property bool isActive: root.source === modelData.id

                        width: 120
                        height: 26
                        radius: height / 2
                        color: isActive ? Theme.accent : Theme.bgSecondary
                        border.width: isActive ? 0 : 1
                        border.color: Theme.border

                        Behavior on color {
                            ColorAnimation {
                                duration: Constants.animFast
                            }

                        }

                        ThemedText {
                            anchors.centerIn: parent
                            text: sourceButton.modelData.label
                            customSize: Constants.sizeSm
                            font.bold: sourceButton.isActive
                            color: sourceButton.isActive ? Theme.bg : Theme.fg
                        }

                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: root.setSource(sourceButton.modelData.id)
                        }

                    }

                }

            }

        }

        Item {
            id: colorBar

            Layout.fillWidth: true
            Layout.preferredHeight: colorFlow.implicitHeight

            Flow {
                id: colorFlow

                width: parent.width
                spacing: 3

                Repeater {
                    model: root.colorChoices

                    delegate: Rectangle {
                        id: swatch

                        required property string modelData

                        width: 20
                        height: 20
                        radius: Constants.size2Xs
                        color: "#" + modelData
                        border.width: root.selectedColor === modelData ? 2 : 1
                        border.color: root.selectedColor === modelData ? Theme.accent : Theme.border

                        Behavior on border.color {
                            ColorAnimation {
                                duration: Constants.animFast
                            }

                        }

                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: {
                                root.selectedColor = (root.selectedColor === swatch.modelData) ? "" : swatch.modelData;
                                // The colour reload reads searchField.text, so
                                // stop a pending text debounce first.
                                searchDebounce.stop();
                                root.requestPage(1, false);
                            }
                        }

                    }

                }

            }

        }

        Item {
            id: wallContainer

            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.preferredHeight: root.cardItemHeight

            GhostEmptyState {
                anchors.centerIn: parent
                visible: filteredModel.count === 0 && !loadWallpapersProc.running
                text: (searchField.text === "" && root.selectedColor === "") ? ("Could not load wallpapers from " + root.sourceLabel(root.source)) : "No wallpapers found"
                isAnimating: visible
            }

            ListView {
                id: wallView

                anchors.fill: parent
                orientation: ListView.Horizontal
                spacing: Constants.sizeLg
                clip: true
                model: filteredModel
                currentIndex: -1
                highlightFollowsCurrentItem: false
                boundsBehavior: Flickable.StopAtBounds
                flickableDirection: Flickable.HorizontalFlick
                visible: filteredModel.count > 0

                // Wheel/drag scrolling moves contentX without touching
                // currentIndex or paging, so arrow keys afterwards flew
                // back to the start. Sync the selection to the viewport
                // and paginate when the end comes into view.
                onContentXChanged: {
                    // Sync the selection to the viewport even while a page
                    // load is running (only the fetch is gated below), so
                    // arrow keys during the load don't fly back to index 0.
                    if (scrollAnim.running || searchDebounce.running || filteredModel.count === 0)
                        return ;

                    let step = root.cardItemWidth + root.cardSpacing;
                    let firstVisible = Math.max(0, Math.min(Math.floor((contentX + 5) / step), filteredModel.count - 1));
                    if (wallView.currentIndex !== firstVisible)
                        wallView.currentIndex = firstVisible;

                    if (root.nextPageValue > 0 && firstVisible + root.visibleCards - 1 >= filteredModel.count - 4)
                        root.requestPage(root.nextPageValue, true);
                }

                add: Transition {
                    NumberAnimation {
                        properties: "opacity"
                        from: 0
                        to: 1
                        duration: Constants.animNormal
                        easing.type: Easing.OutQuint
                    }

                }

                populate: Transition {
                    NumberAnimation {
                        properties: "opacity"
                        from: 0
                        to: 1
                        duration: Constants.animNormal
                        easing.type: Easing.OutQuint
                    }

                }

                delegate: WallpaperCardDelegate {
                    selectorRoot: root
                    targetView: wallView
                }

                ScrollBar.horizontal: ScrollBar {
                    policy: ScrollBar.AlwaysOff
                }

            }

            // List loads (source switch, colour filter, next page) can
            // take seconds on Wallspic/Wallhalla; without feedback the
            // stale cards look like the filter did nothing.
            ThemedText {
                anchors.top: parent.top
                anchors.horizontalCenter: parent.horizontalCenter
                anchors.topMargin: Constants.sizeSm
                visible: loadWallpapersProc.running && !downloadProc.running
                text: "Loading…"
                customSize: Constants.sizeSm
                color: Theme.accent
                z: 20
            }

            ThemedText {
                anchors.bottom: parent.bottom
                anchors.horizontalCenter: parent.horizontalCenter
                visible: downloadProc.running
                text: "Downloading…"
                customSize: Constants.sizeSm
                color: Theme.accent
                z: 20
            }

        }

        Item {
            id: bottomSearchContainer

            Layout.fillWidth: true
            Layout.preferredHeight: 38
            visible: SettingsService.searchAtBottom
        }

    }

    ThemedSearchBar {
        id: searchField

        parent: SettingsService.searchAtBottom ? bottomSearchContainer : topSearchContainer
        anchors.fill: parent
        preferredHeight: 38
        placeholderText: "Search " + root.sourceLabel(root.source) + " wallpapers..."
        customSize: Constants.sizeMd
        onSearchRequested: (text) => {
            if (root.resetting)
                return ;

            searchDebounce.restart();
        }
        textField.Keys.onPressed: (event) => {
            return root.handleKey(event);
        }
    }

}

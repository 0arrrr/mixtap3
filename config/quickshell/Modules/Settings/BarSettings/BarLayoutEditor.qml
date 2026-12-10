import QtQuick
import QtQuick.Layouts
import qs.Core
import qs.Core.Components
import qs.Core.Services

// Drag-and-drop editor for the widgets of the active bar style. A board of
// four boxes (Available on top, Left | Center | Right below) holds one chip
// per widget. Every edit is saved at once through SettingsService, so the real
// bar is the preview.
//
// State lives in four ListModels with rows { wid, placeholder }. While a chip
// is dragged a placeholder row marks where it would land; the chip itself
// keeps its row until the drop so its MouseArea is never destroyed mid-drag.
Item {
    id: root

    readonly property string style: SettingsService.barStyle
    readonly property var boxes: ["hidden", "left", "center", "right"]
    readonly property int chipHeight: Constants.size3Xl - Constants.size3Xs
    readonly property int chipGap: Constants.sizeXs
    // No theme token for "not allowed", so the board owns one red.
    readonly property color rejectColor: "#e5484d"
    readonly property alias dragLayer: dragLayer
    // Drag state: the widget being held, where it came from, its width, the
    // zone and "others" index the placeholder sits at, and a zone that
    // refuses the widget.
    property string dragId: ""
    property string dragFrom: ""
    property real dragWidth: 0
    property bool dragging: false
    property string hoverZone: ""
    property int hoverIndex: -1
    property string rejectZone: ""
    // Chip to focus once it exists again after a keyboard or menu move.
    property string pendingFocus: ""
    // Context menu
    property bool menuOpen: false
    property var menuItems: []
    property int menuCurrent: 0
    property string menuWid: ""
    property Item menuOwner: null
    property string lastCommitted: ""
    property bool committing: false
    property var chipWidths: ({})

    function modelFor(zone) {
        return zone === "left" ? leftModel : (zone === "center" ? centerModel : (zone === "right" ? rightModel : hiddenModel));
    }

    function idsOf(zone) {
        const m = modelFor(zone);
        const out = [];
        for (let i = 0; i < m.count; i++) {
            const row = m.get(i);
            if (!row.placeholder && row.wid !== "")
                out.push(row.wid);
        }
        return out;
    }

    function canon(layout) {
        return JSON.stringify([layout.left || [], layout.center || [], layout.right || []]);
    }

    function load() {
        const layout = SettingsService.barLayouts ? SettingsService.barLayouts[style] : null;
        for (let i = 0; i < boxes.length; i++)
            modelFor(boxes[i]).clear();
        if (!layout)
            return;

        for (let z = 0; z < BarWidgetCatalog.zones.length; z++) {
            const zone = BarWidgetCatalog.zones[z];
            const ids = SettingsService.barZone(style, zone);
            for (let i = 0; i < ids.length; i++)
                modelFor(zone).append({
                    "wid": ids[i],
                    "placeholder": false
                });
        }
        const hidden = BarWidgetCatalog.hiddenIds(style, layout);
        for (let i = 0; i < hidden.length; i++)
            hiddenModel.append({
                "wid": hidden[i],
                "placeholder": false
            });
        lastCommitted = canon(layout);
    }

    function commit() {
        const layout = {
            "left": idsOf("left"),
            "center": idsOf("center"),
            "right": idsOf("right")
        };
        if (canon(layout) === lastCommitted)
            return;

        committing = true;
        SettingsService.setBarLayout(style, layout);
        committing = false;
        const saved = SettingsService.barLayouts[style];
        lastCommitted = saved ? canon(saved) : canon(layout);
        // The service may have cleaned something the board still shows.
        if (lastCommitted !== canon(layout))
            load();
    }

    function reset() {
        SettingsService.resetBarLayout(style);
        load();
    }

    function locate(wid) {
        for (let b = 0; b < boxes.length; b++) {
            const m = modelFor(boxes[b]);
            for (let i = 0; i < m.count; i++) {
                if (!m.get(i).placeholder && m.get(i).wid === wid)
                    return {
                        "zone": boxes[b],
                        "index": i
                    };
            }
        }
        return null;
    }

    function conflicts(a, b) {
        const ia = BarWidgetCatalog.info(a);
        const ib = BarWidgetCatalog.info(b);
        return (ia && ia.conflicts.indexOf(BarWidgetCatalog.canonical(b)) !== -1) || (ib && ib.conflicts.indexOf(BarWidgetCatalog.canonical(a)) !== -1);
    }

    // Moves wid to zone at index (in the zone's list without wid) and saves.
    function moveTo(wid, zone, index) {
        const from = locate(wid);
        if (from === null)
            return false;

        if (zone !== "hidden" && !BarWidgetCatalog.isAllowed(style, wid, zone))
            return false;

        modelFor(from.zone).remove(from.index);
        const target = modelFor(zone);
        target.insert(Math.max(0, Math.min(index, target.count)), {
            "wid": wid,
            "placeholder": false
        });
        if (zone !== "hidden") {
            // A widget that cannot share the bar with this one goes to Available.
            for (let z = 0; z < BarWidgetCatalog.zones.length; z++) {
                const m = modelFor(BarWidgetCatalog.zones[z]);
                for (let i = m.count - 1; i >= 0; i--) {
                    const other = m.get(i).wid;
                    if (other !== wid && conflicts(wid, other)) {
                        m.remove(i);
                        hiddenModel.append({
                            "wid": other,
                            "placeholder": false
                        });
                    }
                }
            }
        }
        commit();
        return true;
    }

    function moveKeyed(wid, zone, index) {
        pendingFocus = wid;
        if (!moveTo(wid, zone, index))
            pendingFocus = "";
    }

    function step(wid, delta) {
        const at = locate(wid);
        if (at === null)
            return;

        const next = at.index + delta;
        if (next < 0 || next >= modelFor(at.zone).count)
            return;

        moveKeyed(wid, at.zone, next);
    }

    function allowedBoxes(wid) {
        return boxes.filter(z => {
            return z === "hidden" || BarWidgetCatalog.isAllowed(style, wid, z);
        });
    }

    function shiftZone(wid, delta) {
        const at = locate(wid);
        if (at === null)
            return;

        const order = allowedBoxes(wid);
        const next = order.indexOf(at.zone) + delta;
        if (next < 0 || next >= order.length)
            return;

        moveKeyed(wid, order[next], modelFor(order[next]).count);
    }

    // ---- drag ----------------------------------------------------------

    function beginDrag(wid, zone, width) {
        dragId = wid;
        dragFrom = zone;
        dragWidth = width;
        chipWidths[wid] = width;
    }

    function removePlaceholder() {
        for (let b = 0; b < boxes.length; b++) {
            const m = modelFor(boxes[b]);
            for (let i = m.count - 1; i >= 0; i--) {
                if (m.get(i).placeholder)
                    m.remove(i);
            }
        }
    }

    function clearHover() {
        removePlaceholder();
        hoverZone = "";
        hoverIndex = -1;
    }

    // Where in zone the pointer (x, y in its Flow) would insert the dragged
    // chip. Computed against the layout of the OTHER chips only, as if there
    // were no placeholder and the held chip had left, so opening the gap never
    // moves the answer.
    function dropIndex(zone, flowWidth, px, py) {
        const m = modelFor(zone);
        const slots = [];
        for (let i = 0; i < m.count; i++) {
            const row = m.get(i);
            if (row.placeholder || row.wid === dragId)
                continue;

            slots.push((chipWidths[row.wid] || 100) + chipGap);
        }
        const rowH = chipHeight + chipGap;
        let x = 0;
        let rowNo = 0;
        const pos = [];
        for (let i = 0; i < slots.length; i++) {
            if (x > 0 && x + slots[i] > flowWidth) {
                x = 0;
                rowNo++;
            }
            pos.push({
                "row": rowNo,
                "mid": x + (slots[i] - chipGap) / 2
            });
            x += slots[i];
        }
        if (pos.length === 0)
            return 0;

        const wanted = Math.max(0, Math.min(rowNo, Math.floor(py / rowH)));
        let last = -1;
        for (let i = 0; i < pos.length; i++) {
            if (pos[i].row < wanted)
                continue;

            if (pos[i].row > wanted)
                return i;

            if (px < pos[i].mid)
                return i;

            last = i;
        }
        return last + 1;
    }

    function hover(zone, index) {
        if (hoverZone === zone && hoverIndex === index)
            return;

        removePlaceholder();
        const m = modelFor(zone);
        // index counts the others; find that spot among the real rows.
        let raw = m.count;
        let seen = 0;
        for (let i = 0; i < m.count; i++) {
            if (m.get(i).wid === dragId)
                continue;

            if (seen === index) {
                raw = i;
                break;
            }
            seen++;
        }
        m.insert(raw, {
            "wid": "",
            "placeholder": true
        });
        hoverZone = zone;
        hoverIndex = index;
    }

    function dragOver(zone, flowWidth, x, y) {
        if (dragId === "" || !dragging)
            return;

        if (zone !== "hidden" && !BarWidgetCatalog.isAllowed(style, dragId, zone)) {
            rejectZone = zone;
            clearHover();
            return;
        }
        rejectZone = "";
        hover(zone, dropIndex(zone, flowWidth, x, y));
    }

    function dragLeave(zone) {
        if (rejectZone === zone)
            rejectZone = "";

        if (hoverZone === zone)
            clearHover();
    }

    function endDrag(drop) {
        if (dragId === "")
            return;

        const wid = dragId;
        const zone = hoverZone;
        const index = hoverIndex;
        clearHover();
        rejectZone = "";
        dragId = "";
        dragFrom = "";
        dragging = false;
        if (drop && zone !== "") {
            Qt.callLater(() => {
                return moveTo(wid, zone, index);
            });
        } else {
            // A change that arrived from elsewhere during the drag is applied now.
            const stored = SettingsService.barLayouts ? SettingsService.barLayouts[style] : null;
            if (stored && canon(stored) !== lastCommitted)
                load();

        }
    }

    // ---- context menu --------------------------------------------------

    function openMenuFor(chip, x, y) {
        const entries = [];
        const wid = chip.wid;
        const at = locate(wid);
        if (at === null)
            return;

        const names = {
            "left": "Left",
            "center": "Center",
            "right": "Right"
        };
        for (let z = 0; z < BarWidgetCatalog.zones.length; z++) {
            const zone = BarWidgetCatalog.zones[z];
            if (zone !== at.zone && BarWidgetCatalog.isAllowed(style, wid, zone))
                entries.push({
                    "text": "Move to " + names[zone],
                    "zone": zone,
                    "step": 0
                });
        }
        if (at.zone !== "hidden") {
            if (at.index > 0)
                entries.push({
                    "text": "Move earlier",
                    "zone": "",
                    "step": -1
                });

            if (at.index < modelFor(at.zone).count - 1)
                entries.push({
                    "text": "Move later",
                    "zone": "",
                    "step": 1
                });

            entries.push({
                "text": "Hide",
                "zone": "hidden",
                "step": 0
            });
        }
        if (entries.length === 0)
            return;

        const p = chip.mapToItem(root, x, y);
        menuItems = entries;
        menuCurrent = 0;
        menuWid = wid;
        menuOwner = chip;
        menu.x = Math.max(0, Math.min(p.x, root.width - menu.width));
        menu.y = Math.max(0, Math.min(p.y + 4, root.height - menu.height));
        menuOpen = true;
        menu.forceActiveFocus();
    }

    function closeMenu() {
        menuOpen = false;
        if (menuOwner)
            menuOwner.forceActiveFocus();
    }

    function runMenu(i) {
        const entry = menuItems[i];
        const wid = menuWid;
        menuOpen = false;
        if (!entry)
            return;

        if (entry.zone !== "")
            moveKeyed(wid, entry.zone, modelFor(entry.zone).count);
        else
            step(wid, entry.step);
    }

    implicitHeight: board.implicitHeight
    Component.onCompleted: load()
    onStyleChanged: load()

    Connections {
        function onBarLayoutsChanged() {
            const layout = SettingsService.barLayouts ? SettingsService.barLayouts[root.style] : null;
            if (!root.committing && root.dragId === "" && layout && root.canon(layout) !== root.lastCommitted)
                root.load();
        }

        target: SettingsService
    }

    ListModel {
        id: hiddenModel
    }

    ListModel {
        id: leftModel
    }

    ListModel {
        id: centerModel
    }

    ListModel {
        id: rightModel
    }

    ColumnLayout {
        id: board

        width: parent.width
        spacing: Constants.sizeSm

        BarLayoutZone {
            Layout.fillWidth: true
            editor: root
            zone: "hidden"
            title: "Available"
            subtitle: "Every widget is on the bar"
            minHeight: 0
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Constants.sizeSm

            Repeater {
                model: [
                    {
                        "zone": "left",
                        "title": "Left"
                    },
                    {
                        "zone": "center",
                        "title": "Center"
                    },
                    {
                        "zone": "right",
                        "title": "Right"
                    }
                ]

                BarLayoutZone {
                    required property var modelData

                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.preferredWidth: 1
                    editor: root
                    zone: modelData.zone
                    title: modelData.title
                }
            }
        }

        ThemedText {
            Layout.fillWidth: true
            text: "Right-click a widget for more options. With the keyboard: Tab to a widget, Ctrl+arrows move it, Delete hides it."
            customSize: Constants.sizeXs + 2
            color: Theme.muted
            wrapMode: Text.WordWrap
        }
    }

    // Held chips live here so they draw above every box.
    Item {
        id: dragLayer

        anchors.fill: parent
        z: 100
    }

    // Context menu: click outside closes it.
    MouseArea {
        anchors.fill: parent
        z: 150
        enabled: root.menuOpen
        visible: root.menuOpen
        acceptedButtons: Qt.AllButtons
        onPressed: root.closeMenu()
    }

    Rectangle {
        id: menu

        visible: root.menuOpen
        z: 200
        width: 168
        height: menuColumn.implicitHeight + Constants.size2Xs * 2
        radius: Constants.sizeSm
        color: Theme.opaqueBg
        border.width: 1
        border.color: Theme.border
        Accessible.role: Accessible.PopupMenu
        Keys.onPressed: event => {
            if (event.key === Qt.Key_Down) {
                root.menuCurrent = (root.menuCurrent + 1) % root.menuItems.length;
            } else if (event.key === Qt.Key_Up) {
                root.menuCurrent = (root.menuCurrent + root.menuItems.length - 1) % root.menuItems.length;
            } else if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Space) {
                root.runMenu(root.menuCurrent);
            } else if (event.key === Qt.Key_Escape) {
                root.closeMenu();
            } else {
                return;
            }
            event.accepted = true;
        }

        Column {
            id: menuColumn

            x: Constants.size2Xs
            y: Constants.size2Xs
            width: parent.width - Constants.size2Xs * 2

            Repeater {
                model: root.menuItems

                Rectangle {
                    required property var modelData
                    required property int index

                    width: menuColumn.width
                    height: Constants.size2Xl + Constants.size2Xs
                    radius: Constants.sizeXs
                    color: root.menuCurrent === index ? Theme.bgAccent : "transparent"
                    Accessible.role: Accessible.MenuItem
                    Accessible.name: modelData.text

                    ThemedText {
                        x: Constants.sizeSm
                        anchors.verticalCenter: parent.verticalCenter
                        text: modelData.text
                        color: root.menuCurrent === index ? Theme.accent : Theme.fg
                    }

                    MouseArea {
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onEntered: root.menuCurrent = index
                        onClicked: root.runMenu(index)
                    }
                }
            }
        }
    }
}

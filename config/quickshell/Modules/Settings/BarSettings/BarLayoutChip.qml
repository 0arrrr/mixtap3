import QtQuick
import qs.Core
import qs.Core.Components
import qs.Core.Services

// One widget in a bar layout zone. The root is the slot the zone's Flow lays
// out; the pill ("floater") inside it is what the user grabs. While it is
// dragged the floater moves to the editor's drag layer, so it follows the
// pointer above every zone, and the slot collapses so neighbours close the gap.
// A placeholder row (placeholder: true) is the gap where a drag will land.
Item {
    id: root

    required property var editor
    required property string zone
    required property string wid
    required property bool placeholder
    readonly property var entry: placeholder ? null : BarWidgetCatalog.info(wid)
    readonly property bool available: placeholder || BarWidgetCatalog.isAvailable(wid)
    readonly property bool lifted: floater.Drag.active
    readonly property string label: entry ? entry.label : wid
    readonly property string zoneTitle: zone === "hidden" ? "Available" : zone

    activeFocusOnTab: !placeholder && available && editor.enabled
    width: lifted ? 0 : (placeholder ? editor.dragWidth : face.width) + editor.chipGap
    height: editor.chipHeight + editor.chipGap
    Accessible.role: Accessible.Button
    Accessible.name: placeholder ? "" : label + ", " + zoneTitle
    Accessible.description: "Control and arrow keys move it, Delete hides it, Enter opens the move menu"
    Keys.onPressed: event => {
        if (placeholder)
            return;

        const ctrl = (event.modifiers & Qt.ControlModifier) !== 0;
        if (ctrl && event.key === Qt.Key_Left)
            editor.step(wid, -1);
        else if (ctrl && event.key === Qt.Key_Right)
            editor.step(wid, 1);
        else if (ctrl && event.key === Qt.Key_Up)
            editor.shiftZone(wid, -1);
        else if (ctrl && event.key === Qt.Key_Down)
            editor.shiftZone(wid, 1);
        else if (event.key === Qt.Key_Delete || event.key === Qt.Key_Backspace)
            editor.moveKeyed(wid, "hidden", editor.modelFor("hidden").count);
        else if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Space || event.key === Qt.Key_Menu)
            editor.openMenuFor(root, face.width / 2, face.height);
        else
            return;
        event.accepted = true;
    }
    Component.onCompleted: {
        // A chip that was just moved by keyboard or menu takes focus back.
        if (!placeholder && editor.pendingFocus === wid) {
            editor.pendingFocus = "";
            Qt.callLater(() => {
                return root.forceActiveFocus();
            });
        }
    }

    // The gap a dragged chip will drop into.
    Rectangle {
        visible: root.placeholder
        width: editor.dragWidth
        height: editor.chipHeight
        radius: height / 2
        color: Theme.bgAccent
        border.width: 1
        border.color: Theme.accent
        opacity: root.placeholder ? 1 : 0

        Behavior on opacity {
            NumberAnimation {
                duration: Constants.animFast
                easing.type: Easing.OutCubic
            }
        }
    }

    Item {
        id: floater

        visible: !root.placeholder
        width: face.width
        height: face.height
        Drag.active: grab.drag.active
        Drag.source: root
        Drag.keys: ["mixtap3-bar-widget"]
        Drag.hotSpot.x: width / 2
        Drag.hotSpot.y: height / 2
        states: State {
            when: floater.Drag.active

            ParentChange {
                target: floater
                parent: root.editor.dragLayer
            }
        }

        Rectangle {
            id: face

            width: faceRow.implicitWidth + Constants.sizeLg * 2
            height: root.editor.chipHeight
            radius: height / 2
            scale: root.lifted ? 1.06 : (grab.pressed ? 0.97 : 1)
            opacity: !root.available ? 0.4 : (root.lifted ? 0.92 : 1)
            color: root.lifted ? Theme.bgAccent : (hover.hovered && root.available ? Theme.bgSecondary : Theme.bgTertiary)
            border.width: 1
            border.color: root.activeFocus ? Theme.accent : (root.lifted ? Theme.accent : Theme.border)
            // The editor measures drops against the widths of these pills.
            function remember() {
                if (root.wid !== "")
                    root.editor.chipWidths[root.wid] = width;
            }

            onWidthChanged: remember()
            Component.onCompleted: remember()

            Row {
                id: faceRow

                anchors.centerIn: parent
                spacing: Constants.sizeXs

                SvgIcon {
                    icon: root.entry ? root.entry.icon : ""
                    iconSize: Constants.sizeMd
                    iconColor: root.lifted || root.activeFocus ? Theme.accent : Theme.fg
                    flat: true
                    anchors.verticalCenter: parent.verticalCenter
                }

                ThemedText {
                    text: root.label
                    customSize: Constants.sizeXs + 3
                    anchors.verticalCenter: parent.verticalCenter
                }
            }

            Behavior on scale {
                NumberAnimation {
                    duration: Constants.animFast
                    easing.type: Easing.OutCubic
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

        HoverHandler {
            id: hover

            cursorShape: !root.available ? Qt.ForbiddenCursor : (root.lifted ? Qt.ClosedHandCursor : Qt.OpenHandCursor)
        }

        TapHandler {
            acceptedButtons: Qt.RightButton
            enabled: root.available && !root.placeholder
            onTapped: point => {
                root.forceActiveFocus();
                root.editor.openMenuFor(root, point.position.x, point.position.y);
            }
        }

        ThemedTooltip {
            visible: hover.hovered && !root.lifted && !root.editor.menuOpen && root.entry !== null
            text: root.entry === null ? "" : (root.available ? root.entry.description : "Requires the " + root.entry.component + " component")
        }

        MouseArea {
            id: grab

            anchors.fill: parent
            acceptedButtons: Qt.LeftButton
            enabled: root.available && !root.placeholder
            preventStealing: true // the settings page is a Flickable
            drag.target: floater
            drag.threshold: 4
            onPressed: {
                root.forceActiveFocus();
                root.editor.beginDrag(root.wid, root.zone, face.width);
            }
            // released always comes before the drag and the Drag.active
            // binding end, so the hover state is still intact here.
            onReleased: root.editor.endDrag(true)
            onCanceled: root.editor.endDrag(false)
            drag.onActiveChanged: {
                if (drag.active) {
                    root.editor.dragging = true;
                } else {
                    root.editor.endDrag(false); // no-op after a normal release
                    floater.x = 0;
                    floater.y = 0;
                }
            }
        }
    }
}

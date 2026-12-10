import QtQuick
import qs.Core
import qs.Core.Components
import qs.Core.Services

// One box of the bar layout board: a title, a count and a wrapping Flow of
// chips. It is also a DropArea; the editor decides what a hover means.
Rectangle {
    id: box

    required property var editor
    required property string zone
    required property string title
    property string subtitle: ""
    property int minHeight: Constants.size5Xl * 2
    readonly property var zoneModel: editor.modelFor(zone)
    readonly property bool rejecting: editor.rejectZone === zone
    readonly property bool receiving: editor.hoverZone === zone
    // Real widgets in the box right now: the placeholder does not count and
    // the chip being dragged out of it does not either.
    readonly property int shown: {
        // rows = chips + the placeholder; the placeholder stands for the chip
        // that is about to arrive, so only the chip dragged away is removed.
        const away = editor.dragging && editor.dragFrom === zone ? 1 : 0;
        return zoneModel.count - away;
    }
    readonly property alias flow: flow

    implicitHeight: Math.max(content.implicitHeight + Constants.sizeLg * 2, minHeight)
    radius: Constants.sizeSm
    color: rejecting ? Qt.rgba(editor.rejectColor.r, editor.rejectColor.g, editor.rejectColor.b, 0.16) : Theme.bgSecondary
    border.width: 1
    border.color: rejecting ? editor.rejectColor : (receiving ? Theme.accent : Theme.border)

    Column {
        id: content

        x: Constants.sizeLg
        y: Constants.sizeLg
        width: parent.width - Constants.sizeLg * 2
        spacing: Constants.sizeSm

        Item {
            width: parent.width
            height: titleText.implicitHeight

            ThemedText {
                id: titleText

                text: box.title.toUpperCase()
                customSize: Constants.sizeXs + 2
                font.weight: Font.Bold
                font.letterSpacing: 0.9
                color: box.rejecting ? box.editor.rejectColor : Theme.muted
            }

            ThemedText {
                anchors.right: parent.right
                text: box.rejecting ? "Not allowed here" : String(box.shown)
                customSize: Constants.sizeXs + 2
                color: box.rejecting ? box.editor.rejectColor : Theme.muted
            }
        }

        Flow {
            id: flow

            width: parent.width
            height: Math.max(implicitHeight, box.editor.chipHeight + box.editor.chipGap)
            spacing: 0

            move: Transition {
                NumberAnimation {
                    properties: "x,y"
                    duration: Constants.animNormal
                    easing.type: Easing.OutCubic
                }
            }

            Repeater {
                model: box.zoneModel

                BarLayoutChip {
                    editor: box.editor
                    zone: box.zone
                }
            }
        }
    }

    // Empty box hint: a dashed outline with a short line of text.
    Canvas {
        id: hintOutline

        visible: box.shown === 0 && !box.rejecting
        x: Constants.sizeLg
        y: Constants.sizeLg + titleText.implicitHeight + Constants.sizeSm
        width: parent.width - Constants.sizeLg * 2
        height: box.editor.chipHeight
        onPaint: {
            const ctx = getContext("2d");
            ctx.reset();
            ctx.strokeStyle = String(Theme.muted);
            ctx.lineWidth = 1;
            ctx.setLineDash([4, 4]);
            const r = height / 2;
            ctx.beginPath();
            ctx.moveTo(r, 0.5);
            ctx.lineTo(width - r, 0.5);
            ctx.arc(width - r, r, r - 0.5, -Math.PI / 2, Math.PI / 2);
            ctx.lineTo(r, height - 0.5);
            ctx.arc(r, r, r - 0.5, Math.PI / 2, Math.PI * 1.5);
            ctx.stroke();
        }
        onWidthChanged: requestPaint()
        onVisibleChanged: requestPaint()

        Connections {
            function onMutedChanged() {
                hintOutline.requestPaint();
            }

            target: Theme
        }

        ThemedText {
            anchors.centerIn: parent
            text: box.subtitle !== "" ? box.subtitle : "Drop here"
            customSize: Constants.sizeXs + 2
            color: Theme.muted
        }
    }

    DropArea {
        anchors.fill: parent
        keys: ["mixtap3-bar-widget"]
        onEntered: drag => {
            box.editor.dragOver(box.zone, flow.width, drag.x - flow.x - content.x, drag.y - flow.y - content.y);
        }
        onPositionChanged: drag => {
            box.editor.dragOver(box.zone, flow.width, drag.x - flow.x - content.x, drag.y - flow.y - content.y);
        }
        onExited: box.editor.dragLeave(box.zone)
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

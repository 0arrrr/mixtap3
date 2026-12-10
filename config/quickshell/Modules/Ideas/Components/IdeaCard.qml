import QtQuick
import QtQuick.Layouts
import qs.Core
import qs.Core.Components

// One idea in a column. The root is the slot the column's ColumnLayout lays
// out; the Card ("face") inside it is what the user grabs. While it is dragged
// the face moves to the board's drag layer so it follows the pointer above the
// columns, and the slot collapses so the cards below close the gap.
Item {
    id: root

    property var idea: ({
    })
    property string agentLabel: ""
    property var dragLayer: null
    property color baseColor: Theme.accent
    readonly property bool running: !!idea.running
    readonly property bool canDrag: !running && dragLayer !== null
    readonly property bool lifted: face.Drag.active
    readonly property bool hovered: grab.containsMouse && !lifted
    // Old cards have no outcome field: only then fall back to error/result.
    // A present outcome (even "") is authoritative, so a failed plan run
    // (error set, outcome "") does not show the implementation pill.
    readonly property string outcome: idea.outcome !== undefined && idea.outcome !== null ? idea.outcome : (idea.error ? "error" : (idea.result ? "ok" : ""))
    readonly property bool showPill: (idea.status === "done" && outcome !== "") || outcome === "error"
    readonly property bool pillOk: outcome === "ok" || (idea.status === "done" && !idea.error)

    // Fresh-install evaluation of the plan, and the promotion outcome once the
    // card has been implemented. Legacy cards have none of these fields.
    readonly property string installEval: idea.install_eval || ""
    readonly property string installStatus: idea.install_status || ""
    readonly property bool installSaved: installStatus === "saved"
    readonly property bool installFailed: installStatus === "error"
    readonly property bool installPending: installStatus === "pending"
    readonly property bool installAvailable: installEval === "installable" && !(idea.save_for_install === true)
    readonly property bool showInstallPill: installSaved || installFailed || installPending || (installAvailable && !showPill)
    readonly property string installPillText: installSaved ? "Guardado ✓ " + (idea.install_commit || "") : installFailed ? "Error al guardar" : installPending ? "Guardando…" : "Instalable"
    readonly property color installPillAccent: installSaved ? Qt.hsla((Theme.accent.hslHue + 0.66) % 1, Math.max(0.45, Math.min(0.85, Theme.accent.hslSaturation)), Theme.isDark ? 0.62 : 0.45, 1) : installFailed ? Theme.accentComplementary : Theme.accent
    readonly property color installPillBackground: installSaved ? Qt.rgba(installPillAccent.r, installPillAccent.g, installPillAccent.b, 0.25) : installFailed ? Qt.rgba(Theme.accentComplementary.r, Theme.accentComplementary.g, Theme.accentComplementary.b, 0.18) : Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.18)

    // Per-card hue jitter so neighbouring cards do not share one flat colour.
    readonly property real hueJitter: {
        let h = 0;
        const id = String(idea.id || "");
        for (let i = 0; i < id.length; i++)
            h = (h * 31 + id.charCodeAt(i)) % 1000;
        return ((h % 7) - 3) * 0.015;
    }
    readonly property real hue: (baseColor.hslHue + hueJitter + 1) % 1
    readonly property real saturation: Math.max(0.45, Math.min(0.85, baseColor.hslSaturation))
    readonly property real tintLightness: (Theme.isDark ? 0.20 : 0.85) + (hovered ? 0.05 : 0)
    readonly property color strongColor: Qt.hsla(hue, saturation, Theme.isDark ? 0.62 : 0.45, 1)
    readonly property color tintColor: Qt.hsla(hue, saturation, tintLightness, 0.9)
    readonly property color pillAccent: pillOk ? Qt.hsla((Theme.accent.hslHue + 0.66) % 1, Math.max(0.45, Math.min(0.85, Theme.accent.hslSaturation)), Theme.isDark ? 0.62 : 0.45, 1) : Theme.accentComplementary
    readonly property color pillBackground: pillOk ? Qt.rgba(pillAccent.r, pillAccent.g, pillAccent.b, 0.25) : Qt.rgba(Theme.accentComplementary.r, Theme.accentComplementary.g, Theme.accentComplementary.b, 0.18)

    signal opened()
    signal dragBegan()
    signal dragReleased()
    signal dragCanceled()

    Layout.fillWidth: true
    implicitWidth: face.implicitWidth
    implicitHeight: lifted ? 0 : face.implicitHeight

    Card {
        id: face

        x: 0
        y: 0
        width: root.width
        height: implicitHeight
        z: root.lifted ? 10 : 0
        contentPadding: Constants.sizeMd
        backgroundColor: root.tintColor
        borderColor: root.running ? Theme.accent : root.strongColor
        scale: root.lifted ? 1.04 : (root.hovered ? 1.015 : 1)
        opacity: root.lifted ? 0.95 : 1
        Drag.active: grab.drag.active
        Drag.source: face
        Drag.keys: ["mixtap3-idea-card"]
        Drag.hotSpot.x: width / 2
        Drag.hotSpot.y: height / 2
        states: State {
            when: face.Drag.active

            ParentChange {
                target: face
                parent: root.dragLayer
            }
        }

        // Left status bar, flush with the card's left edge. It lives in the
        // Card's content container (the default property alias), so negative
        // margins pull it back to the edge; the top/bottom insets keep its
        // ends clear of the card's rounded corners.
        Rectangle {
            width: 6
            radius: width / 2
            color: root.strongColor
            anchors.left: parent.left
            anchors.leftMargin: -face.contentPadding
            anchors.top: parent.top
            anchors.topMargin: -face.contentPadding + 8
            anchors.bottom: parent.bottom
            anchors.bottomMargin: -face.contentPadding + 8
        }

        ColumnLayout {
            anchors.left: parent.left
            anchors.right: parent.right
            spacing: Constants.size2Xs

            ThemedText {
                text: root.idea.title || ""
                font.weight: Font.Bold
                wrapMode: Text.WordWrap
                maximumLineCount: 2
                elide: Text.ElideRight
                Layout.fillWidth: true
            }

            ThemedText {
                text: root.agentLabel
                visible: text !== ""
                customSize: Constants.sizeXs + 2
                color: root.strongColor
                elide: Text.ElideRight
                Layout.fillWidth: true
            }

            ThemedText {
                text: root.idea.workdir || "(private scratch folder)"
                customSize: Constants.sizeXs + 1
                color: Theme.muted
                elide: Text.ElideLeft
                Layout.fillWidth: true
            }

            RowLayout {
                visible: root.showPill || root.showInstallPill
                spacing: Constants.sizeXs
                Layout.fillWidth: true

                Rectangle {
                    id: pill

                    visible: root.showPill
                    implicitWidth: pillRow.implicitWidth + Constants.sizeSm * 2
                    implicitHeight: pillRow.implicitHeight + Constants.size2Xs
                    radius: height / 2
                    color: root.pillBackground
                    border.width: 1
                    border.color: root.pillAccent

                    RowLayout {
                        id: pillRow

                        anchors.centerIn: parent
                        spacing: Constants.sizeXs

                        SvgIcon {
                            icon: root.pillOk ? "check" : "warning"
                            flat: true
                            iconSize: Constants.sizeSm
                            iconColor: root.pillAccent
                        }

                        ThemedText {
                            text: root.pillOk ? "Implemented" : "Failed"
                            customSize: Constants.sizeXs + 1
                            font.weight: Font.Bold
                            color: root.pillAccent
                        }

                    }

                }

                Rectangle {
                    id: installPill

                    visible: root.showInstallPill
                    implicitWidth: installPillRow.implicitWidth + Constants.sizeSm * 2
                    implicitHeight: installPillRow.implicitHeight + Constants.size2Xs
                    radius: height / 2
                    color: root.installPillBackground
                    border.width: 1
                    border.color: root.installPillAccent

                    RowLayout {
                        id: installPillRow

                        anchors.centerIn: parent
                        spacing: Constants.sizeXs

                        ThemedText {
                            text: root.installPillText
                            customSize: Constants.sizeXs + 1
                            font.weight: Font.Bold
                            color: root.installPillAccent
                        }

                    }

                }

            }

            RowLayout {
                visible: root.running
                spacing: Constants.sizeXs

                SvgIcon {
                    icon: "refresh"
                    flat: true
                    iconSize: Constants.sizeMd
                    iconColor: Theme.accent

                    RotationAnimator on rotation {
                        from: 0
                        to: 360
                        duration: 1200
                        loops: Animation.Infinite
                        running: root.running && Constants.durationFactor > 0
                    }

                }

                ThemedText {
                    text: (root.idea.running || "") + "..."
                    customSize: Constants.sizeXs + 2
                    color: Theme.accent
                }

            }

            RowLayout {
                visible: !root.running && (root.idea.error || "") !== ""
                spacing: Constants.sizeXs

                SvgIcon {
                    icon: "warning"
                    flat: true
                    iconSize: Constants.sizeMd
                    iconColor: Theme.accentComplementary
                }

                ThemedText {
                    text: root.idea.error || ""
                    customSize: Constants.sizeXs + 1
                    color: Theme.accentComplementary
                    elide: Text.ElideRight
                    maximumLineCount: 1
                    Layout.fillWidth: true
                }

            }

        }

        MouseArea {
            id: grab

            anchors.fill: parent
            // The Card's default alias puts children in its padded content
            // container; negative margins make the grab cover the whole face.
            anchors.margins: -face.contentPadding
            hoverEnabled: true
            preventStealing: true
            drag.threshold: 8
            drag.target: root.canDrag ? face : null
            cursorShape: root.running ? Qt.ArrowCursor : (root.lifted ? Qt.ClosedHandCursor : Qt.PointingHandCursor)
            property bool wasDragging: false

            onPressed: {
                wasDragging = false;
                if (root.canDrag)
                    root.dragBegan();

            }
            onReleased: {
                if (wasDragging)
                    root.dragReleased();
                else
                    root.opened();
                wasDragging = false;
            }
            onCanceled: {
                wasDragging = false;
                if (root.canDrag)
                    root.dragCanceled();
            }
            drag.onActiveChanged: {
                if (drag.active) {
                    wasDragging = true;
                } else {
                    face.x = 0;
                    face.y = 0;
                }
            }
        }

        Behavior on scale {
            NumberAnimation {
                duration: Constants.animFast
                easing.type: Easing.OutCubic
            }
        }

        Behavior on opacity {
            NumberAnimation {
                duration: Constants.animFast
            }
        }

    }

}

import QtQuick
import QtQuick.Layouts
import qs.Core
import qs.Core.Components
import qs.Core.Services
import qs.Modules.Bar.Components

// One zone (left, center or right) of the convex bar: the widgets the layout
// puts there, in order. Neighbouring capsule widgets (control center,
// notifications, tray) share one rounded background, like the status capsule.
Item {
    id: root

    property string style: "convex"
    property string zone: "left"
    property QtObject mainBar: null
    // Draws a divider between the visible segments (center zone).
    property bool dividers: false
    property bool animateTransitions: true
    readonly property var wanted: BarWidgetCatalog.visibleZone(style, zone)
    // Only changes when the list really changes, so the widgets are not
    // recreated every time the layout object is replaced.
    property var ids: []
    readonly property var segments: {
        let out = [];
        for (let i = 0; i < ids.length; i++) {
            let info = BarWidgetCatalog.info(ids[i]);
            let capsule = info !== null && info.capsule;
            if (capsule && out.length > 0 && out[out.length - 1].capsule)
                out[out.length - 1].ids.push(ids[i]);
            else
                out.push({
                    "capsule": capsule,
                    "ids": [ids[i]]
                });
        }
        return out;
    }
    // Bumped when a segment appears or disappears, so the dividers update.
    property int visRev: 0

    function anyVisibleBefore(index, rev) {
        for (let i = 0; i < index; i++) {
            let item = segmentRepeater.itemAt(i);
            if (item && item.segmentVisible)
                return true;

        }
        return false;
    }

    implicitWidth: zoneRow.implicitWidth
    implicitHeight: SettingsService.barWidgetHeight
    onWantedChanged: {
        if (JSON.stringify(wanted) !== JSON.stringify(ids))
            ids = wanted;

    }
    Component.onCompleted: ids = wanted

    RowLayout {
        id: zoneRow

        anchors.verticalCenter: parent.verticalCenter
        anchors.left: parent.left
        spacing: Constants.sizeXs

        Repeater {
            id: segmentRepeater

            model: root.segments

            delegate: RowLayout {
                id: cell

                required property var modelData
                required property int index
                readonly property bool segmentVisible: segment.wantVisible

                spacing: Constants.sizeXs
                visible: segmentVisible
                Layout.alignment: Qt.AlignVCenter

                Divider {
                    vertical: true
                    visible: root.dividers && cell.segmentVisible && root.anyVisibleBefore(cell.index, root.visRev)
                    opacity: visible ? 1 : 0
                    Layout.fillHeight: false
                    Layout.preferredHeight: Constants.sizeLg
                    Layout.preferredWidth: visible ? 1 : 0
                    Layout.alignment: Qt.AlignVCenter
                }

                Rectangle {
                    id: segment

                    readonly property bool capsule: cell.modelData.capsule
                    readonly property bool wantVisible: innerRow.implicitWidth > 0.5

                    implicitHeight: SettingsService.barWidgetHeight
                    implicitWidth: innerRow.implicitWidth + (capsule ? Constants.size3Xs * 2 : 0)
                    width: implicitWidth
                    height: implicitHeight
                    Layout.preferredHeight: implicitHeight
                    Layout.preferredWidth: implicitWidth
                    Layout.alignment: Qt.AlignVCenter
                    color: capsule ? Theme.bgSecondary : "transparent"
                    radius: DisplayProfileService.gameModeActive ? 0 : height / 2
                    onWantVisibleChanged: root.visRev++
                    Component.onCompleted: root.visRev++

                    RowLayout {
                        id: innerRow

                        anchors.centerIn: parent
                        spacing: Constants.size3Xs

                        Repeater {
                            model: cell.modelData.ids

                            delegate: BarWidgetLoader {
                                required property string modelData

                                widgetType: modelData
                                inCapsule: segment.capsule
                                mainBar: root.mainBar
                                animateTransitions: root.animateTransitions
                                Layout.alignment: Qt.AlignVCenter
                            }

                        }

                    }

                    Behavior on Layout.preferredWidth {
                        enabled: root.animateTransitions

                        NumberAnimation {
                            duration: Constants.animNormal
                            easing.type: Easing.OutCubic
                        }

                    }

                }

            }

        }

    }

}

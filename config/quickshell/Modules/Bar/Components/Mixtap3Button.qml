import QtQuick
import qs.Core
import qs.Core.Components
import qs.Core.Services
import qs.Modules.Bar

BarButton {
    id: root

    property int iconSize: Constants.size2Xl + 4
    property bool enableIntervalAnim: true

    widgetId: "dashboard"
    implicitWidth: mixtap3.implicitWidth
    implicitHeight: mixtap3.implicitHeight
    height: implicitHeight

    AnimatedMixtap3 {
        id: mixtap3

        anchors.centerIn: parent
        iconSize: root.iconSize
        enableIntervalAnim: root.enableIntervalAnim

        Behavior on scale {
            NumberAnimation {
                duration: Constants.animFast
                easing.type: Easing.OutQuad
            }

        }

    }

}

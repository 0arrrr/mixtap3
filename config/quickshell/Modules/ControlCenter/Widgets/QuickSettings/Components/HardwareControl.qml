import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import qs.Core
import qs.Core.Components
import qs.Core.Services

// Tile for the hwcontrol component (RGB & fans). Opens the hardware
// page in QuickSettings; the page itself poll-runs the helper.
QuickSettingsTile {
    id: root

    property bool isVisible: true
    property int fanCount: 0
    property int rgbCount: 0

    readonly property string helper: Quickshell.shellDir + "/Scripts/system/hwcontrol.py"

    isActive: false
    icon: "fan"
    label: "Fans & RGB"
    subtitle: {
        if (fanCount === 0 && rgbCount === 0)
            return "No hardware detected";

        let parts = [];
        if (fanCount > 0)
            parts.push(fanCount + (fanCount === 1 ? " fan" : " fans"));

        if (rgbCount > 0)
            parts.push(rgbCount + (rgbCount === 1 ? " RGB device" : " RGB devices"));

        return parts.join(" • ");
    }
    onClicked: root.menuClicked()

    Timer {
        id: updateTimer

        interval: 5000
        running: root.isVisible
        repeat: true
        triggeredOnStart: true
        onTriggered: {
            if (!statusProcess.running)
                statusProcess.running = true;

        }
    }

    Process {
        id: statusProcess

        command: [root.helper, "status"]
        stdout: SplitParser {
            onRead: (data) => {
                if (!data)
                    return ;

                try {
                    let parsed = JSON.parse(data.trim());
                    root.fanCount = (parsed.fans || []).length;
                    root.rgbCount = ((parsed.rgb || {}).devices || []).length;
                } catch (e) {
                }
            }
        }

    }

}

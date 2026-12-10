import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import qs.Core
import qs.Core.Components
import qs.Core.Services
import qs.Core.Utils
import qs.Modules.Settings.Components

AppContainer {
    id: barSettingsRoot

    AppGroup {
        title: "Bar Style"
        icon: "bar"

        SettingSegmented {
            label: "Style"
            description: "Choose between Convex or Island"
            model: [
                {
                    "text": "Convex",
                    "value": "convex"
                },
                {
                    "text": "Island",
                    "value": "island"
                }
            ]
            currentValue: SettingsService.barStyle
            onActivated: value => {
                SettingsService.barStyle = value;
            }
        }

        SettingSegmented {
            label: "Position"
            description: "Place the bar at the top or bottom of the screen"
            model: [
                {
                    "text": "Top",
                    "value": "top"
                },
                {
                    "text": "Bottom",
                    "value": "bottom"
                }
            ]
            currentValue: SettingsService.barPosition
            onActivated: value => {
                SettingsService.barPosition = value;
            }
        }
    }

    AppGroup {
        title: "Bar Layout"
        icon: "layout-filled"
        visible: SettingsService.barStyle === "convex" || SettingsService.barStyle === "island"

        SettingRowTemplate {
            label: "Widgets"
            description: "Drag widgets between zones. This is your bar, left to right."

            ThemedButton {
                text: "Reset"
                onClicked: layoutEditor.reset()
            }
        }

        BarLayoutEditor {
            id: layoutEditor

            Layout.fillWidth: true
            enabled: !(SettingsService.barIslandMode && SettingsService.islandSinglePill)
            opacity: enabled ? 1 : 0.5
        }

        ThemedText {
            visible: !layoutEditor.enabled
            text: "Turn off Single Island to arrange widgets"
            customSize: Constants.sizeXs + 3
            color: Theme.muted
        }
    }

    AppGroup {
        title: "Island Bar"
        icon: "widgets"
        visible: SettingsService.barIslandMode

        SettingToggle {
            label: "Single Island"
            description: "Show only the center pill with the star, clock and music cava. The widget layout is ignored."
            bindTarget: SettingsService
            bindProperty: "islandSinglePill"
        }
    }

    AppGroup {
        title: "Clock Format"
        icon: "clock"

        SettingToggle {
            label: "24-Hour Time"
            description: "Use 24-hour time format instead of 12-hour AM/PM"
            bindTarget: SettingsService
            bindProperty: "clock24h"
        }

        SettingToggle {
            label: "Show Seconds"
            description: "Display seconds on the main clock"
            bindTarget: SettingsService
            bindProperty: "clockSeconds"
        }

        SettingToggle {
            label: "Show Date"
            description: "Display the current date next to the clock"
            bindTarget: SettingsService
            bindProperty: "clockShowDate"
        }
    }

    AppGroup {
        title: "Workspaces"
        icon: "slider"

        SettingSpinBox {
            label: "Number of Workspaces"
            description: "Set the total number of workspaces shown on the bar"
            value: SettingsService.numberOfWorkspaces
            from: 1
            to: 20
            stepSize: 1
            decimals: 0
            suffix: ""
            onMoved: val => {
                SettingsService.numberOfWorkspaces = val;
            }
        }
    }
}

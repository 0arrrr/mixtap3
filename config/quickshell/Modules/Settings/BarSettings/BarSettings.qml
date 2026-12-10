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
            model: [{
                "text": "Convex",
                "value": "convex"
            }, {
                "text": "Island",
                "value": "island"
            }]
            currentValue: SettingsService.barStyle
            onActivated: (value) => {
                SettingsService.barStyle = value;
            }
        }

    }

    // ISLAND MODE WIDGETS
    AppGroup {
        title: "Island Bar Widgets"
        icon: "widgets"
        visible: SettingsService.barIslandMode

        SettingToggle {
            label: "Single Island"
            description: "Show only the center pill with the star, clock and music cava. Workspaces and tray are hidden."
            bindTarget: SettingsService
            bindProperty: "islandSinglePill"
        }

        // Right circular island: one toggle per module in the catalog, then the
        // order of the enabled ones. At least one module always stays enabled.
        Repeater {
            model: SettingsService.islandRightModuleCatalog

            SettingToggle {
                id: moduleToggle

                required property var modelData
                readonly property bool moduleOn: SettingsService.islandRightModules.indexOf(modelData.id) !== -1

                label: "Right Island: " + modelData.label
                description: modelData.description
                visible: !SettingsService.islandSinglePill
                enabled: !(moduleOn && SettingsService.islandRightModules.length <= 1)
                onToggled: (value) => {
                    SettingsService.setIslandRightModuleEnabled(modelData.id, value);
                }

                // Keep following the setting after the user has clicked the switch.
                Binding {
                    target: moduleToggle
                    property: "checked"
                    value: moduleToggle.moduleOn
                }
            }

        }

        Repeater {
            model: SettingsService.islandRightModules

            SettingRowTemplate {
                required property string modelData
                required property int index

                label: "Right Island Order: " + (SettingsService.islandRightModuleInfo(modelData) ? SettingsService.islandRightModuleInfo(modelData).label : modelData)
                description: "Position " + (index + 1) + " of " + SettingsService.islandRightModules.length
                visible: !SettingsService.islandSinglePill && SettingsService.islandRightModules.length > 1

                RowLayout {
                    spacing: Constants.sizeXs

                    SvgIconButton {
                        icon: "chevron-left"
                        disabled: index === 0
                        onClicked: SettingsService.moveIslandRightModule(modelData, -1)
                    }

                    SvgIconButton {
                        icon: "chevron-right"
                        disabled: index === SettingsService.islandRightModules.length - 1
                        onClicked: SettingsService.moveIslandRightModule(modelData, 1)
                    }

                }

            }

        }

        SettingToggle {
            label: "Show Workspaces"
            description: "Display interactive workspace indicators in the left island"
            visible: !SettingsService.islandSinglePill
            bindTarget: SettingsService
            bindProperty: "islandShowWorkspaces"
        }

        SettingToggle {
            label: "Show System Tray"
            description: "Display system tray icons in the right island"
            visible: !SettingsService.islandSinglePill
            bindTarget: SettingsService
            bindProperty: "islandShowTray"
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
            onMoved: (val) => {
                SettingsService.numberOfWorkspaces = val;
            }
        }

    }

}

import QtQuick
import qs.Core.Components
import qs.Core.Services
import qs.Modules.Clipboard
import qs.Modules.KeybindsCheatSheet
import qs.Modules.Launcher
import qs.Modules.LockScreen
import qs.Modules.PackageManager
import qs.Modules.PackageManager.Components
import qs.Modules.Pomodoro
import qs.Modules.Settings
import qs.Modules.SmartHome
import qs.Modules.Ideas
import qs.Modules.WallpaperSelector

Item {
    id: root

    required property NotificationService notificationService

    // Bar & media sockets
    WidgetLoader {
        widgetId: "dashboard"
    }

    WidgetLoader {
        widgetId: "controlCenter"
    }

    WidgetLoader {
        widgetId: "notificationsCenter"
    }

    WidgetLoader {
        widgetId: "music"
    }

    WidgetLoader {
        widgetId: "calendar"
    }

    WidgetLoader {
        widgetId: "systemUsage"
    }

    // Application & drawer widgets
    WidgetLoader {
        widgetId: "launcher"

        sourceComponent: Component {
            Launcher {
            }

        }

    }

    WidgetLoader {
        widgetId: "clipboard"

        sourceComponent: Component {
            Clipboard {
            }

        }

    }

    WidgetLoader {
        widgetId: "wallpaper"

        sourceComponent: Component {
            WallpaperSelector {
            }

        }

    }

    WidgetLoader {
        widgetId: "screenshot"
    }

    WidgetLoader {
        widgetId: "powerMenu"
    }

    // Standalone application windows
    WidgetLoader {
        widgetId: "mixtap3_keybinds"
        exclusive: false

        sourceComponent: Component {
            KeybindsCheatSheet {
            }

        }

    }

    WidgetLoader {
        widgetId: "mixtap3_settings"
        exclusive: false

        sourceComponent: Component {
            Settings {
            }

        }

    }

    WidgetLoader {
        id: packageManagerLoader

        widgetId: "packagemanager"
        exclusive: false

        PackageInstallSession {
            id: packageInstallSession

            windowOpen: packageManagerLoader.item ? packageManagerLoader.item.isOpen : false
            inForeground: packageManagerLoader.item ? packageManagerLoader.item.inForeground : false
            onBackgroundResult: (outcome) => {
                const detail = outcome.status.replace(/\.$/, "") === outcome.title ? "" : outcome.status;
                root.notificationService.notify(outcome.title, detail, "box", "Package Manager", undefined, () => {
                    packageInstallSession.viewedResult = outcome;
                    packageInstallSession.showConsole = true;
                    AppState.openWidget("packagemanager");
                    if (packageManagerLoader.item)
                        packageManagerLoader.item.activateWindow();

                });
            }
        }

        sourceComponent: Component {
            PackageManager {
                installSession: packageInstallSession
            }

        }

    }

    WidgetLoader {
        widgetId: "pomodoro"
        exclusive: false

        sourceComponent: Component {
            Pomodoro {
            }

        }

    }

    WidgetLoader {
        widgetId: "smarthome"
        exclusive: false
        enabled: ComponentService.isOptInEnabled("tuya")

        sourceComponent: Component {
            SmartHome {
            }

        }

    }

    WidgetLoader {
        widgetId: "ideas"
        exclusive: false
        enabled: ComponentService.isOptInEnabled("ideas")

        sourceComponent: Component {
            Ideas {
            }

        }

    }

    LockScreen {
        id: lockScreen
    }

}

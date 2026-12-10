import QtQuick

// Launcher quick commands: applications shipped with Mixtap3 that are opened
// through AppState instead of their .desktop entry. They are rendered as plain
// text rows (no icon) and matched by name and keywords.
QtObject {
    id: root

    readonly property var items: [{
        "name": "Settings",
        "subtitle": "Mixtap3",
        "widgetId": "mixtap3_settings",
        "keywords": ["config", "configuration", "settings", "ajustes", "configuracion", "preferences"]
    }, {
        "name": "Keybinds",
        "subtitle": "Mixtap3",
        "widgetId": "mixtap3_keybinds",
        "keywords": ["keybinds", "keybindings", "shortcuts", "atajos", "teclas"]
    }, {
        "name": "Package Manager",
        "subtitle": "Mixtap3",
        "widgetId": "packagemanager",
        "keywords": ["package", "packages", "paquetes", "pacman", "yay", "install", "instalar"]
    }, {
        "name": "Pomodoro",
        "subtitle": "Mixtap3",
        "widgetId": "pomodoro",
        "keywords": ["pomodoro", "timer", "temporizador", "focus", "enfoque"]
    }, {
        "name": "Ideas",
        "subtitle": "Mixtap3",
        "widgetId": "ideas",
        "component": "ideas",
        "keywords": ["ideas", "kanban", "board", "tablero", "plan", "agent", "agente"]
    }]
}

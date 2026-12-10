import QtQuick
import qs.Core.Services
pragma Singleton

// Every widget that can be placed on a bar, which bar styles and zones accept
// it, and the helpers that keep a saved layout valid. The layouts themselves
// live in SettingsService.barLayouts.
QtObject {
    id: root

    readonly property var zones: ["left", "center", "right"]
    readonly property var styles: ["convex", "island"]
    // Old and alternative ids that map to a catalog id.
    readonly property var aliases: ({
        "auto": "mediaOrControl",
        "music": "media",
        "control_center": "controlCenter"
    })
    // id, label, description, icon (assets/<icon>.svg), the widgets it opens,
    // the zones per bar style, whether it sits inside the convex status
    // capsule, the component that gates it ("" for none) and the ids it cannot
    // share a bar with.
    readonly property var widgets: [{
        "id": "logo",
        "label": "Mixtap3 menu",
        "description": "Opens the dashboard",
        "icon": "sparkles",
        "opens": ["dashboard"],
        "styles": {
            "convex": ["left", "center", "right"],
            "island": ["left", "center", "right"]
        },
        "capsule": false,
        "component": "",
        "conflicts": []
    }, {
        "id": "workspaces",
        "label": "Workspaces",
        "description": "Workspace switcher",
        "icon": "apps",
        "opens": [],
        "styles": {
            "convex": ["left", "center", "right"],
            "island": ["left", "center", "right"]
        },
        "capsule": false,
        "component": "",
        "conflicts": []
    }, {
        "id": "clock",
        "label": "Clock",
        "description": "Time and date, opens the calendar",
        "icon": "clock",
        "opens": ["calendar"],
        "styles": {
            "convex": ["left", "center", "right"],
            "island": ["left", "center", "right"]
        },
        "capsule": false,
        "component": "",
        "conflicts": []
    }, {
        "id": "media",
        "label": "Media",
        "description": "Now playing, opens the music player",
        "icon": "music",
        "opens": ["music"],
        "styles": {
            "convex": ["left", "center", "right"],
            "island": ["left", "center", "right"]
        },
        "capsule": false,
        "component": "",
        "conflicts": []
    }, {
        "id": "mediaOrControl",
        "label": "Music or Control Center",
        "description": "Album art while media plays, the control center icon otherwise",
        "icon": "tune",
        "opens": ["music", "controlCenter"],
        "styles": {
            "convex": [],
            "island": ["left", "center", "right"]
        },
        "capsule": false,
        "component": "",
        "conflicts": ["media", "controlCenter"]
    }, {
        "id": "controlCenter",
        "label": "Control Center",
        "description": "Quick settings, opens the control center",
        "icon": "tune",
        "opens": ["controlCenter"],
        "styles": {
            "convex": ["left", "center", "right"],
            "island": ["left", "center", "right"]
        },
        "capsule": true,
        "component": "",
        "conflicts": []
    }, {
        "id": "notifications",
        "label": "Notifications",
        "description": "Notification center",
        "icon": "bell",
        "opens": ["notificationsCenter"],
        "styles": {
            "convex": ["left", "center", "right"],
            "island": []
        },
        "capsule": true,
        "component": "",
        "conflicts": []
    }, {
        "id": "tray",
        "label": "System tray",
        "description": "Tray icons of running apps",
        "icon": "box",
        "opens": ["systemTray_*"],
        "styles": {
            "convex": ["left", "center", "right"],
            "island": ["left", "center", "right"]
        },
        "capsule": true,
        "component": "",
        "conflicts": []
    }, {
        "id": "recording",
        "label": "Recording indicator",
        "description": "Only visible while the screen is being recorded",
        "icon": "record-icon",
        "opens": [],
        "styles": {
            "convex": ["left", "center", "right"],
            "island": []
        },
        "capsule": false,
        "component": "",
        "conflicts": []
    }, {
        "id": "power",
        "label": "Power",
        "description": "Opens the power menu",
        "icon": "power",
        "opens": ["powerMenu"],
        "styles": {
            "convex": ["left", "center", "right"],
            "island": []
        },
        "capsule": false,
        "component": "",
        "conflicts": []
    }]

    // Fresh copies, so callers can edit what they get.
    function defaults(style) {
        if (style === "island")
            return {
                "left": ["logo"],
                "center": ["clock"],
                "right": ["mediaOrControl"]
            };

        return {
            "left": ["logo", "workspaces"],
            "center": ["clock", "media"],
            "right": ["recording", "controlCenter", "notifications", "tray", "power"]
        };
    }

    function canonical(id) {
        let key = String(id);
        if (aliases.hasOwnProperty(key))
            return aliases[key];

        return key;
    }

    function info(id) {
        let key = canonical(id);
        for (let i = 0; i < widgets.length; i++) {
            if (widgets[i].id === key)
                return widgets[i];

        }
        return null;
    }

    function allowedZones(style, id) {
        let entry = info(id);
        if (entry === null || !entry.styles || !entry.styles[style])
            return [];

        return entry.styles[style];
    }

    function isAllowed(style, id, zone) {
        return allowedZones(style, id).indexOf(zone) !== -1;
    }

    function isAvailable(id) {
        let entry = info(id);
        if (entry === null)
            return false;

        return !entry.component || ComponentService.isEnabled(entry.component);
    }

    // Catalog entries a bar style supports, in catalog order.
    function widgetsFor(style) {
        return widgets.filter((entry) => {
            return allowedZones(style, entry.id).length > 0;
        });
    }

    function zoneOf(layout, id) {
        if (!layout)
            return "";

        let key = canonical(id);
        for (let i = 0; i < zones.length; i++) {
            let list = layout[zones[i]];
            if (Array.isArray(list) && list.indexOf(key) !== -1)
                return zones[i];

        }
        return "";
    }

    // Supported ids that sit in no zone of the layout.
    function hiddenIds(style, layout) {
        return widgetsFor(style).map((entry) => {
            return entry.id;
        }).filter((id) => {
            return zoneOf(layout, id) === "";
        });
    }

    // Cleans a raw layout: ids are mapped through the aliases, unknown ids,
    // ids a zone does not accept and duplicates (first wins) are dropped.
    // Disabled components are kept on purpose, because ComponentService loads
    // asynchronously; renderers filter with visibleZone instead.
    function normalizeZones(style, raw) {
        let out = {
            "left": [],
            "center": [],
            "right": []
        };
        let seen = {};
        let src = raw && typeof raw === "object" ? raw : {};
        for (let z = 0; z < zones.length; z++) {
            let zone = zones[z];
            let list = Array.isArray(src[zone]) ? src[zone] : [];
            for (let i = 0; i < list.length; i++) {
                let id = canonical(list[i]);
                if (info(id) === null || !isAllowed(style, id, zone) || seen[id])
                    continue;

                seen[id] = true;
                out[zone].push(id);
            }
        }
        if (seen["mediaOrControl"] && (seen["media"] || seen["controlCenter"])) {
            for (let z = 0; z < zones.length; z++) {
                out[zones[z]] = out[zones[z]].filter((id) => {
                    return id !== "mediaOrControl";
                });
            }
        }
        return out;
    }

    // The island layout of versions that had islandRightModules,
    // islandRightMode, islandShowTray and islandShowWorkspaces.
    function legacyIslandLayout(prefs) {
        let p = prefs || {};
        let right = [];
        if (Array.isArray(p.islandRightModules) && p.islandRightModules.length > 0) {
            right = p.islandRightModules.slice();
        } else if (p.islandRightMode === "music") {
            right = ["music"];
        } else if (p.islandRightMode === "control_center") {
            right = ["controlCenter"];
        } else {
            right = ["auto"];
        }
        right = right.map((id) => {
            return canonical(id);
        });
        if (p.islandShowTray)
            right.push("tray");

        let left = ["logo"];
        if (p.islandShowWorkspaces)
            left.push("workspaces");

        return {
            "left": left,
            "center": ["clock"],
            "right": right
        };
    }

    // Normalized layouts for every style; a style missing from raw falls back
    // to its default (island: the layout migrated from the old settings).
    function normalizeAll(raw, prefs) {
        let out = {};
        for (let i = 0; i < styles.length; i++) {
            let style = styles[i];
            if (raw && typeof raw === "object" && raw[style] && typeof raw[style] === "object")
                out[style] = normalizeZones(style, raw[style]);
            else if (style === "island")
                out[style] = normalizeZones(style, legacyIslandLayout(prefs));
            else
                out[style] = normalizeZones(style, defaults(style));
        }
        return out;
    }

    // What a renderer shows: the saved zone minus widgets that are not allowed
    // there or whose component is disabled.
    function visibleZone(style, zone) {
        return SettingsService.barZone(style, zone).filter((id) => {
            return isAllowed(style, id, zone) && isAvailable(id);
        });
    }

}

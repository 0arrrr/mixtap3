import QtQuick
import Quickshell
import Quickshell.Io
import qs.Core
import qs.Core.Services

// The components that are disabled are listed in the preferences file, one
// id per line. A component is enabled unless it is listed there, which is
// the same rule the installer and the theme appliers use. Opt-in components
// are the opposite: they are enabled only by a `+id` line.
pragma Singleton

Item {
    id: componentService

    property var disabledComponents: []
    property var optInComponents: []
    property bool loaded: false

    // Read the preferences again, so a change made with
    // `mixtap3 components` is picked up.
    function refresh() {
        loadProc.running = false;
        loadProc.running = true;
    }

    function isEnabled(componentId) {
        return disabledComponents.indexOf(componentId) === -1;
    }

    function isOptInEnabled(componentId) {
        return optInComponents.indexOf(componentId) !== -1;
    }

    // `mixtap3 components` rewrites the file, so changes apply without a
    // shell restart. Only the change signal is used; the content is read by
    // loadProc.
    FileView {
        path: Quickshell.env("HOME") + "/.config/mixtap3/preferences.conf"
        watchChanges: true
        onFileChanged: componentService.refresh()
    }

    Process {
        id: loadProc

        command: ["sh", "-c", "cat \"$HOME/.config/mixtap3/preferences.conf\" 2>/dev/null"]
        onExited: {
            let ids = [];
            let optIn = [];
            let lines = (loadOut.text || "").split("\n");
            for (let i = 0; i < lines.length; i++) {
                let id = lines[i].trim();
                if (id === "" || id.startsWith("#"))
                    continue;

                if (id.startsWith("+"))
                    optIn.push(id.substring(1).trim());
                else
                    ids.push(id);
            }
            componentService.disabledComponents = ids;
            componentService.optInComponents = optIn;
            componentService.loaded = true;
        }

        stdout: StdioCollector {
            id: loadOut
        }

    }

    Component.onCompleted: refresh();
}

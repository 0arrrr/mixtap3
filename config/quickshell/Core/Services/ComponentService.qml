import QtQuick
import Quickshell
import Quickshell.Io
import qs.Core
import qs.Core.Services

// The components that are disabled are listed in the preferences file, one
// id per line. A component is enabled unless it is listed there, which is
// the same rule the installer and the theme appliers use. Opt-in
// components (core column "opt" in the manifest) are the exception: they
// stay off until a `+id` line turns them on.
pragma Singleton

Item {
    id: componentService

    property var disabledComponents: []
    property var optedInComponents: []
    property var optInComponents: []
    property bool loaded: false

    // Read the preferences again, so a change made with
    // `mixtap3 components` is picked up.
    function refresh() {
        loadProc.running = false;
        loadProc.running = true;
        manifestProc.running = false;
        manifestProc.running = true;
    }

    function isEnabled(componentId) {
        if (optInComponents.indexOf(componentId) !== -1)
            return optedInComponents.indexOf(componentId) !== -1;

        return disabledComponents.indexOf(componentId) === -1;
    }

    function isOptInEnabled(componentId) {
        return optedInComponents.indexOf(componentId) !== -1;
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
            let optedIn = [];
            let lines = (loadOut.text || "").split("\n");
            for (let i = 0; i < lines.length; i++) {
                let id = lines[i].trim();
                if (id === "" || id.startsWith("#"))
                    continue;

                if (id.startsWith("+"))
                    optedIn.push(id.substring(1).trim());
                else
                    ids.push(id);
            }
            componentService.disabledComponents = ids;
            componentService.optedInComponents = optedIn;
            componentService.loaded = true;
        }

        stdout: StdioCollector {
            id: loadOut
        }

    }

    Process {
        id: manifestProc

        command: ["sh", "-c", "cat \"$HOME/.config/quickshell/components.tsv\" 2>/dev/null"]
        stdout: SplitParser {
            onRead: (data) => {
                let optIns = [];
                if (data) {
                    let lines = data.split("\n");
                    for (let i = 0; i < lines.length; i++) {
                        let cols = lines[i].split("\t");
                        if (cols.length >= 4 && cols[3].trim() === "opt")
                            optIns.push(cols[0].trim());
                    }
                }
                componentService.optInComponents = optIns;
            }
        }
    }

    Component.onCompleted: refresh();
}

import QtQuick
import QtQuick.Layouts
import qs.Core
import qs.Core.Components
import qs.Core.Services
import qs.Modules.Bar.Components

// One widget of an island pill, picked by its id from the bar layout.
Loader {
    id: root

    required property string widgetId
    required property QtObject islandBar
    // Lets a pill block clicks while it shows a notification or an OSD.
    property bool interactive: true
    // Music module: artwork 20 + gap 8 + visualizer 14 (4 bars + 3 gaps) while playing.
    readonly property real artSize: Constants.sizeXl
    readonly property real artGap: Constants.sizeXs
    readonly property real cavaWidth: Constants.sizeSm + Constants.size3Xs
    readonly property real playingMediaW: artSize + artGap + cavaWidth
    readonly property bool shouldShow: (item && item.shouldShow !== undefined) ? item.shouldShow : true

    Layout.alignment: Qt.AlignVCenter
    visible: shouldShow && implicitWidth > 0.5
    sourceComponent: {
        switch (widgetId) {
        case "logo":
            return logoComponent;
        case "workspaces":
            return workspacesComponent;
        case "clock":
            return clockComponent;
        case "media":
        case "controlCenter":
        case "mediaOrControl":
            return moduleComponent;
        case "tray":
            return trayComponent;
        }
        return null;
    }

    Component {
        id: logoComponent

        Item {
            implicitWidth: root.islandBar.idleGlyph
            implicitHeight: root.islandBar.idleGlyph

            AnimatedMixtap3 {
                anchors.centerIn: parent
                iconSize: root.islandBar.idleGlyph
            }

            MouseArea {
                anchors.fill: parent
                cursorShape: Qt.PointingHandCursor
                enabled: !root.islandBar.isOpen
                onClicked: AppState.toggleWidget("dashboard")
            }

        }

    }

    Component {
        id: workspacesComponent

        Workspaces {
            compact: true
            bgColor: "transparent"
            containerPadding: 0
            dotSpacing: root.islandBar.idleSpacing
        }

    }

    Component {
        id: clockComponent

        IslandClock {
            clickable: !root.islandBar.isOpen && root.interactive
        }

    }

    Component {
        id: moduleComponent

        IslandRightModule {
            moduleId: {
                if (root.widgetId === "media")
                    return "music";

                if (root.widgetId === "controlCenter")
                    return "controlCenter";

                return root.islandBar.hasPlayingMedia ? "music" : "controlCenter";
            }
            artSize: root.artSize
            implicitWidth: (moduleId === "music" && MprisService.isPlaying) ? root.playingMediaW : root.artSize
            implicitHeight: root.islandBar.idleHeight
            clickable: !root.islandBar.isOpen
        }

    }

    Component {
        id: trayComponent

        SystemTrayGroup {
            compact: true
            hasBackground: false
            maxWidth: 88
            itemSize: Constants.sizeSm
            iconSize: Constants.sizeSm
            hitPadding: Constants.size3Xs
            itemSpacing: root.islandBar.idleSpacing
            sideMargin: 0
        }

    }

}

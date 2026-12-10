import QtQuick
import QtQuick.Layouts
import qs.Core
import qs.Core.Components

Card {
    id: root

    property var idea: ({
    })
    property string agentLabel: ""
    readonly property bool running: !!idea.running

    signal opened()

    Layout.fillWidth: true
    contentPadding: Constants.sizeMd
    backgroundColor: cardMouse.containsMouse ? Theme.bgSecondary : Theme.bgTertiary
    borderColor: running ? Theme.accent : Theme.border

    ColumnLayout {
        anchors.left: parent.left
        anchors.right: parent.right
        spacing: Constants.size2Xs

        ThemedText {
            text: root.idea.title || ""
            font.weight: Font.Bold
            wrapMode: Text.WordWrap
            maximumLineCount: 2
            elide: Text.ElideRight
            Layout.fillWidth: true
        }

        ThemedText {
            text: root.agentLabel
            visible: text !== ""
            customSize: Constants.sizeXs + 2
            color: Theme.accent
            elide: Text.ElideRight
            Layout.fillWidth: true
        }

        ThemedText {
            text: root.idea.workdir || "(private scratch folder)"
            customSize: Constants.sizeXs + 1
            color: Theme.muted
            elide: Text.ElideLeft
            Layout.fillWidth: true
        }

        RowLayout {
            visible: root.running
            spacing: Constants.sizeXs

            SvgIcon {
                icon: "refresh"
                flat: true
                iconSize: Constants.sizeMd
                iconColor: Theme.accent

                RotationAnimator on rotation {
                    from: 0
                    to: 360
                    duration: 1200
                    loops: Animation.Infinite
                    running: root.running && Constants.durationFactor > 0
                }

            }

            ThemedText {
                text: (root.idea.running || "") + "..."
                customSize: Constants.sizeXs + 2
                color: Theme.accent
            }

        }

        RowLayout {
            visible: !root.running && (root.idea.error || "") !== ""
            spacing: Constants.sizeXs

            SvgIcon {
                icon: "warning"
                flat: true
                iconSize: Constants.sizeMd
                iconColor: Theme.accentComplementary
            }

            ThemedText {
                text: root.idea.error || ""
                customSize: Constants.sizeXs + 1
                color: Theme.accentComplementary
                elide: Text.ElideRight
                maximumLineCount: 1
                Layout.fillWidth: true
            }

        }

    }

    MouseArea {
        id: cardMouse

        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: root.opened()
    }

}

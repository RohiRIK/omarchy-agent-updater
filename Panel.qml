// rohirik.agent-updater -- keep AI coding agents current and manage the default agent.
//
// Supports mise, hermes (git), openclaw (system), agy, and Omarchy default agent.
// Left-click: open panel · Right-click: check now · Middle-click: update all

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Ui

Panel {
  id: root

  moduleName: "rohirik.agent-updater"
  ipcTarget: "rohirik.agent-updater"

  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight
  visible: !root.hideWhenCurrent || root.outdatedCount > 0 || root.updating || root.opened

  readonly property string backendScript: Qt.resolvedUrl("backend.py").toString().replace("file://", "")

  // ---- settings -----------------------------------------------------------
  readonly property int checkIntervalSec: Math.max(300, Number(setting("checkIntervalSec", 3600)))
  readonly property bool autoUpdate: setting("autoUpdate", false) === true
  readonly property bool autoPrune: setting("autoPrune", false) === true
  readonly property bool notifyEnabled: setting("notify", true) !== false
  readonly property bool hideWhenCurrent: setting("hideWhenCurrent", false) === true

  // ---- data ---------------------------------------------------------------
  property var agents: []
  property string defaultAgent: ""
  property int outdatedCount: 0
  property int checkedAt: 0
  property var lastRun: null
  property string error: ""
  property bool checking: false
  property string updatingTarget: ""          // "" idle, "*" all, else agent name
  readonly property bool updating: root.updatingTarget !== ""
  property string statusMessage: ""
  property string lastNotifiedKey: ""
  readonly property int oldVersionCount: {
    var n = 0
    for (var i = 0; i < root.agents.length; i++)
      n += Math.max(0, (root.agents[i].installedCount || 1) - 1)
    return n
  }

  // ---- theme --------------------------------------------------------------
  readonly property color foreground: bar ? bar.foreground : Color.foreground
  readonly property color dim: Qt.darker(root.foreground, 1.55)
  readonly property color accent: Color.accent
  readonly property color urgent: bar ? bar.urgent : Color.urgent
  readonly property string fontFamily: bar ? bar.fontFamily : Style.font.family

  // ---- behaviour ----------------------------------------------------------

  function check(refresh) {
    if (statusProc.running)
      return
    root.checking = true
    var cmd = ["python3", root.backendScript, "status"]
    if (refresh) cmd.push("--refresh")
    statusProc.command = cmd
    statusProc.running = true
  }

  function upgrade(name) {
    if (upgradeProc.running)
      return
    root.updatingTarget = name || "*"
    var cmd = ["python3", root.backendScript, "upgrade"]
    if (root.notifyEnabled) cmd.push("--notify")
    if (root.autoPrune) cmd.push("--prune")
    if (name) cmd.push(name)
    upgradeProc.command = cmd
    upgradeProc.running = true
  }

  function setDefault(name) {
    if (setDefaultProc.running || !name)
      return
    setDefaultProc.command = ["python3", root.backendScript, "set-default", name]
    setDefaultProc.running = true
  }

  function prune() {
    if (pruneProc.running || root.updating)
      return
    root.statusMessage = "Removing old versions…"
    pruneProc.command = ["python3", root.backendScript, "prune"]
    pruneProc.running = true
  }

  function openLog() {
    Quickshell.execDetached(["omarchy-launch-floating-terminal-with-presentation",
      "less", "+G", Quickshell.env("HOME") + "/.local/state/rohirik.agent-updater/last-run.log"])
    root.close()
  }

  function timeAgo(ts) {
    if (!ts) return "never"
    var s = Math.max(0, Math.floor(Date.now() / 1000) - ts)
    if (s < 60) return "just now"
    if (s < 3600) return Math.floor(s / 60) + "m ago"
    if (s < 86400) return Math.floor(s / 3600) + "h ago"
    return Math.floor(s / 86400) + "d ago"
  }

  function maybeNotifyAvailable() {
    if (!root.notifyEnabled || root.autoUpdate || root.outdatedCount === 0)
      return
    var parts = []
    for (var i = 0; i < root.agents.length; i++)
      if (root.agents[i].outdated)
        parts.push((root.agents[i].displayName || root.agents[i].name) + ": " + root.agents[i].latest)
    var key = parts.join(",")
    if (key === root.lastNotifiedKey)
      return
    root.lastNotifiedKey = key
    Quickshell.execDetached(["notify-send", "-a", "Agent Updater", "-i", "system-software-update",
      root.outdatedCount + " AI agent update" + (root.outdatedCount > 1 ? "s" : "") + " available",
      parts.join("\n")])
  }

  onOpenedChanged: if (root.opened) root.check(false)

  // ---- processes ----------------------------------------------------------

  Process {
    id: statusProc
    running: false
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: {
        root.checking = false
        try {
          var data = JSON.parse(text)
          if (data.error) { root.error = String(data.error); return }
          root.error = ""
          root.defaultAgent = String(data.defaultAgent || "")
          root.agents = data.agents || []
          root.outdatedCount = Number(data.outdatedCount || 0)
          root.checkedAt = Number(data.checkedAt || 0)
          root.lastRun = data.lastRun || null
          if (root.outdatedCount > 0 && root.autoUpdate && !root.updating)
            root.upgrade("")
          else
            root.maybeNotifyAvailable()
        } catch (e) {
          root.error = "Could not parse agent status"
        }
      }
    }
  }

  Process {
    id: upgradeProc
    running: false
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: {
        root.updatingTarget = ""
        try {
          var data = JSON.parse(text)
          root.error = data.ok === false && data.error ? String(data.error) : ""
          if (data.upgraded && data.upgraded.length > 0)
            root.statusMessage = "Upgraded " + data.upgraded.map(function (u) { return u.name }).join(", ")
        } catch (e) {
          root.error = "Update finished with unreadable output"
        }
        root.check(false)
      }
    }
  }

  Process {
    id: setDefaultProc
    running: false
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: {
        try {
          var data = JSON.parse(text)
          if (data.ok && data.defaultAgent) {
            root.defaultAgent = data.defaultAgent
            root.statusMessage = "Default agent set to " + (data.displayName || data.defaultAgent)
          }
        } catch (e) {}
        root.check(false)
      }
    }
  }

  Process {
    id: pruneProc
    running: false
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: {
        try {
          var data = JSON.parse(text)
          root.statusMessage = data.ok ? ("Removed " + data.removed + " old version" + (data.removed === 1 ? "" : "s"))
                                       : ("Prune failed: " + (data.error || "unknown error"))
        } catch (e) {
          root.statusMessage = "Prune failed"
        }
        root.check(false)
      }
    }
  }

  Timer {
    interval: root.checkIntervalSec * 1000
    running: true
    repeat: true
    triggeredOnStart: true
    onTriggered: root.check(true)
  }

  // ---- bar button ---------------------------------------------------------

  BarIconButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: root.updating ? "󰦖" : (root.outdatedCount > 0 ? "󰚰" : "󱚣")
    active: root.opened || root.outdatedCount > 0 || root.updating
    tooltipText: root.updating ? "Updating AI agents…"
               : root.outdatedCount > 0 ? root.outdatedCount + " agent update" + (root.outdatedCount > 1 ? "s" : "") + " (Default: " + root.defaultAgent + ")"
               : "AI agents up to date (Default: " + root.defaultAgent + ")"
    onPressed: function (buttonCode) {
      if (buttonCode === Qt.RightButton) root.check(true)
      else if (buttonCode === Qt.MiddleButton) root.upgrade("")
      else root.toggle()
    }
  }

  // ---- panel --------------------------------------------------------------

  KeyboardPanel {
    id: panel
    anchorItem: button
    owner: root
    bar: root.bar
    open: root.opened
    focusTarget: keyCatcher
    contentWidth: panel.fittedContentWidth(Style.space(460))
    contentHeight: panel.fittedContentHeight(layout.implicitHeight, Style.space(640))

    PanelKeyCatcher {
      id: keyCatcher
      anchors.fill: parent
      onCloseRequested: root.close()
      onTabRequested: function (direction) { root.switchPanel(direction) }
      onTextKey: function (t) {
        if (t === "r") root.check(true)
        else if (t === "u") root.upgrade("")
        else if (t === "l") root.openLog()
      }

      ColumnLayout {
        id: layout
        anchors.fill: parent
        spacing: Style.spacing.sm

        // header
        RowLayout {
          Layout.fillWidth: true
          spacing: Style.spacing.sm

          Text {
            text: root.updating ? "󰦖" : (root.outdatedCount > 0 ? "󰚰" : "󱚣")
            color: root.outdatedCount > 0 ? root.accent : root.foreground
            font.family: root.fontFamily
            font.pixelSize: Style.font.display
          }

          ColumnLayout {
            Layout.fillWidth: true
            spacing: 0
            RowLayout {
              spacing: Style.spacing.xs
              Text {
                text: "AI Coding Agents"
                color: root.foreground
                font.family: root.fontFamily
                font.pixelSize: Style.font.body
                font.bold: true
              }
              Rectangle {
                visible: root.defaultAgent !== ""
                radius: Style.cornerRadius
                color: Qt.rgba(root.accent.r, root.accent.g, root.accent.b, 0.15)
                implicitWidth: defBadgeText.implicitWidth + Style.space(8)
                implicitHeight: defBadgeText.implicitHeight + Style.space(2)
                Text {
                  id: defBadgeText
                  anchors.centerIn: parent
                  text: "★ " + root.defaultAgent
                  color: root.accent
                  font.family: root.fontFamily
                  font.pixelSize: Style.font.caption
                  font.bold: true
                }
              }
            }
            Text {
              Layout.fillWidth: true
              elide: Text.ElideRight
              text: (root.updating ? "Updating agents…"
                    : root.checking ? "Checking for updates…"
                    : root.outdatedCount > 0 ? root.outdatedCount + " update" + (root.outdatedCount > 1 ? "s" : "") + " available"
                    : "All installed agents up to date")
                    + " · checked " + root.timeAgo(root.checkedAt)
              color: root.dim
              font.family: root.fontFamily
              font.pixelSize: Style.font.caption
            }
          }

          PanelActionButton {
            iconText: "󰑓"
            tooltipText: "Check now (r)"
            foreground: root.foreground
            fontFamily: root.fontFamily
            enabled: !root.checking && !root.updating
            onClicked: root.check(true)
          }
        }

        // error line
        Text {
          Layout.fillWidth: true
          visible: root.error !== ""
          text: root.error
          color: root.urgent
          wrapMode: Text.WordWrap
          font.family: root.fontFamily
          font.pixelSize: Style.font.bodySmall
        }

        PanelSeparator { Layout.fillWidth: true }

        // agents list
        ListView {
          id: agentListView
          Layout.fillWidth: true
          implicitHeight: Math.min(Style.space(380), contentHeight)
          clip: true
          model: root.agents
          spacing: Style.spacing.xxs
          ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

          delegate: Rectangle {
            id: row
            required property var modelData
            required property int index

            readonly property bool isDef: row.modelData.name === root.defaultAgent
            readonly property bool isOutdated: row.modelData.outdated === true
            readonly property bool busy: root.updatingTarget === "*" ? isOutdated
                                                                      : root.updatingTarget === row.modelData.name

            width: agentListView.width
            implicitHeight: rowContent.implicitHeight + Style.spacing.sm * 2
            radius: Style.cornerRadius
            color: rowMouse.containsMouse ? Color.menu.selectedBackground : "transparent"

            MouseArea {
              id: rowMouse
              anchors.fill: parent
              hoverEnabled: true
              acceptedButtons: Qt.NoButton
            }

            RowLayout {
              id: rowContent
              anchors.left: parent.left
              anchors.right: parent.right
              anchors.verticalCenter: parent.verticalCenter
              anchors.leftMargin: Style.spacing.rowPaddingX
              anchors.rightMargin: Style.spacing.xs
              spacing: Style.spacing.sm

              // status indicator
              Text {
                text: row.isDef ? "★" : (row.isOutdated ? "●" : "✓")
                color: row.isDef ? root.accent : (row.isOutdated ? root.accent : root.dim)
                font.family: root.fontFamily
                font.pixelSize: Style.font.bodySmall
              }

              ColumnLayout {
                Layout.fillWidth: true
                spacing: 0

                RowLayout {
                  spacing: Style.spacing.xs
                  Text {
                    text: row.modelData.displayName || row.modelData.name
                    color: root.foreground
                    font.family: root.fontFamily
                    font.pixelSize: Style.font.body
                    font.bold: row.isDef
                  }

                  // type pill
                  Rectangle {
                    radius: Style.cornerRadius
                    color: Qt.rgba(root.dim.r, root.dim.g, root.dim.b, 0.2)
                    implicitWidth: typeText.implicitWidth + Style.space(6)
                    implicitHeight: typeText.implicitHeight + Style.space(2)
                    Text {
                      id: typeText
                      anchors.centerIn: parent
                      text: row.modelData.type || "mise"
                      color: root.dim
                      font.family: root.fontFamily
                      font.pixelSize: Style.font.caption
                    }
                  }

                  // default badge if default
                  Text {
                    visible: row.isDef
                    text: "(Default Agent)"
                    color: root.accent
                    font.family: root.fontFamily
                    font.pixelSize: Style.font.caption
                  }
                }

                Text {
                  Layout.fillWidth: true
                  elide: Text.ElideRight
                  text: row.busy ? "updating…"
                      : row.isOutdated ? row.modelData.current + "  →  " + row.modelData.latest
                      : row.modelData.current
                  color: row.isOutdated ? root.accent : root.dim
                  font.family: root.fontFamily
                  font.pixelSize: Style.font.caption
                }
              }

              // Set as default agent button
              PanelActionButton {
                visible: !row.isDef
                iconText: "☆"
                tooltipText: "Set " + (row.modelData.displayName || row.modelData.name) + " as Default Agent"
                foreground: root.dim
                hoverColor: root.accent
                fontFamily: root.fontFamily
                onClicked: root.setDefault(row.modelData.name)
              }

              // Release notes link
              PanelActionButton {
                visible: row.modelData.releaseUrl !== ""
                iconText: "󰈙"
                tooltipText: "Release notes / commits"
                foreground: root.foreground
                fontFamily: root.fontFamily
                onClicked: Qt.openUrlExternally(row.modelData.releaseUrl)
              }

              // Upgrade button
              PanelActionButton {
                visible: row.isOutdated
                iconText: row.busy ? "󰦖" : "󰇚"
                tooltipText: "Update " + (row.modelData.displayName || row.modelData.name)
                foreground: root.accent
                fontFamily: root.fontFamily
                enabled: !root.updating
                onClicked: root.upgrade(row.modelData.name)
              }
            }
          }
        }

        PanelSeparator { Layout.fillWidth: true }

        // footer action buttons
        RowLayout {
          Layout.fillWidth: true
          spacing: Style.spacing.sm

          Button {
            text: root.updating ? "Updating…" : (root.outdatedCount > 0 ? "Update all (" + root.outdatedCount + ")" : "All up to date")
            iconText: "󰚰"
            bordered: true
            fontSize: Style.font.caption
            fontFamily: root.fontFamily
            foreground: root.outdatedCount > 0 ? root.accent : root.foreground
            enabled: root.outdatedCount > 0 && !root.updating
            tooltipText: "Update all outdated AI agents (u)"
            onClicked: root.upgrade("")
          }

          Button {
            text: "Clean (" + root.oldVersionCount + ")"
            iconText: "󰃢"
            bordered: true
            fontSize: Style.font.caption
            fontFamily: root.fontFamily
            foreground: root.foreground
            enabled: root.oldVersionCount > 0 && !root.updating && !pruneProc.running
            tooltipText: "Prune old, unused agent versions"
            onClicked: root.prune()
          }

          Item { Layout.fillWidth: true }

          Button {
            text: "Log"
            iconText: "󰦪"
            bordered: true
            fontSize: Style.font.caption
            fontFamily: root.fontFamily
            foreground: root.foreground
            enabled: root.lastRun !== null
            tooltipText: "Show log of the last update run (l)"
            onClicked: root.openLog()
          }
        }

        // status message line
        Text {
          Layout.fillWidth: true
          visible: text !== ""
          text: root.statusMessage !== "" ? root.statusMessage
              : root.lastRun ? ("Last update " + root.timeAgo(root.lastRun.finishedAt) + ": "
                  + (root.lastRun.upgraded && root.lastRun.upgraded.length
                     ? root.lastRun.upgraded.map(function (u) { return u.name + " " + (u.to || "") }).join(", ")
                     : "up to date")
                  + (root.lastRun.failed && root.lastRun.failed.length ? " · " + root.lastRun.failed.length + " failed" : ""))
              : ""
          wrapMode: Text.WordWrap
          color: root.dim
          font.family: root.fontFamily
          font.pixelSize: Style.font.caption
        }

        Text {
          Layout.fillWidth: true
          text: "r check · u update all · l log · click ☆ to set default agent"
          color: root.dim
          font.family: root.fontFamily
          font.pixelSize: Style.font.caption
          horizontalAlignment: Text.AlignHCenter
          wrapMode: Text.WordWrap
        }
      }
    }
  }
}

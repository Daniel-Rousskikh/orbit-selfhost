// SPDX-License-Identifier: GPL-3.0-only
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs as Dialogs

Page {
    id: page
    objectName: qsTr("Files & clipboard")
    property var modelState: personalDevices.view
    property string selectedName: ""
    function joined(name) { return modelState.path ? modelState.path + "/" + name : name }
    function bytes(size) {
        var units = ["B", "KiB", "MiB", "GiB", "TiB"]
        var i = 0
        while (size >= 1024 && i < units.length - 1) { size /= 1024; i++ }
        return (i ? size.toFixed(1) : size) + " " + units[i]
    }
    Component.onCompleted: if (modelState.selected >= 0) personalDevices.refresh()
    Component.onDestruction: personalDevices.pause()
    Dialogs.FileDialog {
        id: saveFile
        objectName: "personalSaveDialog"
        fileMode: Dialogs.FileDialog.SaveFile
        title: qsTr("Save verified download")
        onAccepted: personalDevices.download(page.selectedName, selectedFile, false)
    }
    Dialog {
        id: enrollDialog
        title: qsTr("Enroll a personal device")
        anchors.centerIn: parent
        width: Math.min(parent.width - 32, 470)
        modal: true
        standardButtons: Dialog.Ok | Dialog.Cancel
        onOpened: setup.forceActiveFocus()
        onAccepted: personalDevices.enroll(setup.text)
        onClosed: setup.clear()
        ColumnLayout {
            width: parent.width
            Label { Layout.fillWidth: true; wrapMode: Text.Wrap; text: qsTr("Paste the private setup URI issued on your own personal host. Streaming and file permissions are approved separately.") }
            TextField { id: setup; objectName: "personalSetup"; Layout.fillWidth: true; echoMode: TextInput.Password; placeholderText: "orbit-personal://…"; selectByMouse: true; onAccepted: enrollDialog.accept() }
        }
    }
    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Math.min(26, page.width / 25)
        spacing: 9
        RowLayout {
            Layout.fillWidth: true
            ComboBox {
                id: hosts; objectName: "personalHosts"; Layout.fillWidth: true
                model: modelState.devices
                currentIndex: modelState.selected
                displayText: currentIndex >= 0 ? currentText : qsTr("No personal devices enrolled")
                enabled: !modelState.busy && count > 0
                onActivated: index => personalDevices.selectDevice(index)
            }
            Button { objectName: "personalEnroll"; text: qsTr("Add device"); enabled: !modelState.busy; onClicked: enrollDialog.open() }
            Button { text: qsTr("Forget"); enabled: !modelState.busy && modelState.selected >= 0; onClicked: personalDevices.forget() }
        }
        RowLayout {
            Layout.fillWidth: true
            Label { text: qsTr("Clipboard"); font.bold: true; Layout.rightMargin: 8 }
            Button { objectName: "personalSend"; text: qsTr("Send clipboard"); enabled: modelState.online && !modelState.busy && modelState.grants.indexOf("clipboard") >= 0; onClicked: personalDevices.sendClipboard() }
            Button { objectName: "personalCopy"; text: qsTr("Copy on this device"); enabled: modelState.online && !modelState.busy && modelState.grants.indexOf("clipboard") >= 0; onClicked: personalDevices.copyClipboard() }
            Item { Layout.fillWidth: true }
        }
        RowLayout {
            Layout.fillWidth: true
            Label { text: qsTr("Files"); font.bold: true; Layout.rightMargin: 8 }
            ComboBox {
                id: folders; objectName: "personalRoots"; Layout.fillWidth: true
                model: modelState.roots; textRole: "name"
                currentIndex: modelState.roots.findIndex(r => r.id === modelState.root)
                displayText: currentIndex >= 0 ? currentText : qsTr("Select an approved folder")
                enabled: !modelState.busy && modelState.online && count > 0
                onActivated: index => personalDevices.browse(modelState.roots[index].id, "")
            }
            Button { text: qsTr("Up"); enabled: !modelState.busy && modelState.online && modelState.path.length > 0
                onClicked: personalDevices.browse(modelState.root, modelState.path.split("/").slice(0,-1).join("/")) }
            Button { objectName: "personalRefresh"; text: qsTr("Refresh"); enabled: !modelState.busy && modelState.selected >= 0
                onClicked: modelState.online && modelState.root ? personalDevices.browse(modelState.root, modelState.path) : personalDevices.refresh() }
        }
        Label { visible: modelState.root.length > 0; Layout.fillWidth: true; textFormat: Text.PlainText; text: "/" + modelState.path; elide: Text.ElideMiddle }
        RowLayout { Layout.fillWidth: true; visible: modelState.root.length > 0
            Label { text: qsTr("Name"); Layout.fillWidth: true; opacity: 0.65 }
            Label { text: qsTr("Type"); Layout.preferredWidth: 75; opacity: 0.65 }
            Label { text: qsTr("Size"); Layout.preferredWidth: 90; opacity: 0.65 }
        }
        ListView {
            id: listing; objectName: "personalFiles"; Layout.fillWidth: true; Layout.fillHeight: true
            model: modelState.entries; clip: true; currentIndex: -1; enabled: modelState.online && !modelState.busy
            ScrollBar.vertical: ScrollBar {}
            delegate: ItemDelegate {
                required property var modelData
                required property int index
                objectName: "personalItem_" + modelData.name
                width: listing.width; highlighted: listing.currentIndex === index
                contentItem: RowLayout {
                    Label { Layout.fillWidth: true; elide: Text.ElideRight; textFormat: Text.PlainText; text: modelData.name }
                    Label { Layout.preferredWidth: 75; textFormat: Text.PlainText; elide: Text.ElideRight; text: modelData.type === 'directory' ? qsTr("Folder") : (modelData.name.lastIndexOf('.') > 0 ? modelData.name.split('.').pop().toUpperCase() : qsTr("File")) }
                    Label { Layout.preferredWidth: 83; text: modelData.type === 'file' ? page.bytes(modelData.size) : "—" }
                }
                onClicked: {
                    if (modelData.type === "directory") personalDevices.browse(modelState.root,page.joined(modelData.name))
                    else listing.currentIndex = index
                }
            }
            Label { anchors.centerIn: parent; visible: !modelState.busy && !listing.count && modelState.root.length > 0; text: qsTr("This folder is empty.") }
        }
        RowLayout {
            Layout.fillWidth: true
            property var item: listing.currentIndex >= 0 ? modelState.entries[listing.currentIndex] : null
            id: actions
            Button { objectName: "personalDownload"; text: qsTr("Download…"); enabled: modelState.online && !modelState.busy && !!actions.item && actions.item.type === "file"
                onClicked: { page.selectedName = actions.item.name; saveFile.currentFile = personalDevices.suggestedFile(page.selectedName); saveFile.open() } }
            Button { objectName: "personalOpen"; text: qsTr("Open locally"); enabled: modelState.online && !modelState.busy && !!actions.item && actions.item.type === "file" && personalDevices.canOpen(actions.item.name)
                onClicked: personalDevices.download(actions.item.name,"",true) }
            Item { Layout.fillWidth: true }
            Button { text: qsTr("Cancel"); visible: modelState.busy; onClicked: personalDevices.pause() }
        }
        ProgressBar { visible: modelState.busy && modelState.total >= 0; Layout.fillWidth: true; from: 0; to: Math.max(1,modelState.total); value: modelState.done }
        Label { objectName: "personalStatus"; Layout.fillWidth: true; textFormat: Text.PlainText; wrapMode: Text.Wrap;
            text: modelState.status || qsTr("Enroll a device on your LAN or private VPN to use these tools outside a stream.") }
    }
}

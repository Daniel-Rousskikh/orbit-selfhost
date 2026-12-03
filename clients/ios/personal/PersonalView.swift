import QuickLook
// SPDX-License-Identifier: GPL-3.0-only
import SwiftUI
import UIKit
import UniformTypeIdentifiers

private struct EmptyReply: Decodable {}
private struct LocalFile: Identifiable {
    let url: URL
    var id: URL { url }
}

@MainActor private final class PersonalModel: ObservableObject {
    @Published var devices = [OwnerDevice]()
    @Published var selected: OwnerDevice?
    @Published var info: DeviceInfo?
    @Published var root: FolderRoot?
    @Published var parts = [String]()
    @Published var entries = [FileItem]()
    @Published var status = ""
    @Published var busy = false
    @Published var progress: Double?
    @Published var file: LocalFile?
    @Published var downloadForExport = false
    private var operation: Task<Void, Never>?
    private var generation = UUID()
    init() { do { devices = try DeviceStore.load() } catch { status = error.localizedDescription } }

    func cancel() {
        generation = UUID()
        operation?.cancel()
        operation = nil
        busy = false
        progress = nil
    }
    private func run(_ label: String, _ block: @escaping () async throws -> Void) {
        cancel()
        busy = true
        status = label
        let id = generation
        operation = Task {
            do { try await block() } catch  where Task.isCancelled {} catch let error as URLError {
                guard id == generation else { return }
                switch error.code {
                case .cannotConnectToHost, .networkConnectionLost, .notConnectedToInternet, .cannotFindHost,
                    .timedOut:
                    status = "Device offline or unreachable. Check its service and LAN or VPN connection."
                default: status = "Secure connection failed. Check the device and its pairing code."
                }
            } catch { if id == generation { status = error.localizedDescription } }
            if id == generation {
                busy = false
                progress = nil
            }
        }
    }
    func connect(_ endpoint: OwnerDevice, enrolling: Bool = false) {
        info = nil
        root = nil
        parts = []
        entries = []
        file = nil
        selected = enrolling ? nil : endpoint
        run("Connecting…") {
            let found: DeviceInfo = try await endpoint.json("info")
            try Task.checkCancellation()
            guard found.deviceId == endpoint.deviceId else {
                throw PersonalError("Device enrollment did not match.")
            }
            var named = endpoint
            named.name = found.name
            var updated = self.devices.filter { $0.id != named.id }
            updated.append(named)
            try DeviceStore.save(updated)
            self.devices = updated
            self.selected = named
            self.info = found
            self.status = "Connected to \(found.name)"
        }
    }
    func enroll(_ text: String) {
        do { connect(try OwnerDevice(setup: text), enrolling: true) } catch { status = error.localizedDescription }
    }
    func forget() {
        guard let device = selected else { return }
        cancel()
        let updated = devices.filter { $0.id != device.id }
        do {
            try DeviceStore.save(updated)
            devices = updated
            selected = nil
            info = nil
            root = nil
            entries = []
            parts = []
            file = nil
            let fm = FileManager.default
            if fm.fileExists(atPath: device.cacheDirectory.path) { try fm.removeItem(at: device.cacheDirectory) }
            status = "Device forgotten here. Revoke its credential on the host to withdraw access."
        } catch { status = error.localizedDescription }
    }
    func list(_ folder: FolderRoot, parts: [String]) {
        guard let device = selected else { return }
        run("Loading folder…") {
            let list: DirectoryList = try await device.json(
                "files",
                query: [
                    .init(name: "root", value: folder.id), .init(name: "path", value: parts.joined(separator: "/")),
                ])
            try Task.checkCancellation()
            self.root = folder
            self.parts = parts
            self.entries = list.entries.filter {
                !$0.name.isEmpty && $0.name != "." && $0.name != ".." && !$0.name.contains("/")
                    && ["directory", "file"].contains($0.type)
            }
            self.status = self.entries.isEmpty ? "Folder is empty" : "\(self.entries.count) items"
        }
    }
    func up() {
        guard let root = root else { return }
        if parts.isEmpty {
            self.root = nil
            self.entries = []
            status = "Choose a folder"
        } else {
            list(root, parts: Array(parts.dropLast()))
        }
    }
    func sendClipboard() {
        guard let device = selected else { return }
        guard UIApplication.shared.applicationState == .active else {
            status = "Bring Orbit to the foreground to send text."
            return
        }
        guard let value = UIPasteboard.general.string else {
            status = "The clipboard has no plain text."
            return
        }
        guard value.utf8.count <= 65536 else {
            status = "Send up to 64 KiB of plain text."
            return
        }
        run("Sending text…") {
            let _: EmptyReply = try await device.json(
                "clipboard", body: JSONEncoder().encode(ClipboardText(text: value)))
            try Task.checkCancellation()
            self.status = "Clipboard text sent"
        }
    }
    func copyClipboard() {
        guard let device = selected, UIApplication.shared.applicationState == .active else { return }
        run("Receiving text…") {
            let received: ClipboardText = try await device.json("clipboard")
            try Task.checkCancellation()
            guard received.text.utf8.count <= 65536, UIApplication.shared.applicationState == .active else {
                throw PersonalError("Open Orbit and try again.")
            }
            UIPasteboard.general.setItems([["public.utf8-plain-text": received.text]], options: [.localOnly: true])
            self.status = "Copied on this device"
        }
    }
    func download(_ item: FileItem, export: Bool) {
        guard let root = root, let device = selected, export || item.canPreview else { return }
        let path = (parts + [item.name]).joined(separator: "/")
        run("Downloading \(item.name)…") {
            let id = self.generation
            let url = try await device.download(root: root.id, path: path) { count, size in
                Task { @MainActor in
                    guard self.generation == id, self.busy else { return }
                    self.progress = size > 0 ? Double(count) / Double(size) : nil
                    self.status = size < 0 ? "Preparing download…" : "Downloading \(item.name)"
                }
            }
            try Task.checkCancellation()
            self.status = "Download verified"
            self.downloadForExport = export
            self.file = LocalFile(url: url)
        }
    }
}

private struct Preview: UIViewControllerRepresentable {
    let url: URL
    final class Coordinator: NSObject, QLPreviewControllerDataSource {
        let url: URL
        init(url: URL) { self.url = url }
        func numberOfPreviewItems(in controller: QLPreviewController) -> Int { 1 }
        func previewController(_ controller: QLPreviewController, previewItemAt index: Int) -> QLPreviewItem {
            url as NSURL
        }
    }
    func makeCoordinator() -> Coordinator { Coordinator(url: url) }
    func makeUIViewController(context: Context) -> QLPreviewController {
        let c = QLPreviewController()
        c.dataSource = context.coordinator
        return c
    }
    func updateUIViewController(_ uiViewController: QLPreviewController, context: Context) {}
}
private struct ExportDocument: UIViewControllerRepresentable {
    let url: URL
    func makeUIViewController(context: Context) -> UIDocumentPickerViewController {
        UIDocumentPickerViewController(forExporting: [url], asCopy: true)
    }
    func updateUIViewController(_ uiViewController: UIDocumentPickerViewController, context: Context) {}
}

private struct PersonalView: View {
    @StateObject private var model = PersonalModel()
    @State private var setup = ""
    @State private var add = false
    @State private var chosen: FileItem?
    @Environment(\.dismiss) private var dismiss
    @Environment(\.scenePhase) private var phase
    var body: some View {
        NavigationView {
            List {
                if model.root == nil {
                    Section("Personal device") {
                        ForEach(model.devices) { device in
                            Button {
                                model.connect(device)
                            } label: {
                                HStack {
                                    Text(device.name)
                                    Spacer()
                                    if model.selected?.id == device.id { Image(systemName: "checkmark") }
                                }
                            }.disabled(model.busy)
                        }
                        Button("Add device") {
                            setup = ""
                            add = true
                        }.disabled(model.busy)
                        if model.selected != nil {
                            Button("Forget device", role: .destructive) { model.forget() }.disabled(model.busy)
                        }
                    }
                    if model.info?.grants.contains("clipboard") == true {
                        Section("Plain text") {
                            Button("Send clipboard") { model.sendClipboard() }.disabled(model.busy)
                            Button("Copy on this device") { model.copyClipboard() }.disabled(model.busy)
                        }
                    }
                }
                if let info = model.info, info.grants.contains("files") {
                    Section(
                        model.root.map { ([$0.name] + model.parts).joined(separator: " / ") } ?? "Approved folders"
                    ) {
                        if model.root == nil {
                            ForEach(info.roots) { root in
                                Button {
                                    model.list(root, parts: [])
                                } label: {
                                    Label(root.name, systemImage: "folder")
                                }
                            }
                            if info.roots.isEmpty { Text("No folders approved for this device.") }
                        } else {
                            Button("Up one folder") { model.up() }
                            ForEach(model.entries) { entry in
                                Button {
                                    if entry.type == "directory", let root = model.root {
                                        model.list(root, parts: model.parts + [entry.name])
                                    } else {
                                        chosen = entry
                                    }
                                } label: {
                                    HStack {
                                        Image(systemName: entry.type == "directory" ? "folder" : "doc")
                                        VStack(alignment: .leading) {
                                            Text(entry.name)
                                            Text(
                                                entry.type == "directory"
                                                    ? "Folder"
                                                    : ((UTType(
                                                        filenameExtension: (entry.name as NSString).pathExtension)?
                                                        .localizedDescription ?? "File") + " · "
                                                        + (entry.size.map {
                                                            ByteCountFormatter.string(
                                                                fromByteCount: $0, countStyle: .file)
                                                        } ?? "Unknown size"))
                                            ).font(.caption).foregroundColor(.secondary)
                                        }
                                    }
                                }
                            }
                        }
                    }.disabled(model.busy)
                }
            }.safeAreaInset(edge: .bottom) {
                if !model.status.isEmpty {
                    VStack(alignment: .leading) {
                        HStack {
                            Text(model.status).font(.footnote).accessibilityIdentifier("personal-status")
                            Spacer()
                            if model.busy {
                                Button("Cancel") {
                                    model.cancel()
                                    model.status = "Cancelled"
                                }
                            }
                        }
                        if model.busy {
                            if let progress = model.progress {
                                ProgressView(value: progress)
                            } else {
                                ProgressView()
                            }
                        }
                    }.padding(.horizontal).padding(.vertical, 6).background(.regularMaterial)
                }
            }.navigationTitle("Files & Clipboard").navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .navigationBarTrailing) {
                        Button("Done") {
                            model.cancel()
                            dismiss()
                        }
                    }
                }
        }.navigationViewStyle(.stack)
            .sheet(isPresented: $add) {
                NavigationView {
                    Form {
                        Section("From your computer’s Orbit Personal setup") {
                            SecureField("Device setup code", text: $setup).textInputAutocapitalization(.never)
                                .autocorrectionDisabled().accessibilityIdentifier("device-setup")
                        }
                        Button("Connect") {
                            let value = setup
                            setup = ""
                            add = false
                            model.enroll(value)
                        }.disabled(setup.isEmpty)
                    }.navigationTitle("Add device").toolbar {
                        Button("Cancel") {
                            setup = ""
                            add = false
                        }
                    }
                }.navigationViewStyle(.stack)
            }
            .confirmationDialog(
                chosen?.name ?? "File",
                isPresented: Binding(get: { chosen != nil }, set: { if !$0 { chosen = nil } }), presenting: chosen
            ) { item in
                if item.canPreview { Button("Open file") { model.download(item, export: false) } }
                Button("Save to Files") { model.download(item, export: true) }
            }
            .sheet(item: $model.file) { file in
                if model.downloadForExport {
                    ExportDocument(url: file.url)
                } else {
                    NavigationView {
                        Preview(url: file.url).toolbar {
                            Button("Done") { model.file = nil }.accessibilityIdentifier("close-file-preview")
                        }
                    }.navigationViewStyle(.stack)
                }
            }
            .onChange(of: phase) { value in if value == .background { model.cancel() } }
            .onReceive(NotificationCenter.default.publisher(for: UIApplication.didEnterBackgroundNotification)) {
                _ in model.cancel()
            }
            .onDisappear { model.cancel() }
    }
}

@objc(OrbitPersonalScreen) final class OrbitPersonalScreen: NSObject {
    @MainActor @objc static func presentFrom(_ controller: UIViewController) {
        let vc = UIHostingController(rootView: PersonalView())
        vc.modalPresentationStyle = .formSheet
        controller.present(vc, animated: true)
    }
}

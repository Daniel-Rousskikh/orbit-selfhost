import CryptoKit
// SPDX-License-Identifier: GPL-3.0-only
import Foundation
import Security

struct PersonalError: LocalizedError {
    let message: String
    init(_ message: String) { self.message = message }
    var errorDescription: String? { message }
}

extension Data {
    var sha256Hex: String { SHA256.hash(data: self).map { String(format: "%02x", $0) }.joined() }
}

struct OwnerDevice: Codable, Identifiable {
    let host: String
    let port: Int
    let deviceId: String
    let fingerprint: String
    let token: String
    var name: String
    var id: String { fingerprint + deviceId }

    init(setup: String) throws {
        let bad = PersonalError("Paste the complete setup code issued on your computer.")
        guard let url = URLComponents(string: setup.trimmingCharacters(in: .whitespacesAndNewlines)),
            url.scheme == "orbit-personal", let host = url.host, !host.isEmpty,
            !host.contains("%"), url.user == nil, url.password == nil, url.query == nil,
            let port = url.port, (1...65535).contains(port),
            url.path.range(of: "^/[0-9a-f]{32}$", options: .regularExpression) != nil,
            let parts = url.fragment?.components(separatedBy: ":"), parts.count == 2,
            parts[0].range(of: "^[0-9a-f]{64}$", options: .regularExpression) != nil,
            parts[1].range(of: "^[A-Za-z0-9_-]{43}$", options: .regularExpression) != nil
        else { throw bad }
        self.host = host
        self.port = port
        deviceId = String(url.path.dropFirst())
        fingerprint = parts[0]
        token = parts[1]
        name = host
    }

    func request(_ path: String, query: [URLQueryItem] = []) throws -> URLRequest {
        var parts = URLComponents()
        parts.scheme = "https"
        parts.host = host
        parts.port = port
        parts.path = "/v1/" + path
        if !query.isEmpty {
            parts.queryItems = query
            parts.percentEncodedQuery = parts.percentEncodedQuery?.replacingOccurrences(of: "+", with: "%2B")
        }
        guard let url = parts.url else { throw PersonalError("Invalid device address.") }
        var request = URLRequest(url: url)
        request.cachePolicy = .reloadIgnoringLocalCacheData
        request.setValue("Bearer " + token, forHTTPHeaderField: "Authorization")
        request.setValue("identity", forHTTPHeaderField: "Accept-Encoding")
        return request
    }
}

enum DeviceStore {
    private static var query: [String: Any] {
        [
            kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: "Orbit personal devices",
            kSecAttrAccount as String: "enrollments-v1",
        ]
    }
    static func load() throws -> [OwnerDevice] {
        var q = query
        q[kSecReturnData as String] = true
        var result: CFTypeRef?
        let status = SecItemCopyMatching(q as CFDictionary, &result)
        if status == errSecItemNotFound { return [] }
        guard status == errSecSuccess, let data = result as? Data else {
            throw PersonalError("Unlock this device to access its saved connections.")
        }
        return try JSONDecoder().decode([OwnerDevice].self, from: data)
    }
    static func save(_ devices: [OwnerDevice]) throws {
        let update: [String: Any] = [
            kSecValueData as String: try JSONEncoder().encode(devices),
            kSecAttrAccessible as String: kSecAttrAccessibleWhenUnlockedThisDeviceOnly,
        ]
        var status = SecItemUpdate(query as CFDictionary, update as CFDictionary)
        if status == errSecItemNotFound {
            status = SecItemAdd(query.merging(update) { _, new in new } as CFDictionary, nil)
        }
        guard status == errSecSuccess else { throw PersonalError("Could not update the device list in Keychain.") }
    }
}

struct FolderRoot: Codable, Identifiable { let id, name: String }
struct DeviceInfo: Decodable {
    let name, deviceId: String
    let grants: [String]
    let roots: [FolderRoot]
}
struct FileItem: Codable, Identifiable {
    let name, type: String
    let size: Int64?
    var id: String { name }
    private static let previewExtensions: Set<String> = [
        "txt", "pdf", "png", "jpg", "jpeg", "webp", "gif",
        "mp4", "mov", "mkv", "mp3", "wav", "flac",
    ]
    var canPreview: Bool {
        type == "file" && Self.previewExtensions.contains((name as NSString).pathExtension.lowercased())
    }
}
struct DirectoryList: Decodable { let entries: [FileItem] }
struct ClipboardText: Codable { let text: String }

private class PinnedConnection: NSObject, URLSessionDelegate, URLSessionTaskDelegate, @unchecked Sendable {
    let device: OwnerDevice
    init(_ device: OwnerDevice) { self.device = device }
    func makeSession() -> URLSession {
        let config = URLSessionConfiguration.ephemeral
        config.httpCookieStorage = nil
        config.urlCache = nil
        config.urlCredentialStorage = nil
        config.httpShouldSetCookies = false
        config.timeoutIntervalForRequest = 45
        config.timeoutIntervalForResource = 24 * 60 * 60
        return URLSession(configuration: config, delegate: self, delegateQueue: nil)
    }
    func urlSession(
        _ session: URLSession, didReceive challenge: URLAuthenticationChallenge,
        completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void
    ) {
        let space = challenge.protectionSpace
        guard space.authenticationMethod == NSURLAuthenticationMethodServerTrust,
            let trust = space.serverTrust, let leaf = SecTrustGetCertificateAtIndex(trust, 0),
            (SecCertificateCopyData(leaf) as Data).sha256Hex == device.fingerprint
        else {
            completionHandler(.cancelAuthenticationChallenge, nil)
            return
        }
        completionHandler(.useCredential, URLCredential(trust: trust))
    }
    func urlSession(
        _ session: URLSession, task: URLSessionTask, didReceive challenge: URLAuthenticationChallenge,
        completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void
    ) {
        urlSession(session, didReceive: challenge, completionHandler: completionHandler)
    }
    func urlSession(
        _ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
        newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void
    ) { completionHandler(nil) }
}

private func httpError(_ status: Int) -> PersonalError {
    switch status {
    case 401, 403: return PersonalError("Access was revoked or this device lacks permission.")
    case 404: return PersonalError("The item is unavailable or the clipboard is empty.")
    case 412: return PersonalError("The file changed. Select it again to restart.")
    default: return PersonalError("Device returned HTTP \(status).")
    }
}

extension OwnerDevice {
    func json<T: Decodable>(_ route: String, query: [URLQueryItem] = [], body: Data? = nil) async throws -> T {
        var req = try request(route, query: query)
        if let body = body {
            req.httpMethod = "PUT"
            req.httpBody = body
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        let delegate = PinnedConnection(self)
        let session = delegate.makeSession()
        defer { session.invalidateAndCancel() }
        let (stream, response) = try await session.bytes(for: req, delegate: delegate)
        guard let http = response as? HTTPURLResponse else { throw PersonalError("Invalid reply.") }
        guard (200...299).contains(http.statusCode) else { throw httpError(http.statusCode) }
        var data = Data()
        for try await byte in stream {
            guard data.count < 4 * 1024 * 1024 else { throw PersonalError("Folder or reply is too large.") }
            data.append(byte)
        }
        return try JSONDecoder().decode(T.self, from: data)
    }
}

private struct FileVersion: Codable {
    let digest: String
    let size: Int64
}
private struct Preparing: Error {}

// Delegate callbacks run in order on a per-request serial queue. File bytes go directly to disk.
private final class FileReader: PinnedConnection, URLSessionDataDelegate, @unchecked Sendable {
    let partial: URL, versionFile: URL, offset: Int64, prior: FileVersion?
    var expected: FileVersion?, handle: FileHandle?, received: Int64, failure: Error?
    let progress: (Int64, Int64) -> Void
    private var lastUpdate = Date.distantPast
    var completion: CheckedContinuation<Void, Error>?
    init(
        _ device: OwnerDevice, partial: URL, versionFile: URL, offset: Int64, prior: FileVersion?,
        progress: @escaping (Int64, Int64) -> Void
    ) {
        self.partial = partial
        self.versionFile = versionFile
        self.offset = offset
        self.prior = prior
        self.progress = progress
        received = offset
        super.init(device)
    }
    func run(_ request: URLRequest) async throws {
        let session = makeSession()
        let task = session.dataTask(with: request)
        defer { session.invalidateAndCancel() }
        try await withTaskCancellationHandler(
            operation: {
                try await withCheckedThrowingContinuation { callback in
                    self.completion = callback
                    task.resume()
                }
            }, onCancel: { task.cancel() })
    }
    func urlSession(
        _ session: URLSession, dataTask: URLSessionDataTask, didReceive response: URLResponse,
        completionHandler: @escaping (URLSession.ResponseDisposition) -> Void
    ) {
        do {
            guard let r = response as? HTTPURLResponse else { throw PersonalError("Invalid download response.") }
            if r.statusCode == 202 { throw Preparing() }
            if r.statusCode == 412 || r.statusCode == 416 {
                try? FileManager.default.removeItem(at: partial)
                try? FileManager.default.removeItem(at: versionFile)
            }
            guard r.statusCode == (offset == 0 ? 200 : 206) else { throw httpError(r.statusCode) }
            guard let digest = r.value(forHTTPHeaderField: "X-Orbit-SHA256"),
                digest.range(of: "^[0-9a-f]{64}$", options: .regularExpression) != nil,
                r.value(forHTTPHeaderField: "ETag") == "\"\(digest)\"",
                let length = Int64(r.value(forHTTPHeaderField: "Content-Length") ?? ""),
                length >= 0, length <= Int64.max - offset
            else { throw PersonalError("Missing file verification details.") }
            let size = offset + length
            if offset > 0 {
                guard prior?.digest == digest, prior?.size == size,
                    r.value(forHTTPHeaderField: "Content-Range") == "bytes \(offset)-\(size-1)/\(size)"
                else { throw PersonalError("Cannot resume this file version.") }
            } else {
                try Data().write(to: partial, options: [.atomic, .completeFileProtection])
            }
            let version = FileVersion(digest: digest, size: size)
            try JSONEncoder().encode(version).write(to: versionFile, options: [.atomic, .completeFileProtection])
            handle = try FileHandle(forWritingTo: partial)
            guard try handle?.seekToEnd() == UInt64(offset) else { throw PersonalError("Partial file changed.") }
            expected = version
            progress(offset, size)
            completionHandler(.allow)
        } catch {
            failure = error
            completionHandler(.cancel)
        }
    }
    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
        guard failure == nil, let handle = handle, let expected = expected else { return }
        do {
            guard Int64(data.count) <= expected.size - received else {
                throw PersonalError("Unexpected file length.")
            }
            try handle.write(contentsOf: data)
            received += Int64(data.count)
            if received == expected.size || Date().timeIntervalSince(lastUpdate) >= 0.15 {
                lastUpdate = Date()
                progress(received, expected.size)
            }
        } catch {
            failure = error
            dataTask.cancel()
        }
    }
    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        do {
            try handle?.close()
            if let error = failure ?? error { throw error }
            guard let expected = expected, received == expected.size else {
                throw PersonalError("Download interrupted. Select the file to resume.")
            }
            completion?.resume()
        } catch { completion?.resume(throwing: error) }
        completion = nil
    }
}

extension OwnerDevice {
    var cacheDirectory: URL {
        FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0].appendingPathComponent(
            "OrbitPersonal"
        ).appendingPathComponent(id)
    }
    func download(root: String, path: String, progress: @escaping (Int64, Int64) -> Void) async throws -> URL {
        let manager = FileManager.default
        let directory = cacheDirectory.appendingPathComponent(Data((root + "\0" + path).utf8).sha256Hex)
        let finished = directory.appendingPathComponent("verified", isDirectory: true)
        try manager.createDirectory(
            at: finished, withIntermediateDirectories: true,
            attributes: [.protectionKey: FileProtectionType.complete])
        let lock = Darwin.open(
            directory.appendingPathComponent("transfer.lock").path, O_CREAT | O_RDWR | O_NOFOLLOW, 0o600)
        guard lock >= 0 else { throw PersonalError("Cannot reserve download storage.") }
        defer { Darwin.close(lock) }
        guard flock(lock, LOCK_EX | LOCK_NB) == 0 else { throw PersonalError("This file is already downloading.") }
        guard let name = path.split(separator: "/").last, name != ".", name != ".." else {
            throw PersonalError("Invalid file name.")
        }
        let partial = directory.appendingPathComponent("content.partial")
        let meta = directory.appendingPathComponent("version.json")
        let final = finished.appendingPathComponent(String(name))
        let prior = try? JSONDecoder().decode(FileVersion.self, from: Data(contentsOf: meta))
        var offset = (try? manager.attributesOfItem(atPath: partial.path)[.size] as? NSNumber)?.int64Value ?? 0
        if prior == nil || offset >= (prior?.size ?? 0) { offset = 0 }
        var req = try request(
            "content", query: [.init(name: "root", value: root), .init(name: "path", value: path)])
        if offset > 0, let prior = prior {
            req.setValue("bytes=\(offset)-", forHTTPHeaderField: "Range")
            req.setValue("\"\(prior.digest)\"", forHTTPHeaderField: "If-Match")
        }
        while true {
            try Task.checkCancellation()
            let reader = FileReader(
                self, partial: partial, versionFile: meta, offset: offset, prior: prior, progress: progress)
            do {
                try await reader.run(req)
                break
            } catch is Preparing {
                progress(0, -1)
                try await Task.sleep(nanoseconds: 1_000_000_000)
            }
        }
        let version = try JSONDecoder().decode(FileVersion.self, from: Data(contentsOf: meta))
        let file = try FileHandle(forReadingFrom: partial)
        defer { try? file.close() }
        var hash = SHA256()
        while let chunk = try file.read(upToCount: 1024 * 1024), !chunk.isEmpty {
            try Task.checkCancellation()
            hash.update(data: chunk)
        }
        guard hash.finalize().map({ String(format: "%02x", $0) }).joined() == version.digest else {
            try? manager.removeItem(at: partial)
            throw PersonalError("File verification failed. Select it again.")
        }
        if manager.fileExists(atPath: final.path) {
            _ = try manager.replaceItemAt(final, withItemAt: partial)
        } else {
            try manager.moveItem(at: partial, to: final)
        }
        return final
    }
}

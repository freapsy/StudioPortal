import Foundation
import AppKit
import CryptoKit

// All gpu work goes through the restricted StudioPortal worker (one key, forced command, Tailscale address).
let remoteHost = "gpu@GPU-SERVER-IP"
let baseHubHost = "hub@ZENTRALE-IP"
private let sshDirectory = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".ssh")
let portalKey = sshDirectory.appendingPathComponent("3d-modelle-gpu")
let portalKnownHosts = sshDirectory.appendingPathComponent("3d-modelle-gpu-known_hosts")
let baseHubKey = sshDirectory.appendingPathComponent("zentrale_key")

/// Shown in the gpu queue: which Mac and whether the app or an agent started a job.
let machineName: String = {
    let name = Host.current().localizedName ?? "Mac"
    let lower = name.lowercased()
    if lower.contains("mini") { return "Mac Desktop" }
    if lower.contains("book") { return "Mac Mobil" }
    return String(name.prefix(24))
}()
var requestOrigin = "\(machineName) · App"

var portalAccessConfigured: Bool {
    FileManager.default.fileExists(atPath: portalKey.path) && FileManager.default.fileExists(atPath: portalKnownHosts.path)
}

var portalSSHArguments: [String] {
    ["-T", "-i", portalKey.path, "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
     "-o", "StrictHostKeyChecking=yes", "-o", "UserKnownHostsFile=\(portalKnownHosts.path)",
     "-o", "GlobalKnownHostsFile=/dev/null", "-o", "ConnectTimeout=12",
     "-o", "ServerAliveInterval=30", "-o", "ServerAliveCountMax=3",
     "-o", "ClearAllForwardings=yes", remoteHost, "studioportal"]
}

/// Cancelling closes the worker's stdin; the worker then stops its job on the GPU server. ssh is terminated as a fallback.
final class RunControl {
    private let lock = NSLock()
    private var process: Process?
    private var input: FileHandle?
    private(set) var cancelled = false

    func isCancelled() -> Bool { lock.lock(); defer { lock.unlock() }; return cancelled }
    func attach(_ value: Process, input handle: FileHandle) {
        lock.lock(); process = value; input = handle; let stop = cancelled; lock.unlock()
        if stop { closeInput(handle, process: value) }
    }
    func detach() { lock.lock(); process = nil; input = nil; lock.unlock() }
    func cancel() {
        lock.lock(); cancelled = true; let p = process; let handle = input; lock.unlock()
        if let p, let handle { closeInput(handle, process: p) }
    }
    private func closeInput(_ handle: FileHandle, process: Process) {
        // an explicit "abbrechen" stops renders that would otherwise keep running after a lost connection
        try? handle.write(contentsOf: Data("abbrechen\n".utf8))
        try? handle.close()
        DispatchQueue.global().asyncAfter(deadline: .now() + 10) { if process.isRunning { process.terminate() } }
    }
}

/// Steuert Wake-on-LAN und leises Herunterfahren vom GPU-Server ueber die 24/7-Zentrale.
enum GPUPower {
    private static let lock = NSLock()
    private static var lastActivityPing = Date.distantPast

    static var autoWakeEnabled: Bool {
        get { UserDefaults.standard.object(forKey: "gpuAutoWake") as? Bool ?? true }
        set { UserDefaults.standard.set(newValue, forKey: "gpuAutoWake") }
    }

    static var sshOptions: [String] {
        var opts = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-o", "ServerAliveInterval=20"]
        if FileManager.default.fileExists(atPath: baseHubKey.path) {
            opts += ["-i", baseHubKey.path, "-o", "IdentitiesOnly=yes"]
        }
        return opts
    }

    static func runBase(_ command: String, timeout: TimeInterval = 20) throws -> [String: Any] {
        let process = Process(), out = Pipe(), err = Pipe()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/ssh")
        process.arguments = sshOptions + [baseHubHost, "\"$HOME/.local/bin/studioportal\" \(command)"]
        process.standardOutput = out; process.standardError = err
        try process.run()
        let killer = DispatchWorkItem { if process.isRunning { process.terminate() } }
        DispatchQueue.global().asyncAfter(deadline: .now() + timeout, execute: killer)
        let outData = out.fileHandleForReading.readDataToEndOfFile()
        let errData = err.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit(); killer.cancel()
        let outText = String(decoding: outData, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
        let errText = String(decoding: errData, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
        guard process.terminationStatus == 0 else {
            throw StudioError.message(errText.isEmpty ? "Zentrale nicht erreichbar." : errText)
        }
        guard let obj = try? JSONSerialization.jsonObject(with: Data(outText.utf8)) as? [String: Any] else {
            return ["ok": true, "output": outText]
        }
        return obj
    }

    static func tcpReachable(host: String, port: UInt16 = 22, timeout: TimeInterval = 2.0) -> Bool {
        var hints = addrinfo(ai_flags: 0, ai_family: AF_INET, ai_socktype: SOCK_STREAM, ai_protocol: 0,
                             ai_addrlen: 0, ai_canonname: nil, ai_addr: nil, ai_next: nil)
        var res: UnsafeMutablePointer<addrinfo>?
        guard getaddrinfo(host, "\(port)", &hints, &res) == 0, let addr = res else { return false }
        defer { freeaddrinfo(res) }
        let sock = socket(addr.pointee.ai_family, addr.pointee.ai_socktype, addr.pointee.ai_protocol)
        guard sock >= 0 else { return false }
        defer { Darwin.close(sock) }
        let flags = fcntl(sock, F_GETFL, 0)
        _ = fcntl(sock, F_SETFL, flags | O_NONBLOCK)
        let rc = Darwin.connect(sock, addr.pointee.ai_addr, addr.pointee.ai_addrlen)
        if rc == 0 { return true }
        if errno != EINPROGRESS { return false }
        var pfd = pollfd(fd: sock, events: Int16(POLLOUT), revents: 0)
        guard poll(&pfd, 1, Int32(timeout * 1000)) > 0 else { return false }
        var soErr: Int32 = 0
        var len = socklen_t(MemoryLayout<Int32>.size)
        getsockopt(sock, SOL_SOCKET, SO_ERROR, &soErr, &len)
        return soErr == 0
    }

    static func wake(control: RunControl? = nil, waitSeconds: Int = 120, onStatus: (String) -> Void = { _ in }) throws {
        let host = String(remoteHost.split(separator: "@").last ?? "")
        if tcpReachable(host: host, port: 22, timeout: 1.5) { return }
        onStatus("Der GPU-Server schläft · sende Wake-on-LAN über Zentrale …")
        _ = try runBase("gpu-wake", timeout: 15)
        let started = Date()
        while Date().timeIntervalSince(started) < TimeInterval(waitSeconds) {
            if control?.isCancelled() == true { throw StudioError.message("Abgebrochen.") }
            if tcpReachable(host: host, port: 22, timeout: 2.0) {
                onStatus("Der GPU-Server ist wach · verbinde …")
                Thread.sleep(forTimeInterval: 2.0)
                return
            }
            let elapsed = Int(Date().timeIntervalSince(started))
            onStatus("Wecke den GPU-Server über Zentrale (\(elapsed) s) …")
            Thread.sleep(forTimeInterval: 3.0)
        }
        throw StudioError.message("Der GPU-Server hat nach Wake-on-LAN nicht rechtzeitig geantwortet.")
    }

    static func sleep(force: Bool = false) throws -> [String: Any] {
        try runBase(force ? "gpu-sleep --force" : "gpu-sleep", timeout: 25)
    }

    static func powerStatus() -> [String: Any]? {
        try? runBase("gpu-power-status", timeout: 8)
    }

    static func noteActivity() {
        lock.lock()
        let due = Date().timeIntervalSince(lastActivityPing) >= 60
        if due { lastActivityPing = Date() }
        lock.unlock()
        guard due else { return }
        DispatchQueue.global(qos: .utility).async { _ = try? runBase("gpu-activity", timeout: 6) }
    }
}

private func isPassiveGPURequest(_ request: [String: Any]) -> Bool {
    let op = request["operation"] as? String ?? ""
    if op == "machine" { return true }
    let action = request["action"] as? String ?? ""
    if ["status", "stop", "quit"].contains(action) { return true }
    return false
}

/// Sends one JSON request to the worker and hands every JSON event line to `onEvent`.
func runWorker(_ request: [String: Any], control: RunControl? = nil, timeout: TimeInterval? = nil, patient: Bool = false,
               onEvent: (([String: Any]) throws -> Void)) throws {
    let passive = isPassiveGPURequest(request)
    do {
        if !passive { GPUPower.noteActivity() }
        try runWorkerOnce(request, control: control, timeout: timeout, patient: patient, onEvent: onEvent)
    } catch {
        let unreachable = error.localizedDescription.contains("Der GPU-Server ist nicht erreichbar")
        guard unreachable, !passive, GPUPower.autoWakeEnabled, control?.isCancelled() != true else { throw error }
        try GPUPower.wake(control: control) { msg in
            try? onEvent(["type": "status", "message": msg])
        }
        GPUPower.noteActivity()
        try runWorkerOnce(request, control: control, timeout: timeout, patient: patient, onEvent: onEvent)
    }
}

private func runWorkerOnce(_ request: [String: Any], control: RunControl? = nil, timeout: TimeInterval? = nil, patient: Bool = false,
                           onEvent: (([String: Any]) throws -> Void)) throws {
    var request = request
    if request["origin"] == nil { request["origin"] = requestOrigin }
    guard portalAccessConfigured else { throw StudioError.message("Die Verbindung zum GPU-Server ist auf diesem Mac noch nicht eingerichtet.") }
    if control?.isCancelled() == true { throw StudioError.message("Abgebrochen.") }
    let process = Process(), output = Pipe(), errors = Pipe(), input = Pipe()
    process.executableURL = URL(fileURLWithPath: "/usr/bin/ssh")
    // patient: long renders survive a Tailscale hang of up to ~6 min instead of 90 s
    process.arguments = patient ? portalSSHArguments.map { $0 == "ServerAliveCountMax=3" ? "ServerAliveCountMax=12" : $0 } : portalSSHArguments
    process.standardOutput = output; process.standardError = errors; process.standardInput = input
    try process.run()
    control?.attach(process, input: input.fileHandleForWriting)
    let deadline = DispatchWorkItem { if process.isRunning { process.terminate() } }
    if let timeout { DispatchQueue.global().asyncAfter(deadline: .now() + timeout, execute: deadline) }
    var stderrText = ""
    let stderrDone = DispatchSemaphore(value: 0)
    DispatchQueue.global().async {
        let data = errors.fileHandleForReading.readDataToEndOfFile()
        stderrText = String(decoding: data.suffix(1500), as: UTF8.self)
        stderrDone.signal()
    }
    var line = try JSONSerialization.data(withJSONObject: request); line.append(10)
    DispatchQueue.global().async { try? input.fileHandleForWriting.write(contentsOf: line) }

    var pending = Data(), failure: Error?
    while let chunk = try? output.fileHandleForReading.read(upToCount: 262_144), !chunk.isEmpty {
        pending.append(chunk)
        while let newline = pending.firstIndex(of: 10) {
            let raw = pending[pending.startIndex..<newline]
            pending.removeSubrange(pending.startIndex...newline)
            guard failure == nil, let event = try? JSONSerialization.jsonObject(with: raw) as? [String: Any] else { continue }
            do { try onEvent(event) } catch { failure = error; control?.cancel(); if control == nil { process.terminate() } }
        }
    }
    process.waitUntilExit()
    deadline.cancel()
    try? input.fileHandleForWriting.close()
    control?.detach()
    stderrDone.wait()
    if let failure { throw failure }
    if control?.isCancelled() == true { throw StudioError.message("Abgebrochen.") }
    if process.terminationStatus == 255 {
        throw StudioError.message("Der GPU-Server ist nicht erreichbar. Ist Tailscale verbunden? \(stderrText.trimmingCharacters(in: .whitespacesAndNewlines))")
    }
}

final class Backend {
    func generate(_ settings: Settings, control: RunControl, update: @escaping (LogParser) -> Void) throws -> [URL] {
        try requireStudioVolume()
        let fileManager = FileManager.default
        try fileManager.createDirectory(at: picturesDirectory, withIntermediateDirectories: true)
        let references = settings.mode == "Bearbeiten" ? settings.references : []
        let options = try settings.options(referenceCount: references.count)
        let start = Date()
        var parser = LogParser()
        parser.phase = references.isEmpty ? "Verbinden" : "Hochladen"; update(parser)

        var encoded: [String] = []
        for reference in references {
            guard let image = NSImage(contentsOf: reference.url), let tiff = image.tiffRepresentation,
                  let bitmap = NSBitmapImageRep(data: tiff), let png = bitmap.representation(using: .png, properties: [:]) else {
                throw StudioError.message("Das Referenzbild ‘\(reference.url.lastPathComponent)’ konnte nicht als PNG gelesen werden.")
            }
            guard png.count <= 25 * 1024 * 1024 else { throw StudioError.message("Das Referenzbild ‘\(reference.url.lastPathComponent)’ ist größer als 25 MB.") }
            encoded.append(png.base64EncodedString())
        }
        let request: [String: Any] = ["operation": "h3", "prompt": settings.workerPrompt, "args": options,
                                      "count": settings.count, "vaeTiling": settings.vaeTiling, "references": encoded]
        encoded.removeAll()

        let stage = studioRoot.appendingPathComponent(".studioportal-\(UUID().uuidString.lowercased())", isDirectory: true)
        try fileManager.createDirectory(at: stage, withIntermediateDirectories: true)
        defer { try? fileManager.removeItem(at: stage) }

        var received: [URL] = [], remoteError: String?, finished = false
        var handle: FileHandle?, current: URL?, expected = 0, bytes = 0, hasher = SHA256()
        try runWorker(request, control: control) { event in
            switch event["type"] as? String {
            case "run":
                let seeds = parser.seeds; parser = LogParser(); parser.seeds = seeds; parser.phase = "Verbinden"; update(parser)
            case "log":
                if let line = event["line"] as? String { parser.consume(line); update(parser) }
            case "waiting":
                parser.phase = "Warten"; parser.step = nil; parser.total = nil
                parser.waiting = event["message"] as? String; update(parser)
            case "status":
                parser.phase = "Herunterladen"; parser.step = nil; parser.total = nil; update(parser)
            case "begin":
                guard handle == nil, let name = event["name"] as? String, let size = event["size"] as? Int,
                      match(name, #"^studioportal-[A-Za-z0-9._-]+\.png$"#, 0) != nil, size > 8, size < 512 * 1024 * 1024 else {
                    throw StudioError.message("Der GPU-Server hat ungültige Bilddaten gesendet.")
                }
                let url = stage.appendingPathComponent(name)
                guard fileManager.createFile(atPath: url.path, contents: nil) else { throw StudioError.message("Das Bild konnte nicht gespeichert werden.") }
                handle = try FileHandle(forWritingTo: url); current = url; expected = size; bytes = 0; hasher = SHA256()
            case "data":
                guard let handle, let text = event["data"] as? String, let data = Data(base64Encoded: text) else { throw StudioError.message("Der GPU-Server hat ungültige Bilddaten gesendet.") }
                bytes += data.count
                guard bytes <= expected else { throw StudioError.message("Ein Bild ist größer als angekündigt.") }
                try handle.write(contentsOf: data); hasher.update(data: data)
            case "filedone":
                let digest = hasher.finalize().map { String(format: "%02x", $0) }.joined()
                guard let file = handle, let url = current, bytes == expected, digest == event["sha256"] as? String else {
                    throw StudioError.message("Das heruntergeladene Bild ist beschädigt oder seine Prüfsumme stimmt nicht.")
                }
                try file.close(); handle = nil; current = nil
                received.append(url)
            case "end":
                finished = true
            case "error":
                remoteError = event["message"] as? String ?? "Der GPU-Server meldet einen Fehler."
            default: break
            }
        }
        try? handle?.close()
        if let remoteError { throw StudioError.message(parser.message ?? remoteError) }
        guard finished, received.count == settings.count else {
            throw StudioError.message("Die Verbindung zum GPU-Server wurde unterbrochen, bevor alle Bilder übertragen waren.")
        }
        var prepared: [(URL, URL, URL, URL)] = []
        for (index, image) in received.enumerated() {
            guard let data = try? Data(contentsOf: image), NSImage(data: data) != nil else { throw StudioError.message("Ein übertragenes Bild ist beschädigt.") }
            let target = picturesDirectory.appendingPathComponent(image.lastPathComponent)
            let sidecar = image.deletingPathExtension().appendingPathExtension("json")
            let metadata = RunMetadata(settings: settings, date: start, durationSeconds: Date().timeIntervalSince(start),
                                       outputName: image.lastPathComponent, actualSeed: index < parser.seeds.count ? parser.seeds[index] : nil,
                                       origin: requestOrigin)
            try jsonEncoder().encode(metadata).write(to: sidecar, options: .withoutOverwriting)
            prepared.append((image, target, sidecar, target.deletingPathExtension().appendingPathExtension("json")))
        }
        var installed: [URL] = []
        for (image, target, sidecar, targetSidecar) in prepared {
            try requireStudioVolume()
            try fileManager.linkItem(at: image, to: target)
            do { try fileManager.linkItem(at: sidecar, to: targetSidecar) } catch { try? fileManager.removeItem(at: target); throw error }
            installed.append(target)
        }
        return installed
    }
}

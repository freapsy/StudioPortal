import Foundation

enum ChatArchiveError: LocalizedError {
    case locationUnavailable(String)
    case invalidChatFolder
    case sameLocation
    case nestedLocation
    case unsafeDelete

    var errorDescription: String? {
        switch self {
        case .locationUnavailable(let name):
            return "Speicherort „\(name)“ ist nicht erreichbar (z. B. USB-Stick nicht angeschlossen). Bitte wieder anschließen oder einen neuen Speicherort wählen."
        case .invalidChatFolder:
            return "In diesem Ordner wurde kein gespeicherter StudioPortal-Chat (chat.json) gefunden."
        case .sameLocation:
            return "Der Chat liegt bereits an diesem Speicherort."
        case .nestedLocation:
            return "Ein Chat kann nicht in seinen eigenen Ordner verschoben werden."
        case .unsafeDelete:
            return "Dieser Ordner enthält keinen gültigen StudioPortal-Chat und wird nicht gelöscht."
        }
    }
}

struct SavedLLMChat: Codable, Identifiable {
    let id: UUID
    let savedAt: Date
    let messages: [ChatMessage]
    let photoCraftEnabled: Bool
    let photoCraftEffort: ThinkingEffort
    let documentName: String?
    let sourceFolder: URL?
    let snapshot: UUID
    /// Auto-Compact: Zusammenfassung ersetzt für das Modell die Nachrichten vor summaryUpTo.
    var summary: String? = nil
    var summaryUpTo: Int? = nil
    var piEnabled: Bool? = nil
    /// Laufzeit-Speicherort des Chat-Ordners (enthält `chat.json` + Snapshot). Wird bewusst nicht in `chat.json`
    /// gespeichert, damit verschobene oder USB-Stick-Chats auf jedem Mac portabel bleiben.
    var directory: URL? = nil

    enum CodingKeys: String, CodingKey {
        case id, savedAt, messages, photoCraftEnabled, photoCraftEffort, documentName, sourceFolder, snapshot
        case summary, summaryUpTo, piEnabled
    }

    init(id: UUID, savedAt: Date, messages: [ChatMessage], photoCraftEnabled: Bool, photoCraftEffort: ThinkingEffort,
         documentName: String?, sourceFolder: URL?, snapshot: UUID, summary: String? = nil, summaryUpTo: Int? = nil,
         piEnabled: Bool? = nil, directory: URL? = nil) {
        self.id = id
        self.savedAt = savedAt
        self.messages = messages
        self.photoCraftEnabled = photoCraftEnabled
        self.photoCraftEffort = photoCraftEffort
        self.documentName = documentName
        self.sourceFolder = sourceFolder
        self.snapshot = snapshot
        self.summary = summary
        self.summaryUpTo = summaryUpTo
        self.piEnabled = piEnabled
        self.directory = directory
    }

    var title: String { String((messages.first { $0.role == "user" }?.text ?? "Chat").prefix(60)) }
    var chatDirectory: URL { directory ?? Self.root.appendingPathComponent(id.uuidString) }
    var folder: URL { chatDirectory.appendingPathComponent(snapshot.uuidString) }
    var isExternal: Bool { !Self.isStandardPath(chatDirectory) }
    var isOnExternalVolume: Bool { Self.isExternalVolume(chatDirectory) }
    var locationLabel: String { Self.locationLabel(for: chatDirectory) }
    var source: URL? {
        if let sourceFolder { return sourceFolder }
        guard let documentName else { return nil }
        return folder.appendingPathComponent(documentName)
    }
    var editable: URL? { existing("bearbeitungsstand.psd") }

    private func existing(_ name: String) -> URL? {
        let file = folder.appendingPathComponent(name)
        return FileManager.default.fileExists(atPath: file.path) ? file : nil
    }

    static var root: URL {
        FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/StudioPortal/Chats")
    }

    static func isStandardPath(_ url: URL) -> Bool {
        let standard = root.resolvingSymlinksInPath().standardizedFileURL.path
        let path = url.resolvingSymlinksInPath().standardizedFileURL.path
        return path == standard || path.hasPrefix(standard + "/")
    }

    static func isExternalVolume(_ url: URL) -> Bool {
        url.resolvingSymlinksInPath().standardizedFileURL.path.hasPrefix("/Volumes/")
    }

    /// Erkennt Standard-Chats und externe/USB-Chat-Ordner (Snapshot-Unterordner neben `chat.json`).
    static func isInsideArchive(_ url: URL) -> Bool {
        let resolved = url.resolvingSymlinksInPath().standardizedFileURL
        if isStandardPath(resolved) { return true }
        let fm = FileManager.default
        if fm.fileExists(atPath: resolved.appendingPathComponent("chat.json").path) { return true }
        if fm.fileExists(atPath: resolved.deletingLastPathComponent().appendingPathComponent("chat.json").path) { return true }
        return false
    }

    static func locationLabel(for url: URL) -> String {
        let resolved = url.resolvingSymlinksInPath().standardizedFileURL
        let components = resolved.pathComponents
        if components.count >= 3 && components[1] == "Volumes" {
            let volume = components[2]
            let tail = resolved.lastPathComponent
            return tail == volume ? volume : "\(volume) · \(tail)"
        }
        return resolved.lastPathComponent
    }

    static func all(in base: URL = root) -> [Self] {
        let dirs = (try? FileManager.default.contentsOfDirectory(at: base, includingPropertiesForKeys: [.isDirectoryKey], options: [.skipsHiddenFiles])) ?? []
        return dirs.compactMap { folder in
            try? load(from: folder)
        }.sorted { $0.savedAt > $1.savedAt }
    }

    /// Lädt einen einzelnen Chat aus einem Chat-Ordner oder direkt aus seiner `chat.json`.
    static func load(from url: URL) throws -> Self {
        let fm = FileManager.default
        let resolved = url.resolvingSymlinksInPath().standardizedFileURL
        let chatDir = resolved.lastPathComponent == "chat.json" ? resolved.deletingLastPathComponent() : resolved
        let jsonFile = chatDir.appendingPathComponent("chat.json")
        guard fm.fileExists(atPath: jsonFile.path) else { throw ChatArchiveError.invalidChatFolder }
        let data = try Data(contentsOf: jsonFile)
        var chat = try JSONDecoder().decode(Self.self, from: data)
        chat.directory = chatDir
        return chat
    }

    /// Erzeugt einen FAT32/ExFAT-sicheren, eindeutigen Unterordner-Namen für externe Speicherorte (z. B. USB-Stick).
    static func makeDirectory(in parent: URL, title: String, id: UUID, date: Date = Date()) -> URL {
        let resolvedParent = parent.resolvingSymlinksInPath().standardizedFileURL
        if isStandardPath(resolvedParent) {
            return root.appendingPathComponent(id.uuidString)
        }
        let cleaned = sanitizedFolderName(title)
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "yyyy-MM-dd"
        let baseName = "\(cleaned) (\(formatter.string(from: date)))"
        let fm = FileManager.default
        var candidate = resolvedParent.appendingPathComponent(baseName, isDirectory: true)
        var suffix = 2
        while fm.fileExists(atPath: candidate.path) {
            candidate = resolvedParent.appendingPathComponent("\(baseName) \(suffix)", isDirectory: true)
            suffix += 1
        }
        return candidate
    }

    static func sanitizedFolderName(_ raw: String) -> String {
        let forbidden = CharacterSet(charactersIn: "/\\:*?\"<>|\n\r\t")
        let parts = raw.components(separatedBy: forbidden).joined(separator: " ")
        let collapsed = parts.split(whereSeparator: \.isWhitespace).joined(separator: " ")
        let trimmed = collapsed.trimmingCharacters(in: CharacterSet(charactersIn: ". "))
        let limited = String(trimmed.prefix(44)).trimmingCharacters(in: CharacterSet(charactersIn: ". "))
        return limited.isEmpty ? "Chat" : limited
    }

    func save(source: URL?, editable: URL?, replacing previous: Self?) throws {
        let fm = FileManager.default
        let targetDir = chatDirectory.resolvingSymlinksInPath().standardizedFileURL
        let parentDir = targetDir.deletingLastPathComponent()
        if isExternal {
            var isDir: ObjCBool = false
            guard fm.fileExists(atPath: parentDir.path, isDirectory: &isDir), isDir.boolValue else {
                throw ChatArchiveError.locationUnavailable(Self.locationLabel(for: parentDir))
            }
        }
        let targetFolder = targetDir.appendingPathComponent(snapshot.uuidString, isDirectory: true)
        try fm.createDirectory(at: targetFolder, withIntermediateDirectories: true)
        if !isExternal {
            try? fm.setAttributes([.posixPermissions: 0o700], ofItemAtPath: targetDir.path)
            try? fm.setAttributes([.posixPermissions: 0o700], ofItemAtPath: targetFolder.path)
        }
        do {
            if let source, let documentName {
                let resolvedSource = source.resolvingSymlinksInPath()
                if fm.fileExists(atPath: resolvedSource.path) {
                    try fm.copyItem(at: resolvedSource, to: targetFolder.appendingPathComponent(documentName))
                }
            }
            if let editable {
                let resolvedEditable = editable.resolvingSymlinksInPath()
                if fm.fileExists(atPath: resolvedEditable.path) {
                    try fm.copyItem(at: resolvedEditable, to: targetFolder.appendingPathComponent("bearbeitungsstand.psd"))
                }
            }
            let targetJSON = targetDir.appendingPathComponent("chat.json")
            try JSONEncoder().encode(self).write(to: targetJSON, options: .atomic)
            _ = try JSONDecoder().decode(Self.self, from: Data(contentsOf: targetJSON))
        } catch {
            try? fm.removeItem(at: targetFolder)
            if previous?.chatDirectory.resolvingSymlinksInPath().standardizedFileURL != targetDir,
               !fm.fileExists(atPath: targetDir.appendingPathComponent("chat.json").path) {
                try? fm.removeItem(at: targetDir)
            }
            throw error
        }
        if let previous {
            let oldDir = previous.chatDirectory.resolvingSymlinksInPath().standardizedFileURL
            if oldDir == targetDir {
                if previous.snapshot != snapshot {
                    try? fm.removeItem(at: previous.folder)
                }
            } else if previous.id == id {
                try? fm.removeItem(at: oldDir)
            }
        }
    }

    /// Verschiebt einen bereits gespeicherten Chat vollständig (inkl. Snapshot/Vorlage/PSD) in einen neuen Zielordner
    /// (z. B. USB-Stick oder zurück in den Standard-Ordner) und entfernt den alten Ordner erst nach geprüfter Kopie.
    func moved(toParent parentFolder: URL) throws -> Self {
        let fm = FileManager.default
        let resolvedParent = parentFolder.resolvingSymlinksInPath().standardizedFileURL
        let oldDir = chatDirectory.resolvingSymlinksInPath().standardizedFileURL
        var isDir: ObjCBool = false
        if !Self.isStandardPath(resolvedParent) {
            guard fm.fileExists(atPath: resolvedParent.path, isDirectory: &isDir), isDir.boolValue else {
                throw ChatArchiveError.locationUnavailable(Self.locationLabel(for: resolvedParent))
            }
        }
        if resolvedParent == oldDir || resolvedParent.path.hasPrefix(oldDir.path + "/") {
            throw ChatArchiveError.nestedLocation
        }
        if resolvedParent == oldDir.deletingLastPathComponent() {
            throw ChatArchiveError.sameLocation
        }
        let newDir = Self.makeDirectory(in: resolvedParent, title: title, id: id, date: savedAt)
        var relocated = SavedLLMChat(id: id, savedAt: savedAt, messages: messages,
                                     photoCraftEnabled: photoCraftEnabled, photoCraftEffort: photoCraftEffort,
                                     documentName: documentName, sourceFolder: sourceFolder, snapshot: UUID(),
                                     summary: summary, summaryUpTo: summaryUpTo, piEnabled: piEnabled,
                                     directory: newDir)
        let copiedSource = documentName != nil ? source : nil
        try relocated.save(source: copiedSource, editable: editable, replacing: self)
        relocated.directory = newDir
        return relocated
    }

    /// Löscht genau diesen Chat-Ordner endgültig (ohne Papierkorb-Rest auf der internen Platte).
    func delete() throws {
        let fm = FileManager.default
        let dir = chatDirectory.resolvingSymlinksInPath().standardizedFileURL
        let standard = Self.root.resolvingSymlinksInPath().standardizedFileURL
        guard dir != standard, fm.fileExists(atPath: dir.appendingPathComponent("chat.json").path) else {
            throw ChatArchiveError.unsafeDelete
        }
        try fm.removeItem(at: dir)
    }
}

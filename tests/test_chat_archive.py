"""Check chat archive backward compatibility, custom storage locations, moving, deleting, and USB-unplug safety."""
import pathlib
import subprocess
import tempfile
import unittest


SOURCE = pathlib.Path(__file__).resolve().parents[1] / "src/ChatArchive.swift"
CHECK = r"""
import Foundation

struct ChatMessage: Codable { let role: String; let text: String }
enum ThinkingEffort: String, Codable { case medium }

@main struct Check {
    static func main() throws {
        let fm = FileManager.default
        let tempBase = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("studioportal-chat-test-\(UUID().uuidString)", isDirectory: true)
        try fm.createDirectory(at: tempBase, withIntermediateDirectories: true)
        defer { try? fm.removeItem(at: tempBase) }

        // 1. Backward compatibility & portable JSON (no directory leaked into chat.json)
        let legacy = SavedLLMChat(id: UUID(), savedAt: .now, messages: [ChatMessage(role: "user", text: "Hallo: Test/Stick?*")],
                                  photoCraftEnabled: true, photoCraftEffort: .medium,
                                  documentName: nil, sourceFolder: nil, snapshot: UUID(), directory: tempBase)
        let encoder = JSONEncoder(), decoder = JSONDecoder()
        let data = try encoder.encode(legacy)
        let legacyFields = try JSONSerialization.jsonObject(with: data) as! [String: Any]
        precondition(legacyFields["piEnabled"] == nil)
        precondition(legacyFields["directory"] == nil, "directory must not be serialized into chat.json")
        let restoredLegacy = try decoder.decode(SavedLLMChat.self, from: data)
        precondition(restoredLegacy.photoCraftEnabled && restoredLegacy.piEnabled == nil)
        var coding = legacy
        coding.piEnabled = true
        let restoredCoding = try decoder.decode(SavedLLMChat.self, from: encoder.encode(coding))
        precondition(restoredCoding.piEnabled == true)

        // 2. FAT32/ExFAT-safe folder naming
        let safe = SavedLLMChat.sanitizedFolderName("Geheim: Test/Stick?*\"<>|\nNeu")
        precondition(!safe.contains(":") && !safe.contains("/") && !safe.contains("?") && !safe.contains("*"))

        // 3. Save externally (simulating USB stick) with single-file template + editable PSD
        let usbA = tempBase.appendingPathComponent("FakeUSB_A", isDirectory: true)
        let usbB = tempBase.appendingPathComponent("FakeUSB_B", isDirectory: true)
        try fm.createDirectory(at: usbA, withIntermediateDirectories: true)
        try fm.createDirectory(at: usbB, withIntermediateDirectories: true)

        let srcFile = tempBase.appendingPathComponent("eingabe.txt")
        let psdFile = tempBase.appendingPathComponent("stand.psd")
        try "Vorlage-Inhalt".write(to: srcFile, atomically: true, encoding: .utf8)
        try Data("FAKEPSD".utf8).write(to: psdFile)

        let chatDirA = SavedLLMChat.makeDirectory(in: usbA, title: legacy.title, id: legacy.id)
        let chatA = SavedLLMChat(id: legacy.id, savedAt: .now, messages: legacy.messages,
                                 photoCraftEnabled: true, photoCraftEffort: .medium,
                                 documentName: "vorlage.txt", sourceFolder: nil, snapshot: UUID(),
                                 directory: chatDirA)
        try chatA.save(source: srcFile, editable: psdFile, replacing: nil)
        precondition(chatA.isExternal)
        precondition(fm.fileExists(atPath: chatDirA.appendingPathComponent("chat.json").path))
        precondition(chatA.source.map { fm.fileExists(atPath: $0.path) } == true)
        precondition(chatA.editable.map { fm.fileExists(atPath: $0.path) } == true)
        precondition(SavedLLMChat.isInsideArchive(chatA.folder))

        // 4. Load from folder and directly from chat.json
        let loadedFromDir = try SavedLLMChat.load(from: chatDirA)
        let loadedFromJSON = try SavedLLMChat.load(from: chatDirA.appendingPathComponent("chat.json"))
        precondition(loadedFromDir.id == chatA.id && loadedFromDir.chatDirectory == chatDirA.resolvingSymlinksInPath().standardizedFileURL)
        precondition(loadedFromJSON.id == chatA.id && loadedFromJSON.chatDirectory == loadedFromDir.chatDirectory)
        precondition(SavedLLMChat.all(in: usbA).count == 1)

        // 5. Autosave update in place on USB stick replaces old snapshot
        let oldSnapshot = chatA.folder
        let updatedA = SavedLLMChat(id: chatA.id, savedAt: .now,
                                    messages: chatA.messages + [ChatMessage(role: "assistant", text: "Antwort 1")],
                                    photoCraftEnabled: true, photoCraftEffort: .medium,
                                    documentName: "vorlage.txt", sourceFolder: nil, snapshot: UUID(),
                                    directory: chatDirA)
        try updatedA.save(source: chatA.source, editable: chatA.editable, replacing: chatA)
        precondition(!fm.fileExists(atPath: oldSnapshot.path), "old snapshot should be cleaned up")
        precondition(fm.fileExists(atPath: updatedA.folder.appendingPathComponent("vorlage.txt").path))
        precondition(fm.fileExists(atPath: updatedA.folder.appendingPathComponent("bearbeitungsstand.psd").path))

        // 6. Move from FakeUSB_A to FakeUSB_B (full relocation, old folder completely gone!)
        let movedB = try updatedA.moved(toParent: usbB)
        precondition(!fm.fileExists(atPath: chatDirA.path), "old chat folder must be completely removed after move")
        precondition(fm.fileExists(atPath: movedB.chatDirectory.appendingPathComponent("chat.json").path))
        precondition(movedB.source.map { fm.fileExists(atPath: $0.path) } == true)
        precondition(movedB.editable.map { fm.fileExists(atPath: $0.path) } == true)
        precondition(SavedLLMChat.all(in: usbA).isEmpty)
        precondition(SavedLLMChat.all(in: usbB).count == 1)

        // 7. Reject moving into itself or same parent
        do { _ = try movedB.moved(toParent: usbB); preconditionFailure("sameLocation expected") } catch ChatArchiveError.sameLocation {}
        do { _ = try movedB.moved(toParent: movedB.chatDirectory); preconditionFailure("nestedLocation expected") } catch ChatArchiveError.nestedLocation {}

        // 8. Unplugged USB stick error: saving when parent no longer exists must throw locationUnavailable
        let vanishedUSB = tempBase.appendingPathComponent("MissingUSB/Geheim", isDirectory: true)
        let missingChat = SavedLLMChat(id: UUID(), savedAt: .now, messages: legacy.messages,
                                       photoCraftEnabled: false, photoCraftEffort: .medium,
                                       documentName: nil, sourceFolder: nil, snapshot: UUID(),
                                       directory: vanishedUSB)
        do {
            try missingChat.save(source: nil, editable: nil, replacing: nil)
            preconditionFailure("locationUnavailable expected")
        } catch ChatArchiveError.locationUnavailable {}

        // 9. Delete removes chat folder completely, and unsafeDelete protects non-chat folders
        try movedB.delete()
        precondition(!fm.fileExists(atPath: movedB.chatDirectory.path))
        let nonChat = SavedLLMChat(id: UUID(), savedAt: .now, messages: [],
                                   photoCraftEnabled: false, photoCraftEffort: .medium,
                                   documentName: nil, sourceFolder: nil, snapshot: UUID(),
                                   directory: usbB)
        do {
            try nonChat.delete()
            preconditionFailure("unsafeDelete expected")
        } catch ChatArchiveError.unsafeDelete {}
        precondition(fm.fileExists(atPath: usbB.path))
    }
}
"""


class ChatArchiveTests(unittest.TestCase):
    def test_chat_archive_storage_move_delete_and_compatibility(self):
        with tempfile.TemporaryDirectory() as directory:
            source = pathlib.Path(directory) / "main.swift"
            source.write_text(CHECK)
            binary = source.with_suffix("")
            subprocess.run(
                ["swiftc", "-parse-as-library", "-o", str(binary), str(source), str(SOURCE)],
                check=True, timeout=120,
            )
            subprocess.run([str(binary)], check=True, timeout=10)


if __name__ == "__main__":
    unittest.main()

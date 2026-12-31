// A throwaway file keychain for Security.framework integration. Do not use
// the default keychain, any user keys, or interactive authentication.
import Foundation
import Security

@main
struct ScratchKeychain {
  static func main() throws {
    let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    try FileManager.default.createDirectory(
      at: root, withIntermediateDirectories: false,
      attributes: [.posixPermissions: 0o700])
    defer { try? FileManager.default.removeItem(at: root) }
    let file = root.appendingPathComponent("test.keychain").path
    let secret = UUID().uuidString
    var ref: SecKeychain?
    guard SecKeychainSetUserInteractionAllowed(false) == errSecSuccess,
      SecKeychainCreate(file, UInt32(secret.utf8.count), secret, false, nil, &ref) == errSecSuccess,
      let keychain = ref
    else { throw VaultError(code: errSecNotAvailable) }
    defer {
      if SecKeychainDelete(keychain) != errSecSuccess {
        print("Scratch cleanup failed")
        exit(1)
      }
    }
    let service = "com.mculp.glide.tests." + UUID().uuidString
    let vault = KeychainStore(scratch: keychain, service: service)
    let both = ["router": UUID().uuidString, "openai": UUID().uuidString]
    let changed = ["router": UUID().uuidString]
    guard try vault.read().isEmpty else { throw VaultError(code: errSecDuplicateItem) }
    try vault.save(both)
    guard try vault.read() == both else { throw VaultError(code: errSecDecode) }
    try vault.save(changed)
    guard try vault.read() == changed else { throw VaultError(code: errSecDecode) }
    try vault.save([:])
    try vault.save([:])
    guard try vault.read().isEmpty else { throw VaultError(code: errSecInternalError) }
    print("PASS • temporary Keychain insert, lookup, replace, remove, idempotent delete")
  }
}

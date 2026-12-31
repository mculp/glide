import AppKit
import Security

typealias ProviderKeys = [String: String]

enum Provider: String, CaseIterable {
  case router, openai

  var name: String { self == .router ? "OpenRouter" : "OpenAI" }
  var dashboard: URL {
    URL(
      string: self == .router
        ? "https://openrouter.ai/keys" : "https://platform.openai.com/api-keys")!
  }
  var checkURL: URL {
    URL(
      string: self == .router
        ? "https://openrouter.ai/api/v1/key" : "https://api.openai.com/v1/models")!
  }

  static func valid(_ value: String) -> Bool {
    (8...1024).contains(value.utf8.count) && value.utf8.allSatisfy { (33...126).contains($0) }
  }

  static func validKeys(_ keys: ProviderKeys) -> Bool {
    keys.allSatisfy { Provider(rawValue: $0.key) != nil && valid($0.value) }
  }

  static func profile(_ keys: ProviderKeys) -> String? {
    switch (keys["router"] != nil, keys["openai"] != nil) {
    case (true, true): return "quick"
    case (true, false): return "router"
    case (false, true): return "direct"
    case (false, false): return nil
    }
  }
}

protocol CredentialStore {
  func read() throws -> ProviderKeys
  func save(_ keys: ProviderKeys) throws
}

struct VaultError: Error {
  let code: OSStatus
  var hint: String {
    if code == errSecUserCanceled || code == errSecAuthFailed || code == errSecInteractionNotAllowed
    {
      return "Keychain access was denied. Unlock your login keychain and try again."
    }
    return "Glide couldn’t access its Keychain item (error \(code))."
  }
}

// One password item makes replacement of both providers atomic. Use the login
// keychain so a downloaded ad hoc build needs no shared access group or helper.
struct KeychainStore: CredentialStore {
  #if GLIDE_SCRATCH_KEYCHAIN
    let scratch: SecKeychain
    let service: String
  #else
    private let service = "com.mculp.glide.providers"
  #endif
  private func query(adding: Bool = false) -> [String: Any] {
    var fields: [String: Any] = [
      kSecClass as String: kSecClassGenericPassword,
      kSecAttrService as String: service,
      kSecAttrAccount as String: "Glide",
    ]
    #if GLIDE_SCRATCH_KEYCHAIN
      if adding {
        fields[kSecUseKeychain as String] = scratch
      } else {
        fields[kSecMatchSearchList as String] = [scratch]
      }
    #endif
    return fields
  }
  func read() throws -> ProviderKeys {
    var request = query()
    request[kSecReturnData as String] = true
    request[kSecMatchLimit as String] = kSecMatchLimitOne
    var item: CFTypeRef?
    let code = SecItemCopyMatching(request as CFDictionary, &item)
    if code == errSecItemNotFound { return [:] }
    guard code == errSecSuccess else { throw VaultError(code: code) }
    guard let data = item as? Data,
      let keys = try? JSONDecoder().decode(ProviderKeys.self, from: data),
      Provider.validKeys(keys)
    else { throw VaultError(code: errSecDecode) }
    return keys
  }

  func save(_ keys: ProviderKeys) throws {
    guard Provider.validKeys(keys) else { throw VaultError(code: errSecParam) }
    if keys.isEmpty {
      let code = SecItemDelete(query() as CFDictionary)
      if code != errSecSuccess && code != errSecItemNotFound { throw VaultError(code: code) }
      return
    }
    let data = try JSONEncoder().encode(keys)
    let value = [kSecValueData as String: data]
    var insert = query(adding: true)
    insert[kSecValueData as String] = data
    insert[kSecAttrLabel as String] = "Glide API keys"
    var code = SecItemAdd(insert as CFDictionary, nil)
    if code == errSecDuplicateItem {
      code = SecItemUpdate(query() as CFDictionary, value as CFDictionary)
    }
    guard code == errSecSuccess else { throw VaultError(code: code) }
  }
}

// A check sends a key only to its own provider. No inference, redirects, cookies,
// cached responses, prompt, window data, or provider error payloads in the UI.
final class KeyCheck: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
  func urlSession(
    _ session: URLSession, task: URLSessionTask,
    willPerformHTTPRedirection response: HTTPURLResponse,
    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void
  ) {
    completionHandler(nil)
  }

  static func verdict(_ status: Int?) -> (String, Bool) {
    switch status ?? 0 {
    case 200...299: return ("Key accepted. Billing and model access can still vary.", true)
    case 401: return ("Key rejected. Check the provider and paste a new key.", false)
    case 403: return ("Key check restricted. You can still save a limited key.", false)
    case 429: return ("Provider rate limit reached. Try again later.", false)
    default: return ("Couldn’t verify this key. Check the connection or try later.", false)
    }
  }

  func check(_ provider: Provider, key: String, completion: @escaping (String, Bool) -> Void)
    -> URLSessionDataTask
  {
    precondition(Provider.valid(key))
    let config = URLSessionConfiguration.ephemeral
    config.urlCache = nil
    config.urlCredentialStorage = nil
    config.httpCookieStorage = nil
    config.httpShouldSetCookies = false
    config.timeoutIntervalForResource = 12
    let session = URLSession(configuration: config, delegate: self, delegateQueue: nil)
    var request = URLRequest(url: provider.checkURL)
    request.setValue("Bearer " + key, forHTTPHeaderField: "Authorization")
    let task = session.dataTask(with: request) { _, response, error in
      let code = (response as? HTTPURLResponse)?.statusCode
      let result = Self.verdict(error == nil ? code : nil)
      DispatchQueue.main.async { completion(result.0, result.1) }
    }
    task.resume()
    session.finishTasksAndInvalidate()
    return task
  }
}

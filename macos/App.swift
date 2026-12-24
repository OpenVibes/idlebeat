import SwiftUI
import WebKit

let backdrop = NSColor(red: 0x0b / 255, green: 0x0c / 255, blue: 0x0f / 255, alpha: 1)

func serverURL(_ text: String) -> URL? {
    let raw = text.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !raw.isEmpty, let u = URLComponents(string: raw.contains("://") ? raw : "http://" + raw),
          ["http", "https"].contains(u.scheme), let host = u.host, u.user == nil, u.password == nil,
          u.query == nil, u.fragment == nil, ["", "/"].contains(u.path) else { return nil }
    let octets = host.split(separator: ".", omittingEmptySubsequences: false).compactMap { UInt8($0) }
    let loopback = octets.count == 4 && octets[0] == 127
    guard octets.count == 4, octets.map(String.init).joined(separator: ".") == host,
          loopback || (octets[0] == 100 && (64...127).contains(octets[1])) else { return nil }
    var result = u
    if result.port == nil { result.port = 8840 }
    result.path = "/"
    guard (1...65535).contains(result.port ?? 0) else { return nil }
    return result.url
}

/// Account keys per server, kept in a 0600 file in Application Support (like the key files the installer writes).
enum Keys {
    static var file: URL {
        let support = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        let dir = support.appendingPathComponent("Idlebeat", isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        let file = dir.appendingPathComponent("keys.json")
        // Up to 0.2.x the app was "Agent Manager": carry its keys over once.
        let old = support.appendingPathComponent("Agent Manager/keys.json")
        if !FileManager.default.fileExists(atPath: file.path), FileManager.default.fileExists(atPath: old.path) {
            try? FileManager.default.copyItem(at: old, to: file)
            try? FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: file.path)
        }
        return file
    }
    static func all() -> [String: String] {
        guard let d = try? Data(contentsOf: file), let m = try? JSONDecoder().decode([String: String].self, from: d) else { return [:] }
        return m
    }
    static func get(_ server: String) -> String? { all()[server] }
    static func set(_ server: String, _ key: String?) {
        var m = all()
        m[server] = key
        if let d = try? JSONEncoder().encode(m) {
            FileManager.default.createFile(atPath: file.path, contents: d, attributes: [.posixPermissions: 0o600])
        }
    }
}

/// The servers whose hierarchy shows what runs on this Mac. The helper sends it while the app is open (server/share.py).
enum Sharing {
    static let setting = "shareWith"
    static var servers: [String] { UserDefaults.standard.stringArray(forKey: setting) ?? [] }
    static func on(_ server: String) -> Bool { servers.contains(server) }
    static func set(_ server: String, _ on: Bool) {
        UserDefaults.standard.set(servers.filter { $0 != server } + (on ? [server] : []), forKey: setting)
        begin()
    }
    static var message: [String: Any] {
        ["path": "/api/crew/share", "body": ["servers": servers.compactMap { url in Keys.get(url).map { ["url": url, "key": $0] } }]]
    }
    static func begin() {
        guard let data = try? JSONSerialization.data(withJSONObject: message) else { return }
        Helper.shared.ask(String(decoding: data, as: UTF8.self)) { _, _ in }
    }
}

/// The bundled helper, server/local.py: the server's API for this Mac. One process, kept running while the app is
/// open; a JSON line for each request and each answer.
final class Helper {
    static let shared = Helper()
    private let queue = DispatchQueue(label: "dev.openvibes.idlebeat.helper")
    private var process: Process?
    private var input: FileHandle?
    private var buffer = Data()
    private var waiting: [Int: (String?, String?) -> Void] = [:]
    private var last = 0

    private init() { signal(SIGPIPE, SIG_IGN) }   // a helper that has ended must not end the app

    /// request: {"path": "/api/…", "body": …}. The answer is {"id": …, "status": …, "data": …}, on the main queue.
    func ask(_ request: String, _ done: @escaping (String?, String?) -> Void) {
        queue.async { [self] in
            guard var message = try? JSONSerialization.jsonObject(with: Data(request.utf8)) as? [String: Any] else {
                return tell(done, nil, "Idlebeat couldn't read that request")
            }
            if process?.isRunning != true {
                do { try start() } catch { return tell(done, nil, "Python 3 (Xcode's command-line tools) is needed to look at this Mac.") }
            }
            last += 1
            message["id"] = last
            waiting[last] = done
            do {
                try input?.write(contentsOf: try JSONSerialization.data(withJSONObject: message) + Data([10]))
            } catch { ended() }
        }
    }

    private func start() throws {
        let helper = Process(), requests = Pipe(), answers = Pipe()
        helper.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        helper.arguments = [Bundle.main.resourceURL!.appendingPathComponent("server/local.py").path]
        // Python's caches would change the app, and so break its signature.
        helper.environment = ProcessInfo.processInfo.environment.merging(["PYTHONDONTWRITEBYTECODE": "1"]) { _, new in new }
        helper.currentDirectoryURL = FileManager.default.homeDirectoryForCurrentUser
        helper.standardInput = requests
        helper.standardOutput = answers
        helper.standardError = FileHandle.nullDevice
        answers.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let bytes = handle.availableData
            if bytes.isEmpty { handle.readabilityHandler = nil }
            self?.queue.async { if helper === self?.process { bytes.isEmpty ? self?.ended() : self?.received(bytes) } }
        }
        try helper.run()
        process = helper
        input = requests.fileHandleForWriting
        buffer = Data()
        // A new helper knows nothing: tell it first where this Mac is shown.
        if !Sharing.servers.isEmpty, let data = try? JSONSerialization.data(withJSONObject: Sharing.message.merging(["id": 0]) { old, _ in old }) {
            try? input?.write(contentsOf: data + Data([10]))
        }
    }

    private func received(_ bytes: Data) {
        buffer.append(bytes)
        while let end = buffer.firstIndex(of: 10) {
            let line = Data(buffer[buffer.startIndex..<end])
            buffer.removeSubrange(buffer.startIndex...end)
            guard let id = (try? JSONSerialization.jsonObject(with: line) as? [String: Any])?["id"] as? Int,
                  let done = waiting.removeValue(forKey: id) else { continue }
            tell(done, String(decoding: line, as: UTF8.self), nil)
        }
    }

    private func ended() {
        process = nil
        input = nil
        for done in waiting.values { tell(done, nil, "Idlebeat's helper stopped. Try again.") }
        waiting = [:]
    }

    private func tell(_ done: @escaping (String?, String?) -> Void, _ answer: String?, _ error: String?) {
        DispatchQueue.main.async { done(answer, error) }
    }
}

struct Dashboard: NSViewRepresentable {
    let server: URL?
    var onReady: ((WKWebView) -> Void)? = nil

    final class Coordinator: NSObject, WKScriptMessageHandlerWithReply, WKNavigationDelegate {
        let server: URL?
        var onReady: ((WKWebView) -> Void)?
        init(_ server: URL?, _ onReady: ((WKWebView) -> Void)?) { self.server = server; self.onReady = onReady }

        func fromServer(_ message: WKScriptMessage) -> Bool {
            guard let server, message.frameInfo.isMainFrame, let u = message.frameInfo.request.url else { return false }
            return u.host == server.host && u.port == server.port && u.scheme == server.scheme
        }

        /// The page only asks: what this Mac sends anywhere is decided in a window of the app itself.
        func askToShare(_ server: String) -> Bool {
            let on = Sharing.on(server), alert = NSAlert()
            alert.messageText = on ? "Stop showing this Mac there?" : "Show this Mac in that server’s hierarchy?"
            alert.informativeText = on ? "The server no longer hears which agents run on this Mac."
                : "While Idlebeat is open, the server hears which agents run on this Mac: their titles, newest prompt, folder, model, account and state. Never their conversations."
            alert.addButton(withTitle: on ? "Stop showing" : "Show this Mac")
            alert.addButton(withTitle: "Cancel")
            guard alert.runModal() == .alertFirstButtonReturn else { return on }
            Sharing.set(server, !on)
            return !on
        }

        func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage,
                                   replyHandler: @escaping (Any?, String?) -> Void) {
            if message.name == "account" {
                guard fromServer(message), let server else { replyHandler(nil, "Not allowed"); return }
                Keys.set(server.absoluteString, (message.body as? String).flatMap { $0.isEmpty ? nil : $0 })
                replyHandler(true, nil); return
            }
            if message.name == "share" {
                guard fromServer(message), let server else { replyHandler(nil, "Not allowed"); return }
                replyHandler(askToShare(server.absoluteString), nil); return
            }
            if message.name == "copy", let text = message.body as? String, message.frameInfo.isMainFrame {
                NSPasteboard.general.clearContents()
                NSPasteboard.general.setString(text, forType: .string)
                replyHandler(true, nil); return
            }
            guard server == nil, message.frameInfo.isMainFrame, message.frameInfo.request.url?.isFileURL == true else {
                replyHandler(nil, "Local view required"); return
            }
            switch message.name {
            case "api":
                guard let request = message.body as? String else { replyHandler(nil, "Bad request"); return }
                Helper.shared.ask(request) { answer, error in replyHandler(answer, error) }
            case "reveal":
                guard let path = message.body as? String, FileManager.default.fileExists(atPath: path) else {
                    replyHandler(nil, "Folder not found"); return
                }
                NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)])
                replyHandler(true, nil)
            default: replyHandler(nil, "Unknown request")
            }
        }

        func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                     decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            let url = action.request.url
            if url?.absoluteString == "about:blank" { decisionHandler(.allow); return }
            if let server {
                let own = url?.host == server.host && url?.port == server.port && url?.scheme == server.scheme
                if own, let url, url.path.hasPrefix("/dl/") {
                    // Downloads and previews of files from agents: signed, short-lived links the browser can open.
                    NSWorkspace.shared.open(url)
                    decisionHandler(.cancel); return
                }
                decisionHandler(own ? .allow : .cancel)
            } else {
                decisionHandler(url?.isFileURL == true ? .allow : .cancel)
            }
        }
        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
            if let onReady { self.onReady = nil; onReady(webView) }
        }
        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
            guard (error as NSError).code != NSURLErrorCancelled else { return }
            let where_ = server.map { ($0.host ?? "") + ":" + String($0.port ?? 8840) } ?? ""
            let html = """
            <html><head><meta charset=utf-8><style>
            body{margin:0;height:100vh;display:grid;place-items:center;background:#0b0c0f;color:#f2f3f5;font:14px/1.5 -apple-system,system-ui,sans-serif}
            div{max-width:420px;padding:32px;border:1px solid #23272f;border-radius:16px;background:#121419}
            h2{margin:0 0 8px;font-size:20px;letter-spacing:-.02em}p{margin:0 0 10px;color:#9097a3}code{color:#c6f36b;font:12.5px ui-monospace,monospace}
            </style></head><body><div><h2>Can't reach \(where_)</h2>
            <p>Check that Tailscale is connected on this Mac and that the Idlebeat service is running on the server.</p>
            <p>Then press <code>⌘R</code> to reconnect.</p><p><code>\(error.localizedDescription.replacingOccurrences(of: "<", with: "&lt;"))</code></p></div></body></html>
            """
            webView.loadHTMLString(html, baseURL: nil)
        }
    }

    func makeCoordinator() -> Coordinator { Coordinator(server, onReady) }
    func makeNSView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        let ucc = config.userContentController
        if server == nil {
            for name in ["api", "reveal", "copy"] {
                ucc.addScriptMessageHandler(context.coordinator, contentWorld: .page, name: name)
            }
        } else if let server {
            for name in ["account", "copy", "share"] {
                ucc.addScriptMessageHandler(context.coordinator, contentWorld: .page, name: name)
            }
            // Give the page the key saved for this server, so it never asks again after the first sign-in.
            var key = Keys.get(server.absoluteString)
            if let snap = ProcessInfo.processInfo.environment["IDLEBEAT_SNAPSHOT_TOKEN"] { key = snap }
            if let key, let json = try? JSONSerialization.data(withJSONObject: [key]), let arr = String(data: json, encoding: .utf8) {
                let js = "try{if(!localStorage.getItem('account')&&!sessionStorage.getItem('account'))localStorage.setItem('account',\(arr)[0])}catch(e){}"
                ucc.addUserScript(WKUserScript(source: js, injectionTime: .atDocumentStart, forMainFrameOnly: true))
            }
        }
        if ProcessInfo.processInfo.environment["IDLEBEAT_SNAPSHOT"] != nil {
            // Snapshot windows are never on screen, where WebKit doesn't run CSS animations: show end states.
            let css = "*,*::before,*::after{animation-duration:0s!important;animation-delay:0s!important;transition:none!important}"
            ucc.addUserScript(WKUserScript(source: "document.addEventListener('DOMContentLoaded',()=>{const s=document.createElement('style');s.textContent='\(css)';document.head.append(s)})",
                                           injectionTime: .atDocumentStart, forMainFrameOnly: true))
        }
        let view = WKWebView(frame: .zero, configuration: config)
        view.setValue(false, forKey: "drawsBackground")
        view.underPageBackgroundColor = backdrop
        view.navigationDelegate = context.coordinator
        if let server { view.load(URLRequest(url: server)) }
        else {
            let dir = Bundle.main.resourceURL!.appendingPathComponent("web")
            view.loadFileURL(dir.appendingPathComponent("index.html"), allowingReadAccessTo: dir)
        }
        return view
    }
    func updateNSView(_ view: WKWebView, context: Context) {}
}

struct Server: Codable, Hashable { var url: String; var name: String }

final class Store: ObservableObject {
    @Published var servers: [Server] = [] { didSet { save() } }
    init() {
        let d = UserDefaults.standard
        // Up to 0.2.x the bundle id was dev.openvibes.agentmanager: bring its saved servers along once.
        if d.data(forKey: "serverList") == nil, let old = UserDefaults(suiteName: "dev.openvibes.agentmanager") {
            if let data = old.data(forKey: "serverList") { d.set(data, forKey: "serverList") }
            if let sel = old.string(forKey: "selected"), d.string(forKey: "selected") == nil { d.set(sel, forKey: "selected") }
        }
        if let data = d.data(forKey: "serverList"), let list = try? JSONDecoder().decode([Server].self, from: data) {
            servers = list
        } else if let old = d.string(forKey: "servers") {   // 0.1.0 kept bare URLs, one per line
            servers = old.split(separator: "\n").map { Server(url: String($0), name: URL(string: String($0))?.host ?? String($0)) }
        }
    }
    func save() { UserDefaults.standard.set(try? JSONEncoder().encode(servers), forKey: "serverList") }
}

struct Home: View {
    @StateObject private var store = Store()
    @AppStorage("selected") private var selected = "local"
    @State private var generation = UUID()
    @State private var adding = false
    @State private var address = ""
    @State private var name = ""
    @State private var key = ""
    @State private var error = ""
    let snapshot = ProcessInfo.processInfo.environment["IDLEBEAT_SNAPSHOT"]

    var current: Server? {
        if let s = ProcessInfo.processInfo.environment["IDLEBEAT_SNAPSHOT_SERVER"] { return Server(url: s, name: "Snapshot") }
        return store.servers.first { $0.url == selected }
    }

    var body: some View {
        NavigationSplitView {
            List(selection: $selected) {
                Section("Local") {
                    Label("This Mac", systemImage: "laptopcomputer").tag("local")
                }
                Section("Servers") {
                    ForEach(store.servers, id: \.url) { s in
                        Label { VStack(alignment: .leading, spacing: 1) {
                            Text(s.name)
                            Text(URL(string: s.url)?.host ?? s.url).font(.caption).foregroundStyle(.secondary)
                        } } icon: { Image(systemName: "server.rack") }
                        .tag(s.url).help(s.url)
                        .contextMenu {
                            Toggle("Show this Mac in its hierarchy", isOn: Binding(get: { Sharing.on(s.url) }, set: { Sharing.set(s.url, $0) }))
                                .disabled(Keys.get(s.url) == nil)
                            Divider()
                            Button("Forget saved key") { Keys.set(s.url, nil); generation = UUID() }
                            Button("Remove server", role: .destructive) {
                                if selected == s.url { selected = "local" }
                                Sharing.set(s.url, false)
                                Keys.set(s.url, nil)
                                store.servers.removeAll { $0.url == s.url }
                            }
                        }
                    }
                    Button { address = ""; name = ""; key = ""; error = ""; adding = true } label: {
                        Label("Add server…", systemImage: "plus")
                    }.buttonStyle(.plain).foregroundStyle(.secondary)
                }
            }
            .navigationSplitViewColumnWidth(min: 190, ideal: 220)
        } detail: {
            Dashboard(server: current.flatMap { URL(string: $0.url) }, onReady: snapshot.map { path in { view in
                if let js = ProcessInfo.processInfo.environment["IDLEBEAT_SNAPSHOT_JS"] {
                    DispatchQueue.main.asyncAfter(deadline: .now() + 2) { view.evaluateJavaScript(js) }
                }
                DispatchQueue.main.asyncAfter(deadline: .now() + 3.5) {
                    view.takeSnapshot(with: nil) { image, _ in
                        if let image, let tiff = image.tiffRepresentation, let rep = NSBitmapImageRep(data: tiff),
                           let png = rep.representation(using: .png, properties: [:]) {
                            try? png.write(to: URL(fileURLWithPath: path))
                        }
                        NSApp.terminate(nil)
                    }
                }
            } })
            .id((current?.url ?? "local") + generation.uuidString)
            .background(Color(nsColor: backdrop))
            .navigationTitle(current?.name ?? "This Mac")
            .toolbar {
                Button { generation = UUID() } label: { Label("Reconnect", systemImage: "arrow.clockwise") }
                    .keyboardShortcut("r", modifiers: .command).help("Reload (⌘R)")
            }
        }
        .onAppear {
            if selected != "local" && current == nil { selected = "local" }
            if snapshot == nil, !Sharing.servers.isEmpty { Sharing.begin() }
        }
        .sheet(isPresented: $adding) {
            VStack(alignment: .leading, spacing: 14) {
                Text("Add a server").font(.title2.bold())
                Text("A machine running the Idlebeat service, reached over Tailscale.").foregroundStyle(.secondary)
                Form {
                    TextField("Address", text: $address, prompt: Text("100.x.y.z:8840"))
                    TextField("Name", text: $name, prompt: Text("Home server"))
                    SecureField("Account key", text: $key, prompt: Text("Optional, or sign in on the page"))
                }
                if !error.isEmpty { Text(error).foregroundStyle(.red) }
                HStack {
                    Spacer()
                    Button("Cancel") { adding = false }.keyboardShortcut(.cancelAction)
                    Button("Add") {
                        guard let url = serverURL(address) else { error = "Use the server's Tailscale IPv4 address (100.64.0.0/10), with an optional port."; return }
                        let id = url.absoluteString
                        let label = name.trimmingCharacters(in: .whitespaces)
                        if let i = store.servers.firstIndex(where: { $0.url == id }) {
                            if !label.isEmpty { store.servers[i].name = label }
                        } else {
                            store.servers.append(Server(url: id, name: label.isEmpty ? (url.host ?? id) : label))
                        }
                        let k = key.trimmingCharacters(in: .whitespacesAndNewlines)
                        if !k.isEmpty { Keys.set(id, k) }
                        selected = id; generation = UUID(); adding = false
                    }.keyboardShortcut(.defaultAction)
                }
            }.padding(24).frame(width: 440)
        }
    }
}

@main struct Idlebeat: App {
    var body: some Scene {
        WindowGroup("Idlebeat") {
            Home().frame(minWidth: 760, minHeight: 500).preferredColorScheme(.dark)
                .background(WindowLook())
        }
        .defaultSize(width: 1180, height: 760)
        .windowToolbarStyle(.unified)
    }
}

/// Dark window background so nothing flashes white while a page loads.
struct WindowLook: NSViewRepresentable {
    func makeNSView(context: Context) -> NSView {
        let v = NSView()
        DispatchQueue.main.async {
            v.window?.backgroundColor = backdrop
            if let s = ProcessInfo.processInfo.environment["IDLEBEAT_SNAPSHOT_SIZE"] {
                let p = s.split(separator: "x").compactMap { Double($0) }
                if p.count == 2 { v.window?.setContentSize(NSSize(width: p[0], height: p[1])) }
            }
        }
        return v
    }
    func updateNSView(_ nsView: NSView, context: Context) {}
}

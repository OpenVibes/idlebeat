import SwiftUI
import WebKit

let tools = ["claude", "codex", "gemini", "agy"]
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

func shellQuote(_ s: String) -> String { "'" + s.replacingOccurrences(of: "'", with: "'\\''") + "'" }
func appleScriptString(_ s: String) -> String {
    "\"" + s.replacingOccurrences(of: "\\", with: "\\\\").replacingOccurrences(of: "\"", with: "\\\"") + "\""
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

        func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage,
                                   replyHandler: @escaping (Any?, String?) -> Void) {
            if message.name == "account" {
                guard fromServer(message), let server else { replyHandler(nil, "Not allowed"); return }
                Keys.set(server.absoluteString, (message.body as? String).flatMap { $0.isEmpty ? nil : $0 })
                replyHandler(true, nil); return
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
            case "startAgent": startAgent(message.body, replyHandler)
            case "reveal":
                guard let path = message.body as? String, FileManager.default.fileExists(atPath: path) else {
                    replyHandler(nil, "Folder not found"); return
                }
                NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)])
                replyHandler(true, nil)
            default: inventory(replyHandler)
            }
        }

        func startAgent(_ body: Any, _ replyHandler: @escaping (Any?, String?) -> Void) {
            let payload = body as? [String: Any] ?? [:]
            guard let tool = payload["provider"] as? String ?? body as? String, tools.contains(tool) else {
                replyHandler(nil, "Unknown CLI"); return
            }
            var folder = (payload["cwd"] as? String ?? "~/Desktop").trimmingCharacters(in: .whitespaces)
            if folder.isEmpty { folder = "~" }
            folder = (folder as NSString).expandingTildeInPath
            var isDir: ObjCBool = false
            guard FileManager.default.fileExists(atPath: folder, isDirectory: &isDir), isDir.boolValue else {
                replyHandler(nil, "That folder doesn't exist on this Mac"); return
            }
            let command = "cd " + shellQuote(folder) + " && " + tool
            let proc = Process()
            proc.executableURL = URL(fileURLWithPath: "/usr/bin/osascript")
            proc.arguments = ["-e", "tell application \"Terminal\" to do script " + appleScriptString(command),
                              "-e", "tell application \"Terminal\" to activate"]
            proc.standardOutput = FileHandle.nullDevice
            proc.standardError = FileHandle.nullDevice
            proc.terminationHandler = { task in
                DispatchQueue.main.async {
                    if task.terminationStatus == 0 { replyHandler(true, nil) }
                    else { replyHandler(nil, "Terminal didn't open. Allow Idlebeat to control Terminal in System Settings → Privacy & Security → Automation.") }
                }
            }
            do { try proc.run() } catch { replyHandler(nil, error.localizedDescription) }
        }

        func inventory(_ replyHandler: @escaping (Any?, String?) -> Void) {
            let script = Bundle.main.resourceURL!.appendingPathComponent("discovery.py")
            DispatchQueue.global(qos: .utility).async {
                let proc = Process(), pipe = Pipe()
                proc.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
                proc.arguments = [script.path]
                proc.standardOutput = pipe
                proc.standardError = FileHandle.nullDevice
                do {
                    try proc.run()
                    let bytes = pipe.fileHandleForReading.readDataToEndOfFile()
                    proc.waitUntilExit()
                    guard proc.terminationStatus == 0 else { throw CocoaError(.fileReadUnknown) }
                    let result = try JSONSerialization.jsonObject(with: bytes)
                    DispatchQueue.main.async { replyHandler(result, nil) }
                } catch {
                    DispatchQueue.main.async { replyHandler(nil, "Could not read this Mac's processes. Check that Python 3 (Xcode command-line tools) is installed.") }
                }
            }
        }

        func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                     decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            let url = action.request.url
            if url?.absoluteString == "about:blank" { decisionHandler(.allow); return }
            if let server {
                decisionHandler(url?.host == server.host && url?.port == server.port && url?.scheme == server.scheme ? .allow : .cancel)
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
            for name in ["inventory", "startAgent", "reveal", "copy"] {
                ucc.addScriptMessageHandler(context.coordinator, contentWorld: .page, name: name)
            }
        } else if let server {
            for name in ["account", "copy"] {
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
                            Button("Forget saved key") { Keys.set(s.url, nil); generation = UUID() }
                            Button("Remove server", role: .destructive) {
                                if selected == s.url { selected = "local" }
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

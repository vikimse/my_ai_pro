import SwiftUI
import AppKit

private let accent = Color(red: 0.32, green: 0.31, blue: 0.78)
private let green = Color(red: 0.07, green: 0.65, blue: 0.49)

struct Brand: View {
    var body: some View {
        ZStack {
            RoundedRectangle(cornerRadius: 12).fill(accent.gradient)
            Image(systemName: "chart.line.uptrend.xyaxis")
                .font(.system(size: 21, weight: .bold)).foregroundStyle(.white)
        }.frame(width: 40, height: 40)
    }
}

struct Reply: Decodable {
    let text: String
    var kind: String = "message"
    var options: [String] = []
    var count: Int?
    var action: String?
    var symbol: String?
    var name, operation, state, commit: String?
    var stages: [String]?
    var stage, seconds, before, after: Int?
    var dashboard, workflow: String?
}

struct Message: Identifiable {
    let id = UUID()
    let time = Date()
    var reply: Reply
    var mine = false
}

@MainActor
final class Conversation: ObservableObject {
    @Published var messages = [Message(reply: Reply(
        text: "Add or remove one stock by name or symbol. I’ll ask you to confirm before changing your holdings. You can also ask “Is it done?” or tell me which stock still appears.",
        kind: "intro"))]
    @Published var status = "Connecting…"
    @Published var count: Int?
    @Published var online = false
    @Published var busy = false
    @Published var dashboard: URL?
    @Published var changing = false
    @Published var draft = ""
    private var worker: Process?
    private var input: Pipe?
    private var output: Pipe?
    private var buffer = Data()

    func start() {
        guard worker == nil else { return }
        guard let path = Bundle.main.object(forInfoDictionaryKey: "ProjectRoot") as? String else {
            disconnected()
            return
        }
        let root = URL(fileURLWithPath: path)
        let process = Process()
        process.currentDirectoryURL = root
        process.executableURL = root.appendingPathComponent(".venv/bin/python")
        process.arguments = ["-u", "-m", "src.chatbot"]
        let stdin = Pipe(), stdout = Pipe()
        process.standardInput = stdin
        process.standardOutput = stdout
        process.standardError = FileHandle.nullDevice
        self.input = stdin
        self.output = stdout
        self.worker = process
        stdout.fileHandleForReading.readabilityHandler = { [weak self] file in
            let chunk = file.availableData
            if chunk.isEmpty { file.readabilityHandler = nil }
            DispatchQueue.main.async {
                if chunk.isEmpty { self?.disconnected() }
                else { self?.receive(chunk) }
            }
        }
        do { try process.run() } catch { disconnected() }
    }

    private func disconnected() {
        output?.fileHandleForReading.readabilityHandler = nil
        input = nil
        output = nil
        worker = nil
        busy = false
        online = false
        changing = false
        status = "Disconnected"
        if let index = messages.lastIndex(where: { $0.reply.kind == "workflow" }),
           ["running","waiting"].contains(messages[index].reply.state) {
            messages[index].reply.state = "delayed"
        }
        messages.append(Message(reply: Reply(text: "I lost the local connection. Check the MyStock Dashboard installation and reopen the app. Check the dashboard before repeating a confirmed change.", kind: "notice")))
    }

    private func receive(_ chunk: Data) {
        buffer.append(chunk)
        while let end = buffer.firstIndex(of: 10) {
            let data = Data(buffer[..<end])
            buffer.removeSubrange(...end)
            guard let reply = try? JSONDecoder().decode(Reply.self, from: data) else {
                disconnected()
                return
            }
            count = reply.count
            online = true
            if reply.kind == "ready", let url = reply.dashboard {
                dashboard = URL(string:url)
            }
            busy = reply.kind == "progress"
            if reply.kind == "workflow" {
                changing = reply.state == "running" || reply.state == "waiting"
                if let index = messages.lastIndex(where: { $0.reply.operation == reply.operation }) {
                    messages[index].reply = reply
                } else {
                    messages.append(Message(reply:reply))
                }
            } else if reply.kind != "ready" {
                messages.append(Message(reply:reply))
            }
            status = changing ? "Updating portfolio…" : busy ? "Checking…" : "Connected"
        }
    }

    func send(_ value: String) {
        let text = value.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, online, !busy, let pipe = input,
              var data = try? JSONEncoder().encode(text) else { return }
        data.append(10)
        busy = true
        status = "Checking…"
        messages.append(Message(reply: Reply(text: text), mine: true))
        draft = ""
        do { try pipe.fileHandleForWriting.write(contentsOf: data) }
        catch { disconnected() }
    }
}

struct ChatView: View {
    @ObservedObject var chat: Conversation
    @Environment(\.colorScheme) private var scheme
    @FocusState private var typing: Bool
    private var surface: Color { scheme == .dark ? Color(white: 0.17) : .white }
    private var canvas: Color { scheme == .dark ? Color(white: 0.115) : Color(red:0.96,green:0.965,blue:0.985) }
    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 12) {
                Brand()
                VStack(alignment: .leading,spacing: 4) {
                    Text("MyStock Dashboard").font(.system(size: 18,weight: .bold))
                    HStack(spacing: 5) {
                        Circle().fill(chat.online ? green : .secondary).frame(width: 7,height: 7)
                        Text(chat.status)
                        if let n = chat.count { Text("·  \(n) holdings") }
                    }.foregroundStyle(.secondary).font(.system(size: 12))
                }
                Spacer()
                if let url = chat.dashboard {
                    Link(destination:url) {
                        Label("Open dashboard",systemImage:"arrow.up.right.square")
                    }.foregroundStyle(scheme == .dark ? .white : accent)
                }
            }.padding(.horizontal,24).padding(.vertical,16).background(surface)
            Divider()
            ScrollViewReader { proxy in
                ScrollView {
                    VStack(spacing: 18) {
                        Text(Date.now, format: .dateTime.weekday(.wide).day().month(.wide))
                            .font(.system(size: 12,weight:.medium)).foregroundStyle(.secondary)
                        ForEach(chat.messages) { message in
                            messageView(message).id(message.id)
                        }
                        if chat.busy {
                            HStack {
                                ProgressView().controlSize(.small)
                                Text("Checking…").font(.callout).foregroundStyle(.secondary)
                                Spacer()
                            }.padding(.leading,40)
                        }
                        Color.clear.frame(height: 2).id("bottom")
                    }.padding(.horizontal,24).padding(.vertical,20)
                }.onChange(of: chat.messages.count) { _,_ in
                    DispatchQueue.main.async {
                        withAnimation(.easeOut(duration: 0.2)) { proxy.scrollTo("bottom",anchor:.bottom) }
                    }
                }
            }.background(canvas)
            Divider()
            VStack(alignment:.leading,spacing:12) {
                HStack(spacing:10) {
                    ForEach(["Add","Remove"],id:\.self) { op in
                        Button {
                            chat.draft = op + " "
                            typing = true
                        } label: {
                            Label(op + " stock", systemImage: op == "Add" ? "plus.circle" : "minus.circle")
                                .font(.system(size:13,weight:.medium))
                                .padding(.horizontal,12).padding(.vertical,7)
                                .background(accent.opacity(0.1),in:Capsule())
                        }.buttonStyle(.plain).disabled(!chat.online || chat.busy || chat.changing)
                    }
                    ForEach(["Check status","My holdings"], id:\.self) { title in
                        Button(title) { chat.send(title) }
                            .buttonStyle(.plain).foregroundStyle(scheme == .dark ? .white : accent)
                            .disabled(!chat.online || chat.busy)
                    }
                    Spacer()
                    if chat.messages.last?.reply.kind == "choices" {
                        Button("Cancel") { chat.send("Cancel") }.buttonStyle(.plain)
                    }
                }
                HStack(spacing:12) {
                    TextField("Message MyStock Dashboard…",text:$chat.draft)
                        .textFieldStyle(.plain).font(.system(size:15))
                        .focused($typing).disabled(!chat.online)
                        .onSubmit { chat.send(chat.draft) }
                    Button { chat.send(chat.draft) } label: {
                        Image(systemName:"paperplane.fill").font(.system(size:15))
                            .foregroundStyle(.white).frame(width:35,height:35)
                            .background(accent,in:RoundedRectangle(cornerRadius:10))
                    }.buttonStyle(.plain).help("Send message").accessibilityLabel("Send")
                        .disabled(!chat.online || chat.busy || chat.draft.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty)
                }.padding(.leading,15).padding(.trailing,8).padding(.vertical,8)
                    .background(surface,in:RoundedRectangle(cornerRadius:14))
                    .overlay(RoundedRectangle(cornerRadius:14).stroke(typing ? accent : Color.secondary.opacity(0.32),lineWidth:1.5))
            }.padding(.horizontal,24).padding(.vertical,16).background(surface)
        }
        .frame(minWidth:570,minHeight:570)
        .onChange(of: chat.online) { _,connected in if connected { typing = true } }

    }

    @ViewBuilder private func messageView(_ item: Message) -> some View {
        let r = item.reply
        let active = item.id == chat.messages.last?.id && !chat.busy && chat.online
        let remove = r.action == "remove"
        HStack(alignment:.top,spacing:10) {
            if item.mine { Spacer(minLength:56) }
            else {
                Image(systemName:"chart.line.uptrend.xyaxis")
                    .font(.system(size:14,weight:.bold)).foregroundStyle(.white)
                    .frame(width:30,height:30).background(accent,in:Circle())
            }
            VStack(alignment:item.mine ? .trailing : .leading,spacing:6) {
                HStack(spacing:7) {
                    Text(item.mine ? "You" : "MyStock Dashboard").fontWeight(.semibold)
                    Text(item.time,style:.time).foregroundStyle(.secondary)
                }.font(.system(size:12))
                VStack(alignment:.leading,spacing:10) {
                    if r.kind == "intro" {
                        Text("How can I help with your portfolio?").font(.system(size:17,weight:.semibold))
                    }
                    if r.kind == "confirm", let code=r.symbol {
                        Label(code,systemImage:remove ? "minus.circle.fill" : "plus.circle.fill")
                            .font(.system(size:13,weight:.bold))
                            .foregroundStyle(remove ? Color.red : green)
                    }
                    if r.kind == "workflow" {
                        WorkflowCard(event:r, started:item.time)
                    } else {
                        Text(r.text).font(.system(size:15)).lineSpacing(3)
                            .textSelection(.enabled).fixedSize(horizontal:false,vertical:true)
                        if r.dashboard != nil || r.workflow != nil {
                            HStack(spacing:18) {
                                if let link = r.dashboard, let url = URL(string:link),
                                   url.scheme=="https", url.host?.hasSuffix(".github.io")==true {
                                    Link("Open dashboard",destination:url)
                                }
                                if let link = r.workflow, let url = URL(string:link),
                                    url.scheme=="https", url.host=="github.com" {
                                    Link("View workflow",destination:url)
                                }
                            }.foregroundStyle(scheme == .dark ? .white : accent)
                        }
                    }
                    if active && r.kind == "confirm" {
                        Divider()
                        Text("Confirming updates your portfolio and pushes the change to your public GitHub repository.")
                            .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
                        HStack(spacing:10) {
                            Button(remove ? "Yes, remove" : "Yes, add") { chat.send("Yes") }
                                .buttonStyle(.borderedProminent).tint(remove ? .red : accent)
                            Button("Cancel") { chat.send("Cancel") }.buttonStyle(.bordered)
                        }.controlSize(.large)
                    }
                    if active && r.kind == "choices" {
                        ForEach(r.options,id:\.self) { option in
                            Button { chat.send(option) } label: {
                                HStack { Text(option).multilineTextAlignment(.leading); Spacer(); Image(systemName:"chevron.right") }
                                    .padding(10).background(accent.opacity(0.09),in:RoundedRectangle(cornerRadius:9))
                            }.buttonStyle(.plain)
                        }
                    }
                }.padding(.horizontal,16).padding(.vertical,13)
                    .foregroundStyle(item.mine ? Color.white : .primary)
                    .background(item.mine ? accent : surface,in:RoundedRectangle(cornerRadius:15))
                    .overlay(RoundedRectangle(cornerRadius:15).stroke(Color.secondary.opacity(0.10)))
                    .shadow(color:.black.opacity(0.025),radius:3,y:2)
                    .frame(maxWidth:490,alignment:item.mine ? .trailing : .leading)
            }
            if !item.mine { Spacer(minLength:32) }
        }.frame(maxWidth:.infinity,alignment:item.mine ? .trailing : .leading)
    }
}

@main
struct MyStockDashboard: App {
    @StateObject var chat = Conversation()
    var body: some Scene {
        Window("MyStock Dashboard",id:"chat") {
            ChatView(chat:chat)
                .onAppear {
                    NSApp.setActivationPolicy(.regular)
                    NSApp.activate(ignoringOtherApps:true)
                    chat.start()
                }
        }.defaultSize(width:735,height:785)
    }
}

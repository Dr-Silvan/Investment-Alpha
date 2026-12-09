import SwiftUI
import Security
import LocalAuthentication
import Darwin

struct BriefingArchive:Codable,Equatable {let session:String;let headline:String;let body:String}
struct BriefingState:Codable,Equatable {
    let history:[BriefingArchive]?
    let enabled:Bool;let telegram:Bool;let monthlyLimit:Int;let status:String
    let session:String;let headline:String;let summary:String;let body:String;let generatedAt:String;let estimatedCost:Double
}
enum BriefingKeyFile {
    static var directory:URL {
        FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/PulseDesk/secrets")
    }
    static var file:URL {directory.appendingPathComponent("openai-api-key")}
    static func exists()->Bool {FileManager.default.fileExists(atPath:file.path)}
    static func save(_ value:String)throws {
        let fm=FileManager.default
        try fm.createDirectory(at:directory,withIntermediateDirectories:true,attributes:[.posixPermissions:0o700])
        try fm.setAttributes([.posixPermissions:0o700],ofItemAtPath:directory.path)
        let temporary=directory.appendingPathComponent(UUID().uuidString)
        let fd=Darwin.open(temporary.path,O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW,0o600)
        guard fd >= 0 else {throw NSError(domain:NSPOSIXErrorDomain,code:Int(errno))}
        defer {Darwin.close(fd);try? fm.removeItem(at:temporary)}
        let bytes=Array(value.utf8)
        let count=bytes.withUnsafeBytes {Darwin.write(fd,$0.baseAddress,bytes.count)}
        guard count==bytes.count,fsync(fd)==0 else {throw NSError(domain:NSPOSIXErrorDomain,code:Int(errno))}
        guard rename(temporary.path,file.path)==0 else {throw NSError(domain:NSPOSIXErrorDomain,code:Int(errno))}
    }
    static func remove()throws {
        if exists() {try FileManager.default.removeItem(at:file)}
    }
}
struct MarketLetterCard:View {
    let letter:BriefingState?
    let settings:()->Void
    let refresh:()->Void
    let busy:Bool
    @State private var expanded=false
    var body:some View {
        VStack(alignment:.leading,spacing:9) {
            HStack {
                Image(systemName:"envelope.badge.shield.half.filled").foregroundStyle(Desk.yellow)
                Text("오늘의 시장 편지").font(.system(size:14,weight:.semibold,design:.serif))
                Spacer()
                Text(letter?.enabled==true ? "자동 브리핑 켜짐":"자동 브리핑 꺼짐").font(.system(size:11)).foregroundStyle(Desk.muted)
                Button(action:settings){Image(systemName:"gearshape")}.buttonStyle(.plain).accessibilityLabel("브리핑 설정")
            }
            Button(action:{expanded=true;refresh()}) {
                Label(busy ? "브리핑 확인 중…":"브리핑 다시 확인",systemImage:"arrow.clockwise")
            }.disabled(busy)
            Text("저장된 편지는 바로 열고, 없으면 최신 마감 기준으로 새로 만듭니다.").font(.caption).foregroundStyle(Desk.muted)
            if let letter=letter,!letter.headline.isEmpty {
                Text(letter.session+" · "+letter.headline).font(.system(size:12,weight:.semibold))
                Text(letter.summary).font(.system(size:11)).lineLimit(3)
                DisclosureGroup("시장 편지 펼치기 · 뉴스·일정·출처",isExpanded:$expanded) {
                    ScrollView {Text((try? AttributedString(markdown:letter.body,options:.init(interpretedSyntax:.inlineOnlyPreservingWhitespace))) ?? AttributedString(letter.body))
                        .font(.system(size:12))
                        .lineSpacing(5)
                        .frame(maxWidth:.infinity,alignment:.leading)
                        .textSelection(.enabled)}
                        .frame(maxHeight:330)
                    Text("AI 요약 · 생성 "+letter.generatedAt+String(format:" · 예상 API $%.3f",letter.estimatedCost)).font(.system(size:10)).foregroundStyle(Desk.muted)
                }.font(.system(size:11))
            } else {
                Text(letter?.status ?? "설정에서 API 키를 저장하고 브리핑을 켜주세요.").font(.system(size:11)).foregroundStyle(Desk.muted)
            }
            if let letter=letter,!letter.headline.isEmpty {Text(letter.status).font(.system(size:11)).foregroundStyle(Desk.muted)}
            if let history=letter?.history,!history.isEmpty {
                DisclosureGroup("이전 시장 편지 · "+String(history.count)+"건") {
                    ScrollView {
                        VStack(alignment:.leading,spacing:14) {
                            ForEach(history,id:\.session) { item in
                                DisclosureGroup(item.session+" · "+item.headline) {
                                    Text((try? AttributedString(markdown:item.body,options:.init(interpretedSyntax:.inlineOnlyPreservingWhitespace))) ?? AttributedString(item.body)).textSelection(.enabled).font(.system(size:12))
                                }
                            }
                        }
                    }.frame(maxHeight:400)
                }.font(.system(size:11))
            }
        }.padding(14).background(Desk.sheet.opacity(0.85)).overlay(Rectangle().stroke(Desk.line,lineWidth:1))
    }
}
struct BriefingSettings:View {
    @ObservedObject var model:DeskModel
    @Environment(\.dismiss) private var dismiss
    @State private var secret=""
    @State private var saved=false
    @State private var feedback=""
    var body:some View {
        VStack(alignment:.leading,spacing:17) {
            HStack{Image(systemName:"gearshape");Text("설정 · 오늘의 시장 편지").font(.title2);Spacer();Button("접어 두기"){dismiss()}}
            Text("무료 뉴스와 공식 일정을 하루 한 번 읽고, 내 감시 종목에 맞춘 편지를 작성합니다.").font(.callout)
            Toggle("AI 브리핑 생성",isOn:Binding(get:{model.data?.briefing?.enabled ?? false},set:{model.command(["briefing","enabled="+($0 ? "on":"off")])})).disabled(model.busy || !saved)
            Toggle("시장 편지를 텔레그램으로 받기",isOn:Binding(get:{model.data?.briefing?.telegram ?? true},set:{model.command(["briefing","telegram="+($0 ? "on":"off")])})).disabled(model.busy)
            Text("앱 상단의 전체 알림을 끄면 텔레그램 발송도 멈춥니다. 편지는 앱에 보관됩니다.").font(.caption).foregroundStyle(Desk.muted)
            Divider()
            Text("OpenAI API 키 · 이 Mac에 저장").font(.headline)
            Text("키는 본인 계정만 읽을 수 있는 로컬 파일에 저장됩니다. iCloud 기록 보관과 앱 배포에는 포함하지 않습니다.").font(.caption).foregroundStyle(Desk.muted)
            SecureField(saved ? "새 키를 입력하면 교체합니다":"API 키 입력",text:$secret).textFieldStyle(.roundedBorder)
            HStack {
                Button("키 저장") {
                    let value=secret.trimmingCharacters(in:.whitespacesAndNewlines)
                    guard value.hasPrefix("sk-"),value.count>20 else {feedback="API 키 형식을 확인해주세요.";return}
                    do {try BriefingKeyFile.save(value);secret="";saved=true;feedback="이 Mac에 저장했습니다. 다음 자동 브리핑부터 사용합니다.";model.command(["briefing-key-check"])}
                    catch {feedback="키 저장 실패: "+error.localizedDescription}
                }.disabled(secret.isEmpty || model.previewPath != nil)
                Button("키 삭제") {
                    do {try BriefingKeyFile.remove();secret="";saved=false;model.command(["briefing","enabled=off"]);feedback="키를 삭제하고 브리핑을 껐습니다."}
                    catch {feedback="키 삭제 실패: "+error.localizedDescription}
                }.disabled(!saved || model.previewPath != nil)
                Text(saved ? "키 저장됨":"키 없음").font(.caption).foregroundStyle(Desk.muted)
            }
            if !feedback.isEmpty {Text(feedback).font(.caption).foregroundStyle(Desk.green)}
            Picker("월 API 예산 (USD)",selection:Binding(get:{model.data?.briefing?.monthlyLimit ?? 5},set:{model.command(["briefing","monthlyLimit=\($0)"])})) {
                Text("$5").tag(5);Text("$10").tag(10);Text("$20").tag(20)
            }.disabled(model.busy)
            Text("GPT-5.4 mini · 정규장 종료 2시간 후 · 거래일당 1회\n유료 본문·차단된 기사는 건너뜁니다. 실패한 AI 요청은 당일 반복하지 않습니다.\n공개 뉴스 발췌·감시 티커·계산된 시장 자료를 OpenAI에 전송합니다.\nChatGPT 구독과 별도로 API 비용이 발생합니다. 맥이 잠들면 실행 가능한 때 처리합니다.").font(.caption).lineSpacing(4).foregroundStyle(Desk.muted)
            if let status=model.data?.briefing?.status {Text(status).font(.caption)}
            if !model.notice.isEmpty {Text(model.notice).font(.caption).foregroundStyle(Desk.green)}
            if !model.error.isEmpty {Text(model.error).font(.caption).foregroundStyle(Desk.red)}
        }.padding(28).frame(width:580).background(Desk.sheet).foregroundStyle(Desk.ink)
            .onAppear{saved=BriefingKeyFile.exists()}
    }
}

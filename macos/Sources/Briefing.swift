import SwiftUI
import Security
import LocalAuthentication

struct BriefingState:Codable,Equatable {
    let enabled:Bool;let telegram:Bool;let monthlyLimit:Int;let status:String
    let session:String;let headline:String;let summary:String;let body:String;let generatedAt:String;let estimatedCost:Double
}
enum BriefingKeychain {
    static let query:[String:Any]=[kSecClass as String:kSecClassGenericPassword,kSecAttrService as String:"local.PulseDesk.OpenAI",kSecAttrAccount as String:"daily-briefing"]
    static func exists()->Bool {
        var q=query;q[kSecReturnAttributes as String]=true
        let context=LAContext();context.interactionNotAllowed=true;q[kSecUseAuthenticationContext as String]=context
        return SecItemCopyMatching(q as CFDictionary,nil)==errSecSuccess
    }
    static func save(_ value:String)throws {
        let data=Data(value.utf8)
        let status=SecItemUpdate(query as CFDictionary,[kSecValueData as String:data] as CFDictionary)
        if status==errSecItemNotFound {
            var q=query;q[kSecValueData as String]=data
            let added=SecItemAdd(q as CFDictionary,nil)
            guard added==errSecSuccess else {throw NSError(domain:NSOSStatusErrorDomain,code:Int(added))}
        } else if status != errSecSuccess {throw NSError(domain:NSOSStatusErrorDomain,code:Int(status))}
    }
    static func remove()throws {
        let result=SecItemDelete(query as CFDictionary)
        if result != errSecSuccess && result != errSecItemNotFound {throw NSError(domain:NSOSStatusErrorDomain,code:Int(result))}
    }
}
struct MarketLetterCard:View {
    let letter:BriefingState?
    let settings:()->Void
    @State private var expanded=false
    var body:some View {
        VStack(alignment:.leading,spacing:9) {
            HStack {
                Image(systemName:"envelope.badge.shield.half.filled").foregroundStyle(Desk.yellow)
                Text("오늘의 시장 편지").font(.system(size:14,weight:.semibold,design:.serif))
                Spacer()
                Text(letter?.enabled==true ? "자동 브리핑 켜짐":"자동 브리핑 꺼짐").font(.system(size:10)).foregroundStyle(Desk.muted)
                Button(action:settings){Image(systemName:"gearshape")}.buttonStyle(.plain).accessibilityLabel("브리핑 설정")
            }
            if let letter=letter,!letter.headline.isEmpty {
                Text(letter.session+" · "+letter.headline).font(.system(size:12,weight:.semibold))
                Text(letter.summary).font(.system(size:11)).lineLimit(3)
                DisclosureGroup("시장 편지 펼치기 · 뉴스·일정·출처",isExpanded:$expanded) {
                    ScrollView {Text((try? AttributedString(markdown:letter.body,options:.init(interpretedSyntax:.inlineOnlyPreservingWhitespace))) ?? AttributedString(letter.body)).font(.system(size:12)).lineSpacing(5).frame(maxWidth:.infinity,alignment:.leading).textSelection(.enabled)}.frame(maxHeight:330)
                    Text("AI 요약 · 생성 "+letter.generatedAt+String(format:" · 예상 API $%.3f",letter.estimatedCost)).font(.system(size:9)).foregroundStyle(Desk.muted)
                }.font(.system(size:11))
            } else {
                Text(letter?.status ?? "설정에서 API 키를 저장하고 브리핑을 켜주세요.").font(.system(size:11)).foregroundStyle(Desk.muted)
            }
            if let letter=letter,!letter.headline.isEmpty {Text(letter.status).font(.system(size:10)).foregroundStyle(Desk.muted)}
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
            Text("OpenAI API 키 · macOS 키체인 보관").font(.headline)
            SecureField(saved ? "새 키를 입력하면 교체합니다":"API 키 입력",text:$secret).textFieldStyle(.roundedBorder)
            HStack {
                Button("키 저장") {
                    let value=secret.trimmingCharacters(in:.whitespacesAndNewlines)
                    guard value.hasPrefix("sk-"),value.count>20 else {feedback="API 키 형식을 확인해주세요.";return}
                    do {try BriefingKeychain.save(value);secret="";saved=true;feedback="키체인에 저장했습니다. macOS 접근 요청이 나오면 허용해주세요.";model.command(["briefing-key-check"])}
                    catch {feedback="키체인 저장 실패: "+error.localizedDescription}
                }.disabled(secret.isEmpty || model.previewPath != nil)
                Button("키 삭제") {
                    do {try BriefingKeychain.remove();secret="";saved=false;model.command(["briefing","enabled=off"]);feedback="키를 삭제하고 브리핑을 껐습니다."}
                    catch {feedback="키체인 삭제 실패: "+error.localizedDescription}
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
            .onAppear{saved=BriefingKeychain.exists()}
    }
}

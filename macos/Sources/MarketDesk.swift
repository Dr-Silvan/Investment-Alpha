import SwiftUI
import AppKit

extension Color {
    init(hex: UInt32) { self.init(.sRGB, red: Double((hex >> 16) & 255)/255, green: Double((hex >> 8) & 255)/255, blue: Double(hex & 255)/255, opacity: 1) }
}
enum Desk {
    static let timber=Color(hex:0x483B2E), timberLine=Color(hex:0x71604A), parchment=Color(hex:0xE8DCBC)
    static let ink=Color(hex:0x292F25), wood=Color(hex:0x252D23), paper=Color(hex:0xDDD2B8), sheet=Color(hex:0xF4ECD8), muted=Color(hex:0x606553), line=Color(hex:0xC5C1AF), green=Color(hex:0x365D44), yellow=Color(hex:0x805E1B), red=Color(hex:0x874C40)
}
struct Stock: Codable, Equatable, Identifiable {
    var id:String {symbol}; let symbol:String; let active:Bool; let addedAt:String; let removedAt:String; let status:String; let error:String
}
struct Signal: Codable, Equatable, Identifiable {
    let id:String; let ticker:String; let session:String; let kind:String; let body:String; let origin:String; let observedAt:String; let delivery:String
    let supplementalContext:String?
    let harmonicNarrative:String?
    let harmonicDetails:String?
    let supplementalDetails:String?
    let supplementalSummary:String?
    let recordScope:String?
    let evidenceOrigin:String?
    let evidenceVersion:String?
    let evidenceSession:String?
    let evidenceComputedAt:String?
    let marketSummary:String?
    let marketSession:String?
    let marketDetails:String?
    var buy:Bool {kind=="BUY_CANDIDATE" || kind=="HARMONIC_BUY_CANDIDATE"}
    var label:String {buy ? "매수 후보" : "의심"}
    var recalculated:Bool {["rule_recalculated","historical_replay","manual_reanalysis"].contains(origin)}
    var reconstructed:Bool {origin=="reconstructed" || recalculated}
    var scope:String {recordScope ?? (reconstructed ? "reanalysis" : ["detected","live_detection"].contains(origin) ? "live":"history")}
    var originLabel:String {origin=="policy_refreshed" ? "새 정책 적용 · 재발송 없음" : scope=="reanalysis" ? "재분석 · 알림 미발송" : scope=="live" ? "실제 감지":"전송 이력 · 재구성"}
    var explanation:String {body.components(separatedBy:"\n\n").dropFirst().joined(separator:"\n\n")}
    var cause:String {body.components(separatedBy:"\n").filter{$0.hasPrefix("▸")}.map{String($0.dropFirst(2))}.joined(separator:" · ")}
}
struct StockHistory: Codable, Equatable, Identifiable {
    let id:Int; let symbol:String; let action:String; let occurred_utc:String
}
struct Snapshot: Codable {
    let companyIntelligence:CompanyOverview?
    let performance:PerformanceSummary?
    let marketSummary:String?
    let latestMarket:MarketOverview?
    let valuations:[String:PriceLevel]?
    let ok:Bool
    let notificationsEnabled:Bool
    let engineRegistered:Bool
    let engineEnabled:Bool
    let nextDue:String
    let lastSession:String
    let lastCompleted:String
    let lastCompletedAt:String
    let failedTickers:[String]
    let stocks:[Stock]
    let events:[Signal]
    let history:[StockHistory]
    let generatedAt:String
    func sameContent(as other:Snapshot)->Bool {
        [ok,notificationsEnabled,engineRegistered,engineEnabled] == [other.ok,other.notificationsEnabled,other.engineRegistered,other.engineEnabled]
        && [nextDue,lastSession,lastCompleted,lastCompletedAt] == [other.nextDue,other.lastSession,other.lastCompleted,other.lastCompletedAt]
        && companyIntelligence==other.companyIntelligence && performance==other.performance && marketSummary==other.marketSummary
        && latestMarket==other.latestMarket && valuations==other.valuations
        && failedTickers==other.failedTickers && stocks==other.stocks && events==other.events && history==other.history
    }
}
struct MarketOverview:Codable,Equatable {
    let session:String;let asof:String;let origin:String;let summary:String;let details:String
    let headline:String?;let message:String?;let icon:String?;let tone:String?;let basis:String?;let axes:String?;let history:String?
}
struct Reply: Codable { let ok:Bool; let error:String?; let message:String?; let digest:String? }

struct MarketWeatherCard:View {
    let market:MarketOverview?
    let historical:String?
    var tint:Color {
        switch market?.tone {case "calm":return Desk.green;case "risk":return Desk.red;case "caution":return Desk.yellow;default:return Desk.muted}
    }
    var body:some View {
        VStack(alignment:.leading,spacing:13) {
            HStack(alignment:.top,spacing:16) {
                ZStack {
                    Circle().fill(tint.opacity(0.09))
                    Circle().stroke(tint.opacity(0.4),lineWidth:1).padding(3)
                    Circle().stroke(tint.opacity(0.16),lineWidth:1).padding(8)
                    Image(systemName:market?.icon ?? "questionmark.circle.fill").font(.system(size:29,weight:.light))
                        .symbolRenderingMode(.hierarchical).foregroundStyle(tint).shadow(color:tint.opacity(0.25),radius:7)
                }.frame(width:65,height:65).accessibilityLabel(market?.headline ?? "시장 분석 준비 중")
                VStack(alignment:.leading,spacing:7) {
                    HStack(alignment:.firstTextBaseline) {
                        Text("현재 시장 상황").font(.system(size:13,weight:.semibold))
                        Spacer()
                        if let m=market {Text("미국 "+m.session+" 마감").font(.system(size:11,design:.monospaced)).foregroundStyle(Desk.muted)}
                    }
                    Text(market?.headline ?? "분석 준비 중").font(.system(size:24,weight:.semibold,design:.serif)).foregroundStyle(tint)
                    Text(market?.message ?? "장 마감 후 확보한 자료로 시장 상황을 정리합니다.")
                        .font(.system(size:12)).lineSpacing(4).fixedSize(horizontal:false,vertical:true)
                }
            }
            if let axes=market?.axes {Text(axes).font(.system(size:11)).foregroundStyle(Desk.muted).lineSpacing(4)}
            DisclosureGroup("시장 분석 · 수치·근거·출처") {
                ScrollView {
                    VStack(alignment:.leading,spacing:12) {
                        if let m=market {
                            Text(m.basis ?? "확보된 자료 기준").font(.system(size:11,weight:.semibold))
                            if let history=m.history {Text(history).font(.system(size:11))}
                            Text(m.summary).font(.system(size:12)).lineSpacing(4)
                            Text(m.details).font(.system(size:11,design:.monospaced)).lineSpacing(3)
                        }
                        if let previous=historical {Divider();Text("선택한 과거 기록의 시장 근거\n"+previous).font(.system(size:11)).lineSpacing(3)}
                    }.frame(maxWidth:.infinity,alignment:.leading).textSelection(.enabled)
                }.frame(maxHeight:260)
            }.font(.system(size:11,weight:.medium)).tint(Desk.muted)
        }.padding(18).frame(maxWidth:.infinity,alignment:.leading)
            .background(LinearGradient(colors:[Desk.sheet,Desk.paper.opacity(0.7)],startPoint:.topLeading,endPoint:.bottomTrailing))
            .overlay(Rectangle().stroke(Desk.line,lineWidth:1))
    }
}

@MainActor final class DeskModel: ObservableObject {
    @Published var data:Snapshot?
    @Published var error=""
    @Published var busy=false
    @Published var adding=false
    @Published var notice=""
    @Published var resultDigest=""
    private var timer:Timer?
    private var refreshing=false
    let previewPath=Bundle.main.object(forInfoDictionaryKey:"PulseDeskPreviewSnapshot") as? String
    var runtime:URL {
        if previewPath != nil,let path=Bundle.main.object(forInfoDictionaryKey:"PulseDeskPreviewRuntime") as? String {return URL(fileURLWithPath:path)}
        return FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/PulseDesk/engine")
    }
    func start() {
        guard timer==nil else{return}
        refresh()
        timer=Timer.scheduledTimer(withTimeInterval:15,repeats:true) { [weak self] _ in Task { @MainActor in self?.refresh() } }
    }
    nonisolated static func execute(runtime:URL,args:[String]) async throws -> Data {
        try await withCheckedThrowingContinuation { continuation in
            DispatchQueue.global(qos:.userInitiated).async {
                let process=Process();process.executableURL=runtime.appendingPathComponent(".venv/bin/python")
                process.arguments=[runtime.appendingPathComponent("control_cli.py").path]+args
                process.currentDirectoryURL=runtime
                let pipe=Pipe();let errors=Pipe();process.standardOutput=pipe;process.standardError=errors
                do {
                    try process.run()
                    let bytes=pipe.fileHandleForReading.readDataToEndOfFile();process.waitUntilExit()
                    guard !bytes.isEmpty else {throw NSError(domain:"PulseDesk",code:1,userInfo:[NSLocalizedDescriptionKey:"제어판 연결을 확인할 수 없습니다. 자동 검사 기록을 확인해 주세요."])}
                    continuation.resume(returning:bytes)
                } catch {continuation.resume(throwing:error)}
            }
        }
    }
    func refresh() {
        guard !refreshing else{return};refreshing=true
        Task {
            defer {refreshing=false}
            do {
                let bytes:Data
                if let path=previewPath {bytes=try Data(contentsOf:URL(fileURLWithPath:path))}
                else {bytes=try await Self.execute(runtime:runtime,args:["snapshot"])}
                let previous = data
                let decoded = await Task.detached(priority:.utility) { () -> (Snapshot?, Bool, String?) in
                    if let value = try? JSONDecoder().decode(Snapshot.self,from:bytes) {
                        return (value, previous?.sameContent(as:value) != true, nil)
                    }
                    let reply = try? JSONDecoder().decode(Reply.self,from:bytes)
                    return (nil, false, reply?.error ?? "자료를 읽지 못했습니다.")
                }.value
                if let value=decoded.0, decoded.1 { data=value }
                if let message=decoded.2 { error=message }
            } catch {self.error=error.localizedDescription}
        }
    }
    func command(_ args:[String],done:(()->Void)?=nil) {
        guard previewPath==nil else {notice="개발 미리보기 · 운영 설정은 변경하지 않습니다.";return}
        guard !busy else{return};busy=true;notice="";error=""
        Task {
            defer {busy=false;refresh()}
            do {
                let bytes=try await Self.execute(runtime:runtime,args:args)
                let reply=try JSONDecoder().decode(Reply.self,from:bytes)
                if reply.ok {resultDigest=reply.digest ?? "";notice=reply.message ?? "설정을 저장했습니다.";done?()}
                else {error=reply.error ?? "처리하지 못했습니다."}
            } catch {self.error=error.localizedDescription}
        }
    }
    func toggleNotifications() {guard let data=data else{return};command(["notifications",data.notificationsEnabled ? "off":"on"])}
}

struct SmallLabel: View {
    var text:String
    var body:some View {Text(text).font(.system(size:11,weight:.semibold,design:.monospaced)).tracking(1.2).foregroundStyle(Desk.muted)}
}
struct SignalCard: View {
    let signal:Signal
    var valuation:PriceLevel? = nil
    var performance:PerformanceSummary? = nil
    var company:CompanyItem? = nil
    var openPerformance:(()->Void)? = nil
    var open:()->Void
    @State private var lit=false
    @Environment(\.accessibilityReduceMotion) private var reduce
    var tint:Color {signal.buy ? Desk.green:Desk.yellow}
    var body:some View {
        VStack(alignment:.leading,spacing:12) {
            HStack(alignment:.firstTextBaseline) {
                Circle().fill(tint).frame(width:8,height:8)
                SignalInformationButtons(symbol:signal.ticker,session:signal.session,label:signal.label,strategy:signal.kind=="HARMONIC_BUY_CANDIDATE" ? "Harmonics":nil,summary:performance,company:company,openPerformance:openPerformance ?? open)
                Spacer()
                Text(signal.originLabel)
                    .font(.system(size:11,weight:.medium)).padding(.horizontal,8).padding(.vertical,5)
                    .overlay(Rectangle().stroke(Desk.muted.opacity(0.55), lineWidth:1))
                    .foregroundStyle(Desk.muted)
            }
            if !signal.cause.isEmpty {Text(signal.cause).font(.system(size:12,weight:.semibold)).foregroundStyle(tint)}
            Rectangle().fill(Desk.line).frame(height:1)
            Text(signal.explanation).font(.system(size:14)).lineSpacing(5).fixedSize(horizontal:false,vertical:true)
                .textSelection(.enabled)
            if let value=valuation {PriceLevelStrip(value:value)}
            if let summary=signal.supplementalSummary,!summary.isEmpty {
                VStack(alignment:.leading,spacing:7) {
                    Text(summary).font(.system(size:13,weight:.medium)).lineSpacing(4)
                    Text(signal.evidenceOrigin ?? "보조 분석").font(.system(size:11)).foregroundStyle(Desk.muted)
                }.padding(12).frame(maxWidth:.infinity,alignment:.leading).background(Desk.green.opacity(0.06))
            }
            if let context=signal.supplementalContext, !context.isEmpty {
                Text("추세·변동성 참고\n"+context).font(.system(size:11,design:.monospaced)).foregroundStyle(Desk.muted).textSelection(.enabled)
            }
            if let narrative=signal.harmonicNarrative,!narrative.isEmpty {
                Text(narrative).font(.system(size:13)).lineSpacing(5).fixedSize(horizontal:false,vertical:true).textSelection(.enabled)
                if let details=signal.harmonicDetails {
                    DisclosureGroup("하모닉스 · 좌표·가격·점수 상세") {
                        Text(details).font(.system(size:11,design:.monospaced)).foregroundStyle(Desk.muted).textSelection(.enabled)
                    }.font(.system(size:12,weight:.medium))
                }
            }
            if let details=signal.supplementalDetails, !details.isEmpty {
                DisclosureGroup("보조 분석 · 값과 판단 기준") {
                    if let version=signal.evidenceVersion {
                        Text("\(version) · \(signal.evidenceSession ?? signal.session)").font(.system(size:11,design:.monospaced))
                    }
                    if let computed=signal.evidenceComputedAt,!computed.isEmpty {
                        Text("분석 시각: "+computed).font(.system(size:11,design:.monospaced))
                    }
                    Text(details).font(.system(size:11,design:.monospaced)).foregroundStyle(Desk.muted)
                        .textSelection(.enabled).fixedSize(horizontal:false,vertical:true)
                }.font(.system(size:12,weight:.medium))
            }
            if let market=signal.marketSummary,signal.marketSession==signal.session {
                DisclosureGroup("감지 당시 시장 · 근거와 출처") {
                    Text(market).font(.system(size:11)).foregroundStyle(Desk.muted).lineSpacing(3)
                    if let details=signal.marketDetails {Text(details).font(.system(size:11,design:.monospaced)).textSelection(.enabled)}
                }.font(.system(size:11))
            }
            Button("도표 펼치기 ↗",action:open).buttonStyle(.plain).font(.system(size:11,weight:.semibold)).foregroundStyle(tint)
            HStack {
                Text(signal.session).font(.system(size:11,design:.monospaced)).foregroundStyle(Desk.muted)
                Spacer()
                Text(signal.recalculated ? "재계산 · 알림 미발송" : signal.delivery=="sent" ? "텔레그램 전송됨" : signal.reconstructed ? "발송하지 않은 과거 계산" : signal.delivery=="uncertain" || signal.delivery=="pending" ? "전송 확인 필요" : signal.kind=="LASER_SUSPICION_STARTED" ? "앱 내 관찰 · 휴대폰 알림 제외" : "기록 보관")
                    .font(.system(size:11)).foregroundStyle(Desk.muted)
            }
        }
        .padding(22).background{PaperSurface().shadow(color:.black.opacity(0.12),radius:3,x:1,y:2)}
        .overlay {RadialGradient(colors:[Color(hex:0xFFF5D7).opacity(0.32),.clear],center:.topLeading,startRadius:0,endRadius:550).opacity(lit ? 1:0).allowsHitTesting(false)}
        .overlay(alignment:.leading){Rectangle().fill(tint).frame(width:3)}
        .overlay(Rectangle().stroke(Desk.line,lineWidth:1))
        .contentShape(Rectangle()).onTapGesture(perform:open)
        .onHover {value in withAnimation(.easeOut(duration:reduce ? 0:0.2)){lit=value}}
        .foregroundStyle(Desk.ink)
    }
}

struct DeskView: View {
    @StateObject var model=DeskModel()
    @StateObject private var ledgerHost=LedgerHost()
    @AppStorage("deskPage") private var deskPage=0
    @AppStorage("decisionDocumentPreview") private var decisionPreview=false
    @State private var selectedDate:String?
    @State private var selectedTicker:String?
    @AppStorage("deskEvidenceScopeV2") private var evidenceScope="live"
    @State private var showArchive=false
    @State private var showAdd=false
    @State private var showSettings=false
    @State private var tickerInput=""
    @State private var managedSelection=Set<String>()
    @State private var confirmBulkRemoval=false
    @State private var pendingRemoval:Stock?
    @State private var chartRequest:ChartRequest?
    @AppStorage("deskSound") private var deskSound=true
    @AppStorage("showWatchlist") private var showWatchlist=true
    var visible:[Signal] {(model.data?.events ?? []).filter{decisionPreview ? $0.scope=="live" : (evidenceScope=="all" || $0.scope==evidenceScope)}.filter{selectedTicker==nil || $0.ticker==selectedTicker}}
    var dates:[String] {Array(Set(visible.map{$0.session})).sorted(by:>)}
    var cards:[Signal] {visible.filter{selectedDate==nil || $0.session==selectedDate}}
    var active:[Stock] {(model.data?.stocks ?? []).filter{$0.active}}
    var archive:[Stock] {(model.data?.stocks ?? []).filter{!$0.active}}
    var selectedMarket:String {
        guard let day=selectedDate else {return "시장 배경 · 날짜를 선택하면 해당 기록에 저장된 시장 자료를 표시합니다."}
        let summaries=Array(Set(cards.compactMap {signal -> String? in
            guard signal.marketSession==day, let summary=signal.marketSummary else{return nil}
            return signal.originLabel+" · "+summary
        })).sorted()
        return summaries.isEmpty ? "시장 분석 미판정 · 선택한 날짜·출처에 저장된 자료 없음":summaries.joined(separator:"\n")
    }
    func localTime(_ value:String)->String {
        let f=ISO8601DateFormatter();f.formatOptions=[.withInternetDateTime,.withFractionalSeconds]
        guard let date=f.date(from:value) ?? ISO8601DateFormatter().date(from:value) else{return "—"}
        let display=DateFormatter();display.locale=Locale(identifier:"ko_KR");display.dateFormat="M월 d일 HH:mm";return display.string(from:date)
    }
    var body:some View {
        VStack(spacing:0) {
            header
            HStack(spacing:12){
                Button {deskPage=0} label:{Label("I · 시장 관측",systemImage:"waveform.path.ecg").padding(.horizontal,16).padding(.vertical,9).background(deskPage==0 ? Desk.parchment:Desk.wood).foregroundStyle(deskPage==0 ? Desk.ink:Desk.parchment)}.keyboardShortcut("1",modifiers:.command).help("⌘1")
                Button {deskPage=1} label:{Label("II · 투자 장부",systemImage:"book.closed").padding(.horizontal,16).padding(.vertical,9).background(deskPage==1 ? Desk.parchment:Desk.wood).foregroundStyle(deskPage==1 ? Desk.ink:Desk.parchment)}.keyboardShortcut("2",modifiers:.command).help("⌘2")
                Button {deskPage=2} label:{Label("III · 전략 연구",systemImage:"chart.xyaxis.line").padding(.horizontal,16).padding(.vertical,9).background(deskPage==2 ? Desk.parchment:Desk.wood).foregroundStyle(deskPage==2 ? Desk.ink:Desk.parchment)}.keyboardShortcut("3",modifiers:.command).help("⌘3")
                Button {deskPage=3} label:{Label("IV · 기업 정보",systemImage:"building.2").padding(.horizontal,16).padding(.vertical,9).background(deskPage==3 ? Desk.parchment:Desk.wood).foregroundStyle(deskPage==3 ? Desk.ink:Desk.parchment)}.keyboardShortcut("4",modifiers:.command).help("⌘4")
                Spacer()
                if deskPage==0 {
                    Toggle("분석 문서 · 연구",isOn:$decisionPreview).toggleStyle(.switch).foregroundStyle(Desk.paper).frame(width:190)
                    Button {showWatchlist.toggle()} label:{Image(systemName:"sidebar.right").font(.system(size:16)).foregroundStyle(Desk.parchment)}
                        .keyboardShortcut("l",modifiers:[.command,.shift]).help(showWatchlist ? "감시 목록 접기 (⇧⌘L)":"감시 목록 펼치기 (⇧⌘L)")
                        .accessibilityLabel(showWatchlist ? "감시 목록 접기":"감시 목록 펼치기")
                }
            }.buttonStyle(.plain).padding(.horizontal,22).padding(.bottom,8)
            if deskPage==3 {CompanyWorkspace(model:model)} else if deskPage==2 {StrategyStudioView()} else if deskPage==1 {InvestmentLedger(host:ledgerHost)} else {
            HStack(alignment:.top,spacing:18) {
                timeline.frame(width:205).clipShape(RoundedRectangle(cornerRadius:5))
                    .overlay(RoundedRectangle(cornerRadius:5).stroke(Color(hex:0x806F4B),lineWidth:1))
                VStack(spacing:0){PaperRoll()
                if decisionPreview {DecisionWorkspace(events:cards.filter{$0.scope=="live"}
                    .sorted{a,b in a.session != b.session ? a.session>b.session:a.buy != b.buy ? a.buy:a.id<b.id},companies:model.data?.companyIntelligence?.companies ?? [],
                    selectedDate:selectedDate,tickerFilter:selectedTicker)
                    .id((selectedDate ?? "all")+"|"+(selectedTicker ?? "all"))} else {center}
                PaperRoll()}.frame(maxWidth:.infinity,maxHeight:.infinity)
                if showWatchlist {watchlist.frame(width:245)}
            }.padding(.horizontal,22).padding(.top,8).padding(.bottom,18).frame(maxHeight:.infinity)
            }
            footer
        }
        .background{DeskSurface().ignoresSafeArea()}.foregroundStyle(Desk.ink).tint(Desk.green)
        .frame(minWidth:showWatchlist || deskPage != 0 ? 1160:900,minHeight:760)
        .onReceive(NotificationCenter.default.publisher(for:.planTrade)) {note in
            guard let json=note.object as? String else {return}
            deskPage=1;ledgerHost.prefill=json
        }
        .onAppear {model.start()}
        .overlay {
            if let request=chartRequest {
                GeometryReader { geometry in
                    ZStack {
                        Button {chartRequest=nil} label:{Color.black.opacity(0.25).contentShape(Rectangle())}.buttonStyle(.plain).accessibilityLabel("차트 바깥 · 닫기")
                        ChartFolio(request:request,model:model,onClose:{chartRequest=nil},panelHeight:min(760,max(400,geometry.size.height-40)))
                            .clipShape(RoundedRectangle(cornerRadius:18)).contentShape(Rectangle()).shadow(radius:18)
                            .onTapGesture {}.id(request.id)
                    }.frame(maxWidth:.infinity,maxHeight:.infinity)
                }
            }
        }
        .sheet(isPresented:$showAdd){addSheet}
        .sheet(isPresented:$showSettings){ObservatorySettings(model:model)}
        .sheet(isPresented:$showArchive){archiveSheet}
        .alert("\(pendingRemoval?.symbol ?? "종목") 감시를 제외할까요?",isPresented:Binding(get:{pendingRemoval != nil},set:{if !$0 {pendingRemoval=nil}})) {
            Button("취소",role:.cancel){pendingRemoval=nil}
            Button("감시 제외",role:.destructive){if let stock=pendingRemoval {model.command(["remove",stock.symbol])};pendingRemoval=nil}
        } message:{Text("과거 신호와 제외 이력은 보관되며, 제외 목록에서 다시 추가할 수 있습니다.")}
    }
    var header:some View {
        VStack(spacing:0) {
            HStack(spacing:18) {
                ZStack {Circle().stroke(Desk.parchment.opacity(0.4),lineWidth:1).frame(width:48,height:48);Image(systemName:"waveform.path.ecg").font(.system(size:23,weight:.light))}.foregroundStyle(Desk.parchment)
                VStack(alignment:.leading,spacing:6){Text("주식 관측소").font(.system(size:28,weight:.regular,design:.serif)).tracking(3);Text("THE NIGHT OBSERVATORY  /  시장 관측 장부").font(.system(size:11,design:.monospaced)).tracking(1.2).opacity(0.65)}
                Spacer()
                Button {showSettings=true} label:{Image(systemName:"gearshape").font(.system(size:18))}.buttonStyle(.plain).accessibilityLabel("설정").keyboardShortcut(",",modifiers:.command).help("설정 (⌘,)")
                DeskOrnament()
                VStack(alignment:.trailing,spacing:7){Text(model.data==nil ? "기록을 읽는 중…":model.data?.engineRegistered==true && model.data?.engineEnabled==true ? "● 자동 검사 등록됨":"자동 검사 상태 확인 필요");Text("다음 관측  "+localTime(model.data?.nextDue ?? "")).opacity(0.7)}.font(.system(size:11))
                DeskBell(enabled:model.data?.notificationsEnabled==true,loading:model.busy || model.data==nil){model.toggleNotifications()}
            }.foregroundStyle(Desk.parchment).padding(.horizontal,30).padding(.top,18).padding(.bottom,10)
            if model.previewPath != nil {Text("개발 미리보기 · 검증 자료 · 운영 설정과 알림에 연결되지 않음").font(.system(size:11,weight:.medium)).foregroundStyle(Desk.parchment).padding(.bottom,8)}
            if !model.error.isEmpty {HStack{Label(model.error,systemImage:"exclamationmark.triangle.fill").textSelection(.enabled);Spacer();Button("닫기"){model.error=""}}.font(.system(size:13,weight:.semibold)).padding(12).background(Desk.sheet).overlay(alignment:.leading){Rectangle().fill(Desk.red).frame(width:4)}.foregroundStyle(Desk.red).padding(.horizontal,22)}
            if !model.notice.isEmpty {HStack{Text(model.notice);Spacer();Button("닫기"){model.notice=""}}.font(.system(size:12)).padding(10).background(Desk.sheet).padding(.horizontal,22)}
        }
    }
    var timeline:some View {
        VStack(alignment:.leading,spacing:0) {
            VStack(alignment:.leading,spacing:8){Text("I  /  CHRONICLE").font(.system(size:11,weight:.medium,design:.monospaced)).tracking(1.6).foregroundStyle(Desk.parchment);Text("관측 연대기").font(.system(size:17,weight:.bold))}.padding(22)
            Button {selectedDate=nil} label:{HStack{Text("전체 날짜")
            Spacer()
            Text("\(visible.count)")}.font(.system(size:12,weight:.medium)).padding(12).background(selectedDate==nil ? Desk.parchment:Color.clear).foregroundStyle(selectedDate==nil ? Desk.timber:Desk.parchment)}.buttonStyle(.plain).padding(.horizontal,12)
            ScrollView {
                LazyVStack(alignment:.leading,spacing:0) {
                    ForEach(dates,id:\.self) {day in
                        let events=visible.filter{$0.session==day}
                        Button {selectedDate=day} label:{
                            HStack(alignment:.top,spacing:12) {
                                VStack(spacing:0){Circle().fill(Desk.parchment).frame(width:9,height:9);Rectangle().fill(Desk.timberLine).frame(minWidth:1,maxWidth:1,minHeight:53)}
                                VStack(alignment:.leading,spacing:7){Text(day).font(.system(size:12,weight:.bold,design:.monospaced))
                                Text(events.prefix(3).map{"\($0.ticker) \($0.label)"}.joined(separator:"\n")).font(.system(size:11)).lineSpacing(4).foregroundStyle(Desk.parchment)
                                if events.count>3 {Text("외 \(events.count-3)건").font(.system(size:11)).foregroundStyle(Desk.parchment)}}
                                Spacer(minLength:0)
                            }.padding(.horizontal,16).padding(.top,14).padding(.bottom,8).background(selectedDate==day ? Color.white.opacity(0.08):Color.clear).overlay(alignment:.leading){if selectedDate==day {Rectangle().fill(Desk.parchment).frame(width:3)}}
                        }.buttonStyle(.plain)
                    }
                }
            }
            if dates.isEmpty {Text("신호가 접수되면\n날짜별로 표시됩니다.").font(.system(size:12)).lineSpacing(5).foregroundStyle(Desk.parchment).padding(22)}
            Spacer(minLength:0)
        }.background(PaperSurface(dark:true)).overlay(alignment:.leading){Rectangle().fill(Color.black.opacity(0.2)).frame(width:8)}.foregroundStyle(Desk.sheet)
    }
    var center:some View {
        VStack(alignment:.leading,spacing:0) {
            HStack(alignment:.top) {
                VStack(alignment:.leading,spacing:8){SmallLabel(text:"II  /  DISPATCHES");Text(selectedDate ?? "신호 접수 기록").font(.system(size:23,weight:.semibold,design:.serif))}
                Spacer()
                Picker("기록 구분",selection:$evidenceScope) {
                    Text("실제 감지").tag("live");Text("재분석").tag("reanalysis")
                    Text("전송 이력").tag("history");Text("전체").tag("all")
                }.pickerStyle(.menu).frame(width:145).font(.system(size:12))
                    .onChange(of:evidenceScope){_,_ in selectedDate=nil}
            }.padding(24)
            if let ticker=selectedTicker {HStack{Text("\(ticker)만 보기");Button("필터 해제"){selectedTicker=nil}}.font(.system(size:11)).padding(.horizontal,24).padding(.bottom,12)}
            let displayed=cards
            ScrollView {
                LazyVStack(alignment:.leading,spacing:18) {
                    MarketWeatherCard(market:model.data?.latestMarket,historical:selectedDate == nil ? nil:selectedMarket)
                    if let info=model.data?.companyIntelligence {
                        let upcoming=info.companies.filter{$0.active && $0.imminent}
                        if !upcoming.isEmpty || info.needs_screening {
                            VStack(alignment:.leading,spacing:10) {
                                ForEach(upcoming) { company in
                                    HStack {
                                        Label(company.ticker+" · 실적 발표 임박",systemImage:"calendar.badge.exclamationmark").foregroundStyle(Desk.red)
                                        SignalInformationButtons(symbol:company.ticker,company:company)
                                        Spacer()
                                    }
                                }
                                if info.needs_screening { Button {deskPage=3} label:{Text(info.summary).foregroundStyle(Desk.yellow)}.buttonStyle(.plain) }
                            }.frame(maxWidth:.infinity,alignment:.leading).padding(14).background(Desk.sheet)

                        }
                    }

                    if let levels=model.data?.valuations, !levels.isEmpty {
                        DisclosureGroup("가격 수준 · 감시·보유 종목 비교") {
                            Text("각 회사의 과거 평가와 비교한 현재 가격입니다. 매수 신호와 별개입니다.").font(.system(size:11)).foregroundStyle(Desk.muted)
                            ForEach(levels.keys.sorted(),id:\.self) {symbol in
                                if let value=levels[symbol] {
                                    HStack(alignment:.top) {
                                        Button(symbol){chartRequest=ChartRequest(symbol:symbol,session:nil,reason:nil,recalculated:false)}.font(.system(size:12,weight:.bold,design:.monospaced)).frame(width:55,alignment:.leading)
                                        PriceLevelStrip(value:value)
                                    }.padding(.vertical,4)
                                }
                            }
                        }.font(.system(size:12,weight:.medium)).padding(14).background(Desk.ink.opacity(0.04))
                    }
                    if evidenceScope=="live" {
                        Text("과거 재계산 기록은 ‘재분석’에 보관되어 있습니다.").font(.system(size:11)).foregroundStyle(Desk.muted)
                    }
                    ForEach(Array(displayed.enumerated()),id:\.element.id) {index,signal in
                        if index==0 || displayed[index-1].session != signal.session {
                            HStack {Rectangle().fill(Desk.line).frame(height:1);Text(signal.session).font(.system(size:11,design:.monospaced)).foregroundStyle(Desk.muted);Rectangle().fill(Desk.line).frame(height:1)}.padding(.vertical,5)
                        }
                        SignalCard(signal:signal,valuation:model.data?.valuations?[signal.ticker],performance:model.data?.performance,
                            company:model.data?.companyIntelligence?.companies.first(where:{$0.ticker==signal.ticker}),
                            openPerformance:{chartRequest=ChartRequest(symbol:signal.ticker,session:signal.session,reason:signal.cause,recalculated:signal.recalculated,
                            showPerformance:true,strategy:signal.kind=="HARMONIC_BUY_CANDIDATE" ? "Harmonics":nil)}){chartRequest=ChartRequest(symbol:signal.ticker,
                            session:signal.session,reason:signal.cause,recalculated:signal.recalculated,strategy:signal.kind=="HARMONIC_BUY_CANDIDATE" ? "Harmonics":nil)}
                    }
                    if displayed.isEmpty {
                        VStack(spacing:16){Image(systemName:"tray").font(.system(size:30))
                        Text(model.data==nil ? "기록을 불러오는 중입니다":"이 조건에 해당하는 신호가 없습니다").font(.system(size:14))
                        Text("새 신호는 앱 실행 여부와 관계없이 자동으로 보관됩니다.").font(.system(size:11))}.foregroundStyle(Desk.muted).frame(maxWidth:.infinity).padding(.vertical,100)
                    }
                }.padding(.horizontal,24).padding(.bottom,28)
            }
        }.background(PaperSurface())
    }
    var watchlist:some View {
        VStack(alignment:.leading,spacing:12) {
            HStack {
                VStack(alignment:.leading,spacing:7){Text("III  /  PORTFOLIO").font(.system(size:11,design:.monospaced)).tracking(1.3).opacity(0.65);Text("감시 문서  \(active.count)").font(.system(size:19,weight:.medium,design:.serif))}
                Spacer()
                Button {deskPage=3} label:{Image(systemName:"plus").font(.system(size:16)).frame(width:29,height:29).overlay(Circle().stroke(Desk.parchment.opacity(0.5),lineWidth:1))}.buttonStyle(.plain).help("감시 목록 · 일괄 등록 · 분석 관리")
            }.foregroundStyle(Desk.parchment).padding(.horizontal,14).padding(.top,14)
            ScrollView {LazyVStack(spacing:1){ForEach(active){stock in
                VStack(alignment:.leading,spacing:3){
                    FolioRow(stock:stock){chartRequest=ChartRequest(symbol:stock.symbol)}
                    if let company=model.data?.companyIntelligence?.companies.first(where:{$0.ticker==stock.symbol}) {CompanyQuickInfo(company:company).padding(.horizontal,16)}
                }
            }}.padding(.vertical,8)}
            Button {showArchive=true} label:{HStack{Image(systemName:"archivebox")
            Text("보관 서랍")
            Spacer()
            Text("\(archive.count)")}
                .font(.system(size:12))
                .padding(16)
                .background(LinearGradient(colors:[Color(hex:0x65503B),Color(hex:0x3F3025)],startPoint:.top,endPoint:.bottom))
                .overlay(RoundedRectangle(cornerRadius:3)
                .stroke(Color(hex:0x99805B),lineWidth:1))
                .shadow(color:.black.opacity(0.25),radius:3,y:3)}
                .buttonStyle(.plain)
                .foregroundStyle(Desk.parchment)
                .padding(.horizontal,12)
            Text("문서를 펼치면 차트와 감시 설정을\n확인할 수 있습니다.").font(.system(size:11)).lineSpacing(4).foregroundStyle(Desk.parchment.opacity(0.65)).padding(.horizontal,14).padding(.bottom,12)
        }
    }
    var footer:some View {
        HStack {
            Text("PULSE  /  개인 시장 관측실").font(.system(size:11,design:.monospaced)).tracking(1)
            Spacer()
            Text(model.data?.notificationsEnabled==false ? "알림 발송 중지 · 검사와 기록은 유지":"제어판을 닫아도 자동 검사와 알림은 유지됩니다").font(.system(size:11))
            Spacer()
            Button {deskSound.toggle()} label:{Image(systemName:deskSound ? "speaker.wave.1":"speaker.slash")}.buttonStyle(.plain).help(deskSound ? "탁상종 효과음 끄기":"탁상종 효과음 켜기")
            Button {model.refresh()} label:{Image(systemName:"arrow.clockwise")}.buttonStyle(.plain).help("기록 새로 읽기")
        }.foregroundStyle(Desk.parchment.opacity(0.75)).padding(.horizontal,28).padding(.bottom,14)
    }
    var addSheet:some View {
        VStack {Text("감시 목록과 분석 관리는 IV · 기업 정보로 통합되었습니다.");Button("목록 관리로 이동"){showAdd=false;deskPage=3}}.padding(30)
    }
    var archiveSheet:some View {
        VStack(alignment:.leading,spacing:18) {
            HStack{VStack(alignment:.leading,spacing:7){SmallLabel(text:"WATCHLIST / ARCHIVE");Text("제외 이력 · 복원").font(.system(size:23,weight:.bold))};Spacer();Button("닫기"){showArchive=false}}
            Text("제외된 종목의 기록을 확인하거나, 자료를 다시 검증한 뒤 감시 목록에 복원합니다.").font(.system(size:12)).foregroundStyle(Desk.muted)
            if model.busy {ProgressView("자료 검증 중…").font(.system(size:12))}
            if !model.error.isEmpty {Text(model.error).font(.system(size:12)).foregroundStyle(Desk.red)}
            ScrollView {
                VStack(spacing:12) {
                    ForEach(archive) {stock in
                        HStack{VStack(alignment:.leading,spacing:6){Text(stock.symbol).font(.system(size:16,weight:.bold,design:.monospaced))
                        Text("제외: "+localTime(stock.removedAt)).font(.system(size:11)).foregroundStyle(Desk.muted)}
                        Spacer()
                        Button("과거 신호 보기"){selectedTicker=stock.symbol
                        selectedDate=nil
                        evidenceScope="all"
                        showArchive=false}
                        Button("검증 후 복원"){model.command(["add",stock.symbol])}.disabled(model.busy)}.padding(16).background(Desk.sheet)
                    }
                    if archive.isEmpty {Text("제외된 종목이 없습니다.").foregroundStyle(Desk.muted).padding(40)}
                    Rectangle().fill(Desk.line).frame(height:1).padding(.top,12)
                    Text("최근 목록 변경").font(.system(size:12,weight:.bold)).frame(maxWidth:.infinity,alignment:.leading)
                    ForEach((model.data?.history ?? []).prefix(30)) {item in
                        HStack{Text(item.symbol).font(.system(size:11,weight:.bold,design:.monospaced))
                        Text(["added":"추가","removed":"감시 제외","restored":"복원","imported":"기존 목록 가져옴"][item.action] ?? item.action).font(.system(size:11))
                        Spacer()
                        Text(localTime(item.occurred_utc)).font(.system(size:11)).foregroundStyle(Desk.muted)}
                    }
                }
            }
        }.padding(26).frame(width:650,height:520).background(Desk.paper).foregroundStyle(Desk.ink)
    }
}

@main struct PulseDeskApp: App {
    var body:some Scene {
        WindowGroup("주식 관측소") {DeskView().preferredColorScheme(.light)}
            .defaultSize(width:1320,height:850)
            .windowStyle(.hiddenTitleBar)
            .commands {CommandGroup(replacing:.newItem){} }
    }
}


struct PriceLevel:Codable,Equatable {
    let tone:String;let title:String;let message:String;let details:String;let asof:String;let source:String;let version:String
    var tint:Color {switch tone {case "green":return Desk.green;case "red":return Desk.red;case "yellow":return Color(hex:0x89651D);default:return Desk.muted}}
}
struct PriceLevelStrip:View {
    let value:PriceLevel
    @State private var expanded=false
    var body:some View {
        Button {expanded.toggle()} label:{
            HStack(alignment:.top,spacing:9) {
                Image(systemName:value.tone == "grey" ? "questionmark.circle.fill":"circle.fill").font(.system(size:11)).foregroundStyle(value.tint).padding(.top,3)
                VStack(alignment:.leading,spacing:4) {
                    Text("가격 수준 · "+value.title).font(.system(size:12,weight:.semibold)).foregroundStyle(value.tint)
                    Text(value.message).font(.system(size:11)).foregroundStyle(Desk.ink).fixedSize(horizontal:false,vertical:true)
                    Text("현재 가격 참고 · "+(value.asof.isEmpty ? "기준일 미확인":value.asof)).font(.system(size:11)).foregroundStyle(Desk.muted)
                }
                Spacer(minLength:4)
                Image(systemName:"chevron.right").font(.system(size:11)).foregroundStyle(Desk.muted)
            }.padding(10).frame(maxWidth:.infinity,alignment:.leading).background(value.tint.opacity(0.06))
        }.buttonStyle(.plain).help("비교 기준과 수치·출처 보기")
        .popover(isPresented:$expanded) {
            ScrollView {
                VStack(alignment:.leading,spacing:14) {
                    Text(value.title).font(.system(size:18,weight:.semibold)).foregroundStyle(value.tint)
                    Text(value.details).font(.system(size:12)).lineSpacing(5).textSelection(.enabled)
                    if let url=URL(string:value.source),url.scheme=="https" {Link("원본 비교표 열기 ↗",destination:url)}
                }.padding(22)
            }.frame(width:460,height:410).background(Desk.sheet).foregroundStyle(Desk.ink)
        }
    }
}

struct ObservatorySettings:View {
    @ObservedObject var model:DeskModel
    @Environment(\.dismiss) private var dismiss
    var body:some View {
        VStack(alignment:.leading,spacing:20) {
            Text("주식 관측소 설정").font(.title2)
            Toggle("종목 신호 텔레그램 알림",isOn:Binding(get:{model.data?.notificationsEnabled ?? false},set:{model.command(["notifications",$0 ? "on":"off"])})).disabled(model.busy)
            Text("자동 검사와 기록은 앱을 닫아도 유지됩니다. 시장 편지 기능은 종료했으며 기존 편지는 보관되어 있습니다.").font(.caption)
            Button("데이터 폴더 열기",systemImage:"folder") {
                let folder=FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/PulseDesk")
                NSWorkspace.shared.open(folder)
            }.help("~/Library/Application Support/PulseDesk")
            Button("닫기"){dismiss()}
        }.padding(28).frame(width:420).background(Desk.sheet).foregroundStyle(Desk.ink)
    }
}

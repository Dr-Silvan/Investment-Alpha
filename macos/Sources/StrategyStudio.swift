import SwiftUI
import AppKit

// III · 전략 연구 (stage-v3). Rule cards, stage-by-stage toggles over past trades
// (Resources/trade_book_*.json, edge_lab.trade_book) and the forward scoreboard
// (engine/data/forward_log.json, edge_lab.forward). Research display only; '이 전략에 적용'
// writes edge_lab.operating's file, which the live Stage view reads for new signals.

// MARK: - Data

struct BookExample:Decodable {
    let ticker:String;let signal:String;let reaction:String;let entry_session:String;let exit_session:String
    let entry:Double;let stop:Double;let t1:Double;let ret:Double;let start:String
    let marks:[String:Int];let close:[Double?]
}
struct TradeBookFile:Decodable {
    struct Columns:Decodable {let s:[Int];let t:[Int];let d:[String];let g:[String?];let rsi:[Double?];let vol:[Double?];let atrp:[Double?]}
    struct PlanColumns:Decodable {let rr:[Double?];let strong:[Bool?]}
    struct ResultColumns:Decodable {let r:[Double?];let x:[Double?];let f:String}
    let version:String;let universe:String;let start:String?;let end:String?
    let strategies:[String];let tickers:[String]
    let trades:Columns;let plans:[String:PlanColumns];let results:[String:ResultColumns]
    let examples:[String:BookExample]?
}
/// One book ready for fast recounting (codes as bytes).
final class TradeBook {
    let file:TradeBookFile
    let codes:[String:[UInt8]]
    init(_ f:TradeBookFile) {
        file=f
        var c:[String:[UInt8]]=[:]
        for (k,v) in f.results {c[k]=Array(v.f.utf8)}
        codes=c
    }
    static func load(_ name:String)->TradeBook? {
        guard let url=Bundle.main.url(forResource:name,withExtension:"json"),let data=try? Data(contentsOf:url),
              let f=try? JSONDecoder().decode(TradeBookFile.self,from:data) else {return nil}
        return TradeBook(f)
    }
}
struct OpConfig:Codable,Equatable {
    var grade:String;var rsi:String;var stop_window:Bool;var rr2:Bool;var strong_target:Bool
    var reaction_volume:Bool;var volatility:Bool;var entry:String;var exit:String;var stop:Bool
    /// 'zone' (stop at a support zone, stop_window applies) or 'structure' (2026-12-11: Discount zone bottom / AVWAP swing low).
    var plan:String?
    var structural:Bool {plan=="structure"}
    var combo:String {windowKey+"|"+entry+"|"+exit+"|"+(stop ? "s1":"s0")}
    var windowKey:String {structural ? "ws":stop_window ? "w1":"w0"}
}
struct OpHistory:Decodable,Identifiable {
    let strategy:String;let from:String;let config:OpConfig;let at:String?
    var id:String {strategy+from+(at ?? "")}
}
struct OpState:Decodable {let defaults:[String:OpConfig];let current:[String:OpConfig];let history:[OpHistory]}
struct BookResult {
    var signals=0,n=0,wins=0,target=0,stop=0
    var sum=0.0,excess=0.0,excessN=0
    var win:Double? {n>0 ? Double(wins)/Double(n):nil}
    var mean:Double? {n>0 ? sum/Double(n):nil}
    var edge:Double? {excessN>0 ? excess/Double(excessN):nil}
    var stopFirst:Double? {n>0 ? Double(stop)/Double(n):nil}
    var targetFirst:Double? {n>0 ? Double(target)/Double(n):nil}
}
enum BookCount {
    static let t=UInt8(ascii:"t"),T=UInt8(ascii:"T"),s=UInt8(ascii:"s"),S=UInt8(ascii:"S"),u=UInt8(ascii:"u"),dash=UInt8(ascii:"-")
    static func rsiOK(_ c:OpConfig,_ r:Double?)->Bool {
        if c.rsi=="all" {return true}
        guard let r else {return false}
        if c.rsi=="<30" {return r<30}
        if c.rsi=="30-40" {return r>=30 && r<40}
        return r>=40
    }
    static func gradeOK(_ c:OpConfig,_ g:String?)->Bool {
        if c.grade=="all" {return true}
        if c.grade=="AB" {return g=="A" || g=="B"}
        return g=="A"
    }
    /// Recount one strategy under a config. tickers: only these (nil = all); since: signal date on or after.
    static func count(_ b:TradeBook,_ strategy:String,_ c:OpConfig,tickers:Set<String>?=nil,since:String?=nil)->BookResult {
        var out=BookResult()
        guard let si=b.file.strategies.firstIndex(of:strategy),let res=b.file.results[c.combo],let codes=b.codes[c.combo],
              let plan=b.file.plans[c.windowKey] else {return out}
        let tr=b.file.trades
        for k in 0..<tr.s.count where tr.s[k]==si {
            if let tickers,!tickers.contains(b.file.tickers[tr.t[k]]) {continue}
            if let since,tr.d[k]<since {continue}
            if !gradeOK(c,tr.g[k]) || !rsiOK(c,tr.rsi[k]) {continue}
            if c.reaction_volume && !((tr.vol[k] ?? 99)<1.5) {continue}
            if c.volatility && !((tr.atrp[k] ?? 0)>=0.03) {continue}
            guard let rr=plan.rr[k] else {continue}
            if c.rr2 && rr<2 {continue}
            if c.strong_target && plan.strong[k] != true {continue}
            let code=codes[k]
            if code==dash {continue}
            out.signals+=1
            if code==u {continue}
            guard let r=res.r[k] else {continue}
            out.n+=1;out.sum+=r
            if r>0 {out.wins+=1}
            if code==t || code==T {out.target+=1}
            if code==s || code==S {out.stop+=1}
            if let x=res.x[k] {out.excess+=x;out.excessN+=1}
        }
        return out
    }
}
struct ForwardRow:Decodable,Identifiable {
    let ticker:String;let strategy:String;let signal_session:String;let first_seen:String?
    let outcome:String?;let entry:Double?;let ret:Double?;let exit_reason:String?;let exit_session:String?;let stage:Int?
    var id:String {ticker+strategy+signal_session}
}
struct ForwardLog:Decodable {let started:String?;let session:String?;let rows:[String:ForwardRow]}

@MainActor final class StrategyStudioModel:ObservableObject {
    static let strategies=["Discount 50","Discount 200","Discount 50 터치","Discount 200 터치","Swing AVWAP"]
    @Published var sp500:TradeBook?;@Published var sp600:TradeBook?;@Published var loading=true
    @Published var state:OpState?;@Published var forward:ForwardLog?;@Published var watch:Set<String>=[]
    @Published var error="";@Published var busy=false
    let runtime=FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/PulseDesk/engine")
    func load() {
        loading=true
        Task {
            let books=await Task.detached(priority:.userInitiated) {(TradeBook.load("trade_book_sp500"),TradeBook.load("trade_book_sp600"))}.value
            sp500=books.0;sp600=books.1;loading=false
        }
        readFiles()
        operating(["show"])
    }
    func readFiles() {
        if let d=try? Data(contentsOf:runtime.appendingPathComponent("data/forward_log.json")) {forward=try? JSONDecoder().decode(ForwardLog.self,from:d)}
        if let text=try? String(contentsOf:runtime.appendingPathComponent("종목목록.txt"),encoding:.utf8) {
            let names=text.split(whereSeparator:\.isNewline).map{$0.trimmingCharacters(in:.whitespaces).uppercased()}
            watch=Set(names.filter{!$0.isEmpty && !$0.hasPrefix("#")})
        }
    }
    func operating(_ args:[String]) {
        busy=true
        let dir=runtime
        Task {
            let out=await Task.detached(priority:.userInitiated) { () -> (Data,String) in
                let p=Process(),pipe=Pipe()
                p.executableURL=dir.appendingPathComponent(".venv/bin/python");p.currentDirectoryURL=dir
                p.arguments=["-B","-m","edge_lab.operating"]+args;p.standardOutput=pipe;p.standardError=pipe
                do {try p.run();let d=pipe.fileHandleForReading.readDataToEndOfFile();p.waitUntilExit()
                    return (d,p.terminationStatus==0 ? "":String(data:d,encoding:.utf8) ?? "실행 오류")}
                catch {return (Data(),error.localizedDescription)}
            }.value
            busy=false
            if !out.1.isEmpty {error=out.1;return}
            if let s=try? JSONDecoder().decode(OpState.self,from:out.0) {state=s;error=""}
        }
    }
    func apply(_ strategy:String,_ c:OpConfig) {
        guard let d=try? JSONEncoder().encode(c),let json=String(data:d,encoding:.utf8) else {return}
        operating(["set",strategy,json])
    }
    func reset(_ strategy:String) {operating(["reset",strategy])}
}

// MARK: - Page

struct StrategyStudioView:View {
    @StateObject private var model=StrategyStudioModel()
    @AppStorage("studio.strategy") private var strategy="Discount 200"
    @AppStorage("studio.tab") private var tab=0
    var body:some View {
        HStack(alignment:.top,spacing:0) {
            VStack(alignment:.leading,spacing:6) {
                Text("III / 전략 연구").font(.system(size:12,design:.monospaced)).tracking(2).padding(.bottom,8)
                ForEach(StrategyStudioModel.strategies,id:\.self) {s in
                    Button {strategy=s} label:{
                        HStack {
                            Text(s).font(.system(size:15,weight:strategy==s ? .bold:.regular))
                            Spacer()
                            if let cur=model.state?.current[s],let def=model.state?.defaults[s],cur != def {
                                Text("변경").font(.system(size:11,weight:.bold)).padding(.horizontal,6).padding(.vertical,2).background(Desk.yellow.opacity(0.25),in:Capsule())
                            }
                        }.padding(.horizontal,12).padding(.vertical,9)
                            .background(strategy==s ? Desk.sheet:Color.clear,in:RoundedRectangle(cornerRadius:8))
                    }.buttonStyle(.plain)
                }
                Spacer()
            }.frame(width:210).padding(18)
            VStack(alignment:.leading,spacing:14) {
                HStack {
                    Text(strategy).font(.system(size:26,design:.serif))
                    Spacer()
                    Picker("",selection:$tab) {Text("규칙 카드").tag(0);Text("단계별 조건").tag(1);Text("실전 성적표").tag(2)}
                        .pickerStyle(.segmented).frame(width:330)
                }
                if !model.error.isEmpty {Text(model.error).foregroundStyle(Desk.red).font(.callout).textSelection(.enabled).lineLimit(4)}
                ScrollView {
                    Group {
                        if tab==0 {RuleCardView(model:model,strategy:strategy)}
                        else if tab==1 {ToggleLabView(model:model,strategy:strategy)}
                        else {ScoreboardView(model:model,strategy:strategy)}
                    }.frame(maxWidth:.infinity,alignment:.leading)
                }
            }.padding(24)
        }.background(Desk.parchment).foregroundStyle(Desk.ink).cornerRadius(12).padding(.horizontal,22).padding(.bottom,18)
        .onAppear{model.load()}
    }
}

enum StudioText {
    static func pct(_ x:Double?,signed:Bool=false)->String {x.map{String(format:signed ? "%+.2f%%":"%.1f%%",$0*100)} ?? "—"}
    static func pp(_ x:Double?)->String {x.map{String(format:"%+.2f%%p",$0*100)} ?? "—"}
    static let grade=["all":"모든 등급","AB":"A·B 등급만","A":"A 등급만"]
    static let rsi=["all":"제한 없음","<30":"RSI 30 미만","30-40":"RSI 30~40","40+":"RSI 40 이상"]
    static let entry=["limit1":"시가 ≤ 상한이면 시가, 아니면 상한 지정가(당일)","open":"장 시작 시장가(상한 없음)","limit3":"시가 ≤ 상한이면 시가, 아니면 상한 지정가(3일)"]
    static let exit=["A":"1차 목표 지정가 전부","B":"1차 목표 위 마감 시 2차 목표까지 보유","C":"절반 1차 목표 · 절반 보유",
                     "H":"1차 목표 절반 · 2차 목표 절반, 1차 체결 뒤 손절을 매수가로"]
    static let signal=["Discount 50":"Discount 50 매수 후보(구간 안, RSI 조건 포함)","Discount 200":"Discount 200 매수 후보(구간 안, RSI 조건 포함)",
                       "Discount 50 터치":"저가가 Discount 50 상단에 닿음 · 10거래일 안 반복은 한 회차","Discount 200 터치":"저가가 Discount 200 상단에 닿음 · 10거래일 안 반복은 한 회차",
                       "Swing AVWAP":"Dynamic AVWAP 매수 후보"]
    /// Stage 0-5 rule lines for a config.
    static func stages(_ strategy:String,_ c:OpConfig)->[(String,String)] {
        var s2=c.structural
            ? (strategy=="Swing AVWAP" ? "AVWAP 기준 저점":"디스카운트 구간 바닥")+" − 0.25 ATR 손절 (바로 아래 저점·패턴·라운드 넘버가 있으면 그 아래) · 손익비 "+(c.rr2 ? "2":"1.5")+" 이상 되는 첫 근거 2개 이상 저항까지 목표"
            : "근거 2개 이상 겹친 손절 구간"+(c.stop_window ? "(진입 0.5~2 ATR 아래)":"(3 ATR 안 어디든)")+" · 6 ATR 안 첫 강한 구간까지 목표 · 손익비 "+(c.rr2 ? "2":"1.5")+" 이상"
        if c.strong_target {s2+=" · 목표 근거 3개 이상만"}
        var s3=(strategy.hasPrefix("Discount") ? "15":"10")+"거래일 안 반전 봉 + 거래량 1.2배 이상, 그 종가로 계획 다시 계산"
        if c.reaction_volume {s3+=" · 반응 봉 거래량 1.5배 미만"}
        if c.volatility {s3+=" · ATR이 가격의 3% 이상"}
        let s5=(c.stop ? "종가 손절 → 다음 날 시가 매도 · ":"손절 없음 · ")+(exit[c.exit] ?? c.exit)+" · 최대 60거래일"
        let s1=(signal[strategy] ?? "매수 후보")+(c.rsi=="all" ? "":" · "+(rsi[c.rsi] ?? c.rsi))
        return [("0 환경","시장·종목 EMA 배열 등급 · "+(grade[c.grade] ?? c.grade)),("1 신호",s1),("2 자리",s2),("3 반응",s3),
                ("4 진입","다음 날 장 시작 예약 매수 · "+(entry[c.entry] ?? c.entry)),("5 관리",s5)]
    }
}

// MARK: - Rule card

private struct RuleCardView:View {
    @ObservedObject var model:StrategyStudioModel;let strategy:String
    @State private var picked:Int?
    var body:some View {
        let c=model.state?.current[strategy] ?? model.state?.defaults[strategy]
        VStack(alignment:.leading,spacing:16) {
            if let c {
                let rows=StudioText.stages(strategy,c)
                VStack(spacing:0) {
                    ForEach(Array(rows.enumerated()),id:\.offset) {item in
                        let i=item.offset,row=item.element
                        Button {picked = picked==i ? nil:i} label:{
                            HStack(alignment:.top,spacing:14) {
                                Text(row.0).font(.system(size:15,weight:.bold)).frame(width:70,alignment:.leading)
                                Text(row.1).font(.system(size:15)).fixedSize(horizontal:false,vertical:true)
                                Spacer()
                            }.padding(12).background(picked==i ? Desk.green.opacity(0.12):Color.clear)
                        }.buttonStyle(.plain)
                        Divider()
                    }
                }.background(Desk.sheet,in:RoundedRectangle(cornerRadius:10))
                if let state=model.state,let def=state.defaults[strategy],c != def {
                    Label("이 전략은 기본 규칙에서 바꾼 조합으로 운영 중이에요",systemImage:"slider.horizontal.3").font(.callout.weight(.semibold)).foregroundStyle(Desk.yellow)
                }
            } else {Text(model.busy ? "규칙 읽는 중":"운영 규칙을 읽지 못했어요").font(.callout)}
            if let ex=model.sp500?.file.examples?[strategy] {
                VStack(alignment:.leading,spacing:8) {
                    Text("과거 사례 · \(ex.ticker) \(ex.signal)").font(.headline)
                    ExampleChart(ex:ex,stage:picked)
                    Text("신호 \(ex.signal) → 반응 봉 \(ex.reaction) → 매수 \(ex.entry_session) $\(String(format:"%.2f",ex.entry)) → 1차 목표 \(ex.exit_session) "+StudioText.pct(ex.ret,signed:true))
                        .font(.callout)
                }.padding(14).background(Desk.sheet,in:RoundedRectangle(cornerRadius:10))
            }
        }
    }
}

private struct ExampleChart:View {
    let ex:BookExample;let stage:Int?
    var body:some View {
        GeometryReader {g in
            let pts:[(Int,Double)]=ex.close.enumerated().compactMap {i,v in v.map{(i,$0)}}
            let lo=min(pts.map{$0.1}.min() ?? 0,ex.stop),hi=max(pts.map{$0.1}.max() ?? 1,ex.t1)
            let w=g.size.width,h=g.size.height,count=max(1,ex.close.count-1)
            let x={(i:Int)->CGFloat in CGFloat(i)/CGFloat(count)*w}
            let y={(v:Double)->CGFloat in h-CGFloat((v-lo)/max(1e-9,hi-lo))*h}
            ZStack(alignment:.topLeading) {
                Path {p in p.move(to:CGPoint(x:0,y:y(ex.stop)));p.addLine(to:CGPoint(x:w,y:y(ex.stop)))}.stroke(Desk.red,lineWidth:1)
                Path {p in p.move(to:CGPoint(x:0,y:y(ex.t1)));p.addLine(to:CGPoint(x:w,y:y(ex.t1)))}.stroke(Desk.green,lineWidth:1)
                Path {p in
                    for (k,pt) in pts.enumerated() {let q=CGPoint(x:x(pt.0),y:y(pt.1));if k==0 {p.move(to:q)} else {p.addLine(to:q)}}
                }.stroke(Desk.ink,lineWidth:1.6)
                ForEach(marks,id:\.0) {m in
                    let i=ex.marks[m.0] ?? 0
                    let v=(i<ex.close.count ? ex.close[i]:nil) ?? ex.entry
                    let on=stage==nil || stage==m.2
                    VStack(spacing:2) {
                        Text(m.1).font(.system(size:11,weight:.bold)).padding(.horizontal,4).background(Desk.parchment)
                        Circle().fill(on ? Desk.yellow:Desk.ink.opacity(0.3)).frame(width:9,height:9)
                    }.position(x:x(i),y:max(14,y(v)-10))
                }
            }
        }.frame(height:180)
    }
    var marks:[(String,String,Int)] {[("signal","1 신호",1),("reaction","3 반응",3),("entry","4 매수",4),("exit","5 청산",5)]}
}

// MARK: - Toggles

private struct ToggleLabView:View {
    @ObservedObject var model:StrategyStudioModel;let strategy:String
    @State private var draft:OpConfig?
    @State private var confirm=false
    @State private var showHistory=false
    var body:some View {
        let current=model.state?.current[strategy]
        VStack(alignment:.leading,spacing:16) {
            if let c=Binding($draft),let current {
                controls(c)
                results(c.wrappedValue,current)
                HStack(spacing:12) {
                    Button("이 전략에 적용") {confirm=true}.buttonStyle(.borderedProminent).disabled(c.wrappedValue==current || model.busy)
                    Button("지금 적용된 규칙으로") {draft=current}.disabled(c.wrappedValue==current)
                    Button("기본값으로") {draft=model.state?.defaults[strategy]}
                    Spacer()
                    Button(showHistory ? "변경 기록 닫기":"변경 기록") {showHistory.toggle()}
                }
                if showHistory {history}
            } else {Text(model.busy ? "규칙 읽는 중":"운영 규칙을 읽지 못했어요").font(.callout)}
        }
        .onAppear{draft=current}.onChange(of:strategy){_ in draft=model.state?.current[strategy]}
        .onChange(of:model.state?.current[strategy]){v in draft=v}
        .alert("\(strategy) 규칙을 바꿀까요?",isPresented:$confirm) {
            Button("적용") {if let d=draft {model.apply(strategy,d)}}
            Button("취소",role:.cancel) {}
        } message:{Text("오늘 이후 새 신호부터 이 조합으로 Stage·알림·매수 카드가 운영됩니다. 이미 진행 중인 회차는 원래 규칙으로 끝납니다.")}
    }
    func row<C:View>(_ stage:String,@ViewBuilder _ content:()->C)->some View {
        HStack(alignment:.top,spacing:14) {
            Text(stage).font(.system(size:14,weight:.bold)).frame(width:70,alignment:.leading)
            VStack(alignment:.leading,spacing:6) {content()}
            Spacer()
        }.padding(.vertical,8)
    }
    func controls(_ c:Binding<OpConfig>)->some View {
        VStack(alignment:.leading,spacing:0) {
            row("0 환경") {Picker("",selection:c.grade) {Text("모든 등급").tag("all");Text("A·B만").tag("AB");Text("A만").tag("A")}.pickerStyle(.segmented).frame(width:300)}
            Divider()
            row("1 신호") {Picker("",selection:c.rsi) {Text("RSI 무관").tag("all");Text("30 미만").tag("<30");Text("30~40").tag("30-40");Text("40 이상").tag("40+")}.pickerStyle(.segmented).frame(width:380)}
            Divider()
            row("2 자리") {
                Picker("",selection:Binding(get:{c.wrappedValue.plan ?? "zone"},set:{c.wrappedValue.plan=$0})) {
                    Text("지지 구간 손절").tag("zone");Text("구조 손절 (구간 바닥·기준 저점)").tag("structure")
                }.pickerStyle(.segmented).frame(width:380)
                Toggle("손절 거리 0.5~2 ATR (좁은 손절은 손절 64%)",isOn:c.stop_window).disabled(c.wrappedValue.structural)
                Toggle("손익비 2 이상만",isOn:c.rr2)
                Toggle("목표 근거 3개 이상만",isOn:c.strong_target)
            }
            Divider()
            row("3 반응") {
                Toggle("반응 봉 거래량 1.5배 미만 (Discount에서 효과)",isOn:c.reaction_volume)
                Toggle("변동성 ATR 3% 이상 (Swing에서 효과)",isOn:c.volatility)
            }
            Divider()
            row("4 진입") {Picker("",selection:c.entry) {Text("상한 지정가 1일").tag("limit1");Text("시가 시장가").tag("open");Text("상한 지정가 3일").tag("limit3")}.pickerStyle(.segmented).frame(width:380)}
            Divider()
            row("5 관리") {
                Picker("",selection:c.exit) {Text("1차 목표 전부").tag("A");Text("뚫으면 보유").tag("B");Text("절반+보유").tag("C");Text("절반+2차 목표").tag("H")}.pickerStyle(.segmented).frame(width:480)
                Toggle("종가 손절 (끄면 1차 목표나 60거래일까지 보유)",isOn:c.stop)
            }
        }.toggleStyle(.checkbox).font(.system(size:14)).padding(.horizontal,14).background(Desk.sheet,in:RoundedRectangle(cornerRadius:10))
    }
    func results(_ c:OpConfig,_ current:OpConfig)->some View {
        VStack(alignment:.leading,spacing:8) {
            HStack {
                Text("과거 성과").font(.headline)
                if c==current {Text("현재 적용").font(.system(size:12,weight:.bold)).padding(.horizontal,8).padding(.vertical,3).background(Desk.green.opacity(0.18),in:Capsule())}
                else {Text("탐색 중 · 아래 회색 숫자는 현재 적용 규칙").font(.system(size:12,weight:.bold)).padding(.horizontal,8).padding(.vertical,3).background(Desk.yellow.opacity(0.22),in:Capsule())}
                Spacer()
            }
            if model.loading {ProgressView().controlSize(.small)}
            else if model.sp500==nil && model.sp600==nil {Text("과거 거래 자료 파일이 없어요 (Mac에서 계산 후 앱 업데이트 필요)").font(.callout).foregroundStyle(Desk.red)}
            else {
                HStack(spacing:0) {
                    Text("자료").frame(width:150,alignment:.leading);Text("거래").frame(width:70,alignment:.trailing)
                    Text("이익 비율").frame(width:90,alignment:.trailing);Text("평균").frame(width:90,alignment:.trailing)
                    Text("무작위 대비").frame(width:110,alignment:.trailing);Text("손절 먼저").frame(width:90,alignment:.trailing)
                }.font(.system(size:12,weight:.semibold))
                if let b=model.sp500 {line("S&P 500 · 만든 자료",b,c,current,nil)}
                if let b=model.sp600 {line("S&P 600 · 처음 본 자료",b,c,current,nil)}
                if !model.watch.isEmpty {watchLine(c,current)}
                Text("30건 미만은 흐리게 표시해요. 이미 본 자료라 실제 확인은 실전 성적표에서 합니다.").font(.callout)
            }
        }
    }
    func line(_ title:String,_ b:TradeBook,_ c:OpConfig,_ cur:OpConfig,_ tickers:Set<String>?)->some View {
        let r=BookCount.count(b,strategy,c,tickers:tickers)
        let base:BookResult?=c==cur ? nil:BookCount.count(b,strategy,cur,tickers:tickers)
        return resultRow(title,r,base)
    }
    func watchLine(_ c:OpConfig,_ cur:OpConfig)->some View {
        var r=BookResult(),base=BookResult()
        for b in [model.sp500,model.sp600].compactMap({$0}) {
            r=merge(r,BookCount.count(b,strategy,c,tickers:model.watch))
            base=merge(base,BookCount.count(b,strategy,cur,tickers:model.watch))
        }
        return resultRow("내 감시 종목 \(model.watch.count)개",r,c==cur ? nil:base)
    }
    func merge(_ a:BookResult,_ b:BookResult)->BookResult {
        var o=a;o.signals+=b.signals;o.n+=b.n;o.wins+=b.wins;o.target+=b.target;o.stop+=b.stop;o.sum+=b.sum;o.excess+=b.excess;o.excessN+=b.excessN
        return o
    }
    func resultRow(_ title:String,_ r:BookResult,_ base:BookResult?)->some View {
        let dim=r.n<30
        let edgeColor:Color=(r.edge ?? 0)>=0 ? Desk.green:Desk.red
        return VStack(alignment:.leading,spacing:2) {
            HStack(spacing:0) {
                Text(title).frame(width:150,alignment:.leading)
                Text("\(r.n)").frame(width:70,alignment:.trailing)
                Text(StudioText.pct(r.win)).frame(width:90,alignment:.trailing)
                Text(StudioText.pct(r.mean,signed:true)).frame(width:90,alignment:.trailing)
                Text(StudioText.pp(r.edge)).foregroundStyle(edgeColor).frame(width:110,alignment:.trailing)
                Text(StudioText.pct(r.stopFirst)).frame(width:90,alignment:.trailing)
            }.font(.system(size:15,weight:.semibold,design:.monospaced))
            if let base {
                HStack(spacing:0) {
                    Text("  현재 적용").frame(width:150,alignment:.leading)
                    Text("\(base.n)").frame(width:70,alignment:.trailing)
                    Text(StudioText.pct(base.win)).frame(width:90,alignment:.trailing)
                    Text(StudioText.pct(base.mean,signed:true)).frame(width:90,alignment:.trailing)
                    Text(StudioText.pp(base.edge)).frame(width:110,alignment:.trailing)
                    Text(StudioText.pct(base.stopFirst)).frame(width:90,alignment:.trailing)
                }.font(.system(size:12,design:.monospaced)).opacity(0.6)
            }
        }.opacity(dim ? 0.45:1).padding(.vertical,4)
    }
    var history:some View {
        let rows=(model.state?.history ?? []).filter{$0.strategy==strategy}.reversed()
        return VStack(alignment:.leading,spacing:6) {
            if rows.isEmpty {Text("아직 바꾼 적이 없어요 (기본 규칙)").font(.callout)}
            ForEach(Array(rows)) {h in
                HStack {
                    Text(h.from).font(.system(size:13,design:.monospaced)).frame(width:100,alignment:.leading)
                    Text(StudioText.stages(strategy,h.config).map{$0.1}[4...5].joined(separator:" / ")).font(.system(size:13)).lineLimit(2)
                    Spacer()
                    Button("이 규칙 다시 보기") {draft=h.config}.buttonStyle(.borderless)
                }
            }
        }.padding(12).background(Desk.sheet,in:RoundedRectangle(cornerRadius:10))
    }
}

// MARK: - Scoreboard

private struct ScoreboardView:View {
    @ObservedObject var model:StrategyStudioModel;let strategy:String
    var body:some View {
        let rows=(model.forward?.rows.values.map{$0} ?? []).filter{$0.strategy==strategy}.sorted{$0.signal_session>$1.signal_session}
        let closed=rows.filter{$0.outcome=="entered" && $0.ret != nil}
        let rets=closed.compactMap{$0.ret}
        let mean:Double?=rets.isEmpty ? nil:rets.reduce(0,+)/Double(rets.count)
        let win:Double?=rets.isEmpty ? nil:Double(rets.filter{$0>0}.count)/Double(rets.count)
        let cfg=model.state?.current[strategy]
        let expect=cfg.flatMap{c in model.sp600.map{BookCount.count($0,strategy,c)}}
        return VStack(alignment:.leading,spacing:16) {
            health(cfg)
            VStack(alignment:.leading,spacing:10) {
                HStack {Text("실시간 기록").font(.headline);Spacer();Text("기록 시작 \(model.forward?.started ?? "—")").font(.callout)}
                HStack(spacing:24) {
                    metric("Stage 3 도달",String(rows.count))
                    metric("매수",String(rows.filter{$0.entry != nil}.count))
                    metric("청산 완료",String(closed.count))
                    metric("이익 비율",StudioText.pct(win))
                    metric("평균",StudioText.pct(mean,signed:true),(mean ?? 0)>=0 ? Desk.green:Desk.red)
                }
                if let e=expect,e.n>0 {
                    Text("기대치(S&P 600, 지금 규칙): 이익 비율 \(StudioText.pct(e.win)) · 평균 \(StudioText.pct(e.mean,signed:true)) · \(e.n)건").font(.callout)
                }
                if closed.count<30 {Text("청산 30건이 쌓일 때까지는 기대치와 비교만 참고하세요.").font(.callout)}
            }.padding(14).background(Desk.sheet,in:RoundedRectangle(cornerRadius:10))
            VStack(alignment:.leading,spacing:4) {
                ForEach(rows.prefix(40)) {r in
                    HStack {
                        Text(r.ticker).font(.system(size:14,weight:.bold)).frame(width:70,alignment:.leading)
                        Text(r.signal_session).font(.system(size:13,design:.monospaced)).frame(width:100,alignment:.leading)
                        Text(status(r)).font(.system(size:14))
                        Spacer()
                        Text(r.ret.map{StudioText.pct($0,signed:true)} ?? "").font(.system(size:14,weight:.semibold,design:.monospaced))
                            .foregroundStyle((r.ret ?? 0)>=0 ? Desk.green:Desk.red)
                    }
                    Divider()
                }
                if rows.isEmpty {Text("아직 기록된 신호가 없어요. 매일 추적이 돌 때마다 감시 종목의 Stage 3 신호가 쌓입니다.").font(.callout)}
            }
        }
    }
    func status(_ r:ForwardRow)->String {
        switch r.outcome ?? "" {
        case "entered":return ["t1":"1차 목표","t2":"2차 목표","stop":"종가 손절","time":"60일 만기"][r.exit_reason ?? ""].map{"청산 · "+$0} ?? "청산"
        case "holding":return "보유 중"
        case "missed":return "매수 불발"
        default:return "매수 대기"
        }
    }
    func metric(_ title:String,_ value:String,_ color:Color=Desk.ink)->some View {
        VStack(alignment:.leading,spacing:4) {Text(title).font(.caption);Text(value).font(.system(size:20,weight:.bold)).foregroundStyle(color)}
    }
    /// Signal light: last 12 months of S&P 500 trades vs the whole period, current rule.
    func health(_ cfg:OpConfig?)->some View {
        var light=Desk.muted,text="자료 없음"
        if let cfg,let b=model.sp500,let end=b.file.end {
            let since=String((Int(end.prefix(4)) ?? 2026)-1)+String(end.dropFirst(4))
            let all=BookCount.count(b,strategy,cfg),recent=BookCount.count(b,strategy,cfg,since:since)
            if recent.n<15 {text="최근 12개월 거래 \(recent.n)건 · 판단하기엔 적음"}
            else if let r=recent.edge,let a=all.edge {
                light = r<=0 ? Desk.red:(r>=a*0.5 ? Desk.green:Desk.yellow)
                text="최근 12개월 무작위 대비 \(StudioText.pp(r)) (\(recent.n)건) · 전체 \(StudioText.pp(a))"
            }
        }
        return HStack(spacing:12) {
            Circle().fill(light).frame(width:22,height:22)
            VStack(alignment:.leading,spacing:2) {Text("전략 신호등 · S&P 500").font(.headline);Text(text).font(.callout)}
            Spacer()
        }.padding(14).background(Desk.sheet,in:RoundedRectangle(cornerRadius:10))
    }
}

import SwiftUI

// Stage v2 per-stage outcome rates (edge_lab.stage_stats). Research display only.
struct StageStatCell:Decodable {
    let n:Int;let win:Double?;let mean:Double?;let gain:Double?;let draw:Double?
    /// Only on 'plan' cells: share of trades that reached T1 / the stop first (the rest ran 20 sessions).
    let hit_t1:Double?;let hit_stop:Double?
    /// Wilson 95% interval for the success rate.
    var wilson:(Double,Double)? {
        guard n>0,let p=win else {return nil}
        let z=1.96,nn=Double(n),d=1+z*z/nn,c=(p+z*z/(2*nn))/d,h=z*((p*(1-p)/nn+z*z/(4*nn*nn)).squareRoot())/d
        return (max(0,c-h),min(1,c+h))
    }
}
/// One past episode of this ticker (edge_lab.stage_stats.ticker_cases).
struct StageCasePlan:Decodable {let ret:Double;let how:String}
struct StageCasePath:Decodable {let start:String;let signal:Int;let entry:Int?;let close:[Double]}
struct StageCase:Decodable,Identifiable {
    let strategy:String;let session:String;let stage:Int;let outcome:String
    let stop:Double?;let t1:Double?;let entry_stage:Int?;let entry_session:String?;let entry:Double?
    let plan:StageCasePlan?;let hold20:Double?;let path:StageCasePath
    var id:String {strategy+session}
    var reached:String {
        if outcome=="watching" || outcome=="holding" {return "진행 중"}
        if entry_stage==4 {return "Stage 4 진입"}
        return "Stage \(min(max(stage,1)+1,4))에서 탈락"
    }
}
/// strategy → stage "0"…"5" → holding days "2"/"10"/"20" (stage 5: "rule")
typealias StageStatTable=[String:[String:[String:StageStatCell]]]
/// Same results split by the analysis gauge on the decision day:
/// strategy ("*" for the stage 0 baseline) → stage → days → key ("x:…" nine votes, "c:buy-sell", "r:sell share").
typealias StageGaugeTable=[String:[String:[String:[String:StageStatCell]]]]
/// The gauge now: votes per indicator (1 buy, 0 neutral, −1 sell) and its matching keys, finest first.
struct StageGaugeNow:Decodable {let votes:[String:Int];let keys:[String]}
/// RSI(14) now and on each strategy's latest signal day.
struct StageRSINow:Decodable {let today:Double?;let signal:[String:Double?]?}
struct StageV2Ticker:Decodable {let start:String;let end:String;let stats:StageStatTable;let by_gauge:StageGaugeTable?;let gauge:StageGaugeNow?;let cases:[StageCase]?
    let by_rsi:StageGaugeTable?;let rsi:StageRSINow?}
struct StageV2Universe:Decodable {let universe:String;let tickers:Int;let start:String;let end:String;let stats:StageStatTable;let by_gauge:StageGaugeTable?;let by_rsi:StageGaugeTable?}
enum StageV2Bundle {
    static let universe:StageV2Universe? = {
        guard let url=Bundle.main.url(forResource:"stage_v2_sp500",withExtension:"json"),let data=try? Data(contentsOf:url) else {return nil}
        return try? JSONDecoder().decode(StageV2Universe.self,from:data)
    }()
}

struct StageInformationButtons:View {
    let symbol:String;let strategy:String;let stage:Int;let ticker:StageV2Ticker?;let company:CompanyItem?
    @StateObject private var presentation=SignalInfoPresentation()
    var body:some View {
        HStack(spacing:8) {
            Button {presentation.click(.company)} label:{Label("기업 정보",systemImage:"info.circle")}
                .onHover{presentation.hover(.company,inside:$0)}
            Button {presentation.click(.performance)} label:{Label("전략 성과",systemImage:"chart.bar")}
                .onHover{presentation.hover(.performance,inside:$0)}
        }.font(.system(size:12,weight:.medium)).buttonStyle(.borderless).foregroundStyle(Desk.green)
            .background(SignalInfoAnchor(presentation:presentation,preferredEdge:.minY,content:AnyView(popup)))
            .onDisappear{presentation.close()}
    }
    var popup:some View {
        VStack(alignment:.leading,spacing:0) {
            HStack {Text(presentation.target == .company ? "기업 정보":"전략 성과").font(.headline);Spacer();Button {presentation.close()} label:{Image(systemName:"xmark")}.buttonStyle(.plain).accessibilityLabel("닫기")}.padding(14)
            ScrollView {
                if presentation.target == .company {CompanySignalContent(symbol:symbol,company:company,detailed:presentation.pinned)}
                else {StagePerformancePanel(symbol:symbol,strategy:strategy,current:stage,ticker:ticker,onPin:{presentation.pinned=true})}
            }.frame(maxHeight:min(650,presentation.availableHeight-50)).fixedSize(horizontal:false,vertical:true)
        }.frame(width:510).background(Desk.sheet).foregroundStyle(Desk.ink)
            .onHover{if $0 {presentation.enterContent()} else {presentation.leave()}}
    }
}

private struct StagePerformancePanel:View {
    let symbol:String;let strategy:String;let current:Int;let ticker:StageV2Ticker?
    @State private var stage:Int
    // Remembered across tickers, pages and app restarts.
    @AppStorage("perf.days") private var days=20
    @AppStorage("perf.withGauge") private var withGauge=false
    @AppStorage("perf.withPlan") private var withPlan=false
    @AppStorage("perf.withRSI") private var withRSI=false
    @State private var showNarrative=false
    var onPin:()->Void={}
    init(symbol:String,strategy:String,current:Int,ticker:StageV2Ticker?,onPin:@escaping ()->Void={}) {
        self.symbol=symbol;self.strategy=strategy;self.current=current;self.ticker=ticker;self.onPin=onPin;_stage=State(initialValue:current)
    }
    static let names=["0 · 환경","1 · 신호","2 · 자리·손익비","3 · 반응 봉","4 · 진입","5 · 관리"]
    static let meaning=[
        "기준선 · 모든 거래일에 다음 날 시가로 샀을 때",
        "매수 후보 신호 다음 날 시가로 샀을 때",
        "근거 구간 손절·목표와 손익비 1.5:1이 잡힌 신호, 다음 날 시가로 샀을 때",
        "반응 봉과 전략별 제한을 통과한 뒤 다음 날 시가로 샀을 때",
        "다음 날 장 시작 예약 매수(상한 이하)로 실제 산 가격에서",
        "종가 손절·1차 목표 지정가·최대 60거래일로 청산한 결과"]
    /// 계획대로 결과 applies to stages 1–4 (Stage 1: reference plan) (the plan's stop and T1 exist there).
    var planOn:Bool {withPlan && (1...4).contains(stage)}
    func horizon(_ s:Int)->String {s==5 ? "rule":(planOn && s==stage ? "plan":String(days))}
    func cell(_ table:StageStatTable?,_ s:Int)->StageStatCell? {table?[strategy]?[String(s)]?[horizon(s)]}
    /// Signal-day RSI of this strategy's latest episode (else today's), and its 10-point bucket key.
    var rsiNow:Double? {
        if let v=ticker?.rsi?.signal?[strategy],let r=v {return r}
        return ticker?.rsi?.today
    }
    static func rsiKey(_ r:Double)->String {r<30 ? "rsi:<30":r<40 ? "rsi:30-40":r<50 ? "rsi:40-50":"rsi:50+"}
    static func rsiText(_ key:String)->String {
        ["rsi:<30":"RSI 30 미만","rsi:30-40":"RSI 30~40","rsi:40-50":"RSI 40~50","rsi:50+":"RSI 50 이상"][key] ?? key
    }
    func rsiCell(_ table:StageGaugeTable?,_ s:Int)->StageStatCell? {
        guard s>0,let r=rsiNow else {return nil}
        return table?[strategy]?[String(s)]?[horizon(s)]?[Self.rsiKey(r)]
    }
    func pct(_ x:Double?,signed:Bool=false)->String {x.map{String(format:signed ? "%+.2f%%":"%.1f%%",$0*100)} ?? "—"}
    func metric(_ title:String,_ value:String,_ color:Color=Desk.ink)->some View {
        VStack(alignment:.leading,spacing:4) {Text(title).font(.caption);Text(value).font(.system(size:20,weight:.bold)).foregroundStyle(color)}.frame(maxWidth:.infinity,alignment:.leading)
    }
    /// Finest matching key with at least minN cases; otherwise the largest coarser match (shown as 표본 적음).
    func gaugeCell(_ g:StageGaugeTable?,_ s:Int,_ minN:Int,key:String?=nil)->(cell:StageStatCell,key:String)? {
        guard let keys=ticker?.gauge?.keys else {return nil}
        let cells=g?[s==0 ? "*":strategy]?[String(s)]?[key ?? horizon(s)] ?? [:]
        var best:(cell:StageStatCell,key:String)?
        for k in keys {
            guard let c=cells[k] else {continue}
            if c.n>=minN {return (c,k)}
            if c.n>(best?.cell.n ?? 0) {best=(c,k)}
        }
        return best
    }
    static func matchText(_ key:String)->String {
        if key.hasPrefix("x:") {return "보조지표 9개가 모두 지금과 같은 경우"}
        if key.hasPrefix("c:") {
            let p=key.dropFirst(2).split(separator:"-")
            return p.count==2 ? "매수 \(p[0]) · 매도 \(p[1])개로 지금과 같은 경우":key
        }
        let ratio=["r:none":"매수·매도 표가 없는 경우","r:0":"매도 비율 0~20%인 경우","r:1":"매도 비율 20~40%인 경우",
                   "r:2":"매도 비율 40~60%인 경우","r:3":"매도 비율 60~80%인 경우","r:4":"매도 비율 80~100%인 경우"]
        return (ratio[key] ?? key)+" (개수 비율로 대체)"
    }
    func card(_ title:String,_ period:String,_ table:StageStatTable?,_ gauge:StageGaugeTable?=nil,rsiTable:StageGaugeTable?=nil,minN:Int=30)->some View {
        let plain=cell(table,stage)
        let matched=withGauge ? gaugeCell(gauge,stage,minN):nil
        let rsiOn=withRSI && stage>0
        let c=rsiOn ? rsiCell(rsiTable,stage):withGauge ? matched?.cell:plain
        let base=stage==0 || stage==5 || planOn ? nil:(withGauge ? gaugeCell(gauge,0,minN)?.cell:cell(table,0))
        let noStop=planOn ? (withGauge ? gaugeCell(gauge,stage,minN,key:"20")?.cell:table?[strategy]?[String(stage)]?["20"]):nil
        return VStack(alignment:.leading,spacing:12) {
            HStack {Text(title).font(.headline);Spacer();Text("\(c?.n ?? 0)건").font(.caption)}
            Text(period).font(.caption)
            if rsiOn,let r=rsiNow {
                Label("\(Self.rsiText(Self.rsiKey(r))) · 신호일 RSI \(Int(r.rounded()))",systemImage:"waveform.path.ecg").font(.callout.weight(.semibold)).foregroundStyle(Desk.green)
                if let p=plain,let w=p.win,let win=c?.win {
                    Text("RSI 조건 없이 \(p.n)건 성공률 \(pct(w)) → 같은 RSI 구간 \(pct(win)) (\(String(format:"%+.1f",(win-w)*100))%p)")
                        .font(.callout).foregroundStyle(win>=w ? Desk.green:Desk.red)
                }
            } else if withGauge {
                if let m=matched {
                    Label(Self.matchText(m.key),systemImage:"slider.horizontal.3").font(.callout.weight(.semibold)).foregroundStyle(Desk.green)
                    if let p=plain,let w=p.win,let win=m.cell.win {
                        Text("보조지표 조건 없이 \(p.n)건 성공률 \(pct(w)) → 같은 상황 \(pct(win)) (\(String(format:"%+.1f",(win-w)*100))%p)")
                            .font(.callout).foregroundStyle(win>=w ? Desk.green:Desk.red)
                    }
                } else {
                    Label("같은 보조지표 상황의 기록이 없습니다",systemImage:"info.circle").font(.callout).foregroundStyle(Desk.yellow)
                }
            }
            HStack {metric("성공률",pct(c?.win));metric("평균 수익률",pct(c?.mean,signed:true),(c?.mean ?? 0)>=0 ? Desk.green:Desk.red)}
            if planOn,let c,c.n>0 {
                FirstTouchBar(target:c.hit_t1 ?? 0,stop:c.hit_stop ?? 0)
                if let p=noStop,let w=p.win,let win=c.win,let m=p.mean,let pm=c.mean {
                    Text("손절 없이 20일 보유 \(pct(w)) · \(pct(m,signed:true)) → 계획대로 \(pct(win)) · \(pct(pm,signed:true))")
                        .font(.callout).foregroundStyle(pm>=m ? Desk.green:Desk.red)
                }
            } else if let c,c.n>0,let w=c.win {
                UpDownBar(up:w,days:stage==5 ? nil:days)
            }
            if (c?.n ?? 0)==0 && !withGauge && !rsiOn {
                Label(stage==current && stage>0 ? "과거엔 이 단계까지 간 적 없음 · 지금 회차가 처음":"이 기간에 이 단계까지 간 사례 없음",systemImage:"info.circle")
                    .font(.callout).foregroundStyle(Desk.yellow)
            }
            else if let c,c.n<100,let w=c.wilson {
                Label("\(c.n<30 ? "표본 적음 · ":"")성공률 95% 범위 \(pct(w.0)) ~ \(pct(w.1))",systemImage:"info.circle")
                    .font(.callout).foregroundStyle(c.n<30 ? Desk.yellow:Desk.ink)
            }
            if let base,let w=base.win,let win=c?.win {
                Text("모든 거래일 기준선 성공률 \(pct(w)) 대비 \(String(format:"%+.1f",(win-w)*100))%p").font(.caption)
                    .foregroundStyle(win>=w ? Desk.green:Desk.red)
            }
            Divider()
            HStack {metric("평균 최대 하락",pct(c?.draw,signed:true),Desk.red);metric("평균 최대 상승",pct(c?.gain,signed:true),Desk.green)}
        }.padding(16).frame(maxWidth:.infinity,alignment:.leading).background(Desk.sheet.opacity(0.75),in:RoundedRectangle(cornerRadius:12)).overlay(RoundedRectangle(cornerRadius:12).stroke(Desk.line.opacity(0.6)))
    }
    var body:some View {
        VStack(alignment:.leading,spacing:14) {
            HStack(spacing:10) {
                Text(strategy).font(.title3.bold())
                Menu {
                    ForEach(0..<6,id:\.self) {s in
                        Button {stage=s} label:{s==current ? Label("Stage "+Self.names[s]+" (현재)",systemImage:"checkmark"):Label("Stage "+Self.names[s],systemImage:"circle")}
                    }
                } label:{
                    HStack(spacing:6) {Text("Stage "+Self.names[stage]).font(.headline);Image(systemName:"chevron.down").font(.caption)}
                }.menuStyle(.borderlessButton).fixedSize().padding(.horizontal,10).padding(.vertical,6)
                    .background(Desk.yellow.opacity(0.12),in:RoundedRectangle(cornerRadius:8)).help(Self.meaning[stage])
                if stage==current {Text("현재 단계").font(.caption).foregroundStyle(Desk.yellow)}
                else {Button("현재 단계로") {stage=current}.buttonStyle(.borderless).font(.caption)}
                Spacer()
                Button {onPin();showNarrative.toggle()} label:{Label("전략 해설",systemImage:"text.bubble")}
                    .buttonStyle(.borderless).font(.callout.weight(.semibold)).foregroundStyle(Desk.green)
                    .popover(isPresented:$showNarrative,arrowEdge:.trailing) {NarrativeView(sections:narrative())}
            }
            if stage<5 && !planOn {Picker("보유 기간",selection:$days) {ForEach([2,10,20],id:\.self){Text("\($0)거래일").tag($0)}}.pickerStyle(.segmented)}
            Toggle(isOn:$withPlan) {Text("계획대로 결과 · 종가 손절·1차 목표·60일 중 먼저 온 것으로 청산").font(.callout.weight(.semibold))}
                .toggleStyle(.checkbox)
            if withPlan && !planOn {Text("계획대로 결과는 손절·목표가 있는 Stage 1~4에서만 볼 수 있습니다.").font(.callout).foregroundStyle(Desk.yellow)}
            if let r=rsiNow {
                Toggle(isOn:$withRSI) {
                    Text("RSI 같은 구간만 · 신호일 RSI \(Int(r.rounded())) → \(Self.rsiText(Self.rsiKey(r)))").font(.callout.weight(.semibold))
                }.toggleStyle(.checkbox).onChange(of:withRSI) {_,on in if on {withGauge=false}}
            }
            if let g=ticker?.gauge {
                Toggle(isOn:$withGauge) {
                    let buy=g.votes.values.filter{$0==1}.count,sell=g.votes.values.filter{$0 == -1}.count
                    Text("보조지표 같은 상황만 · 지금 매수 \(buy) · 매도 \(sell) · 중립 \(g.votes.count-buy-sell)").font(.callout.weight(.semibold))
                }.toggleStyle(.checkbox).onChange(of:withGauge) {_,on in if on {withRSI=false}}
                if withGauge && StageV2Bundle.universe?.by_gauge==nil {
                    Text("S&P 500 집계 파일에 보조지표 구분이 아직 없습니다.").font(.callout).foregroundStyle(Desk.yellow)
                }
            }
            if let u=StageV2Bundle.universe {card("S&P 500 · 10년 · \(u.tickers)종목","\(u.start) ~ \(u.end)",u.stats,u.by_gauge,rsiTable:u.by_rsi,minN:30)}
            else {Text("S&P 500 집계 파일을 찾지 못했습니다.").foregroundStyle(Desk.yellow)}
            if let t=ticker {card("이 종목 · \(symbol)","\(t.start) ~ \(t.end) · 분석 기준일까지 저장 일봉",t.stats,t.by_gauge,rsiTable:t.by_rsi,minN:10)}
            else {Text("이 종목의 단계별 성과를 계산하지 못했습니다.").foregroundStyle(Desk.yellow)}
            if let cases=ticker?.cases?.filter({$0.strategy==strategy}),!cases.isEmpty {StageCaseList(cases:cases)}
            Text("성공률은 매수·매도 각 0.1% 비용을 뺀 수익이 0보다 큰 비율입니다. 같은 종목의 반복 신호가 겹쳐 있어 검증 결과가 아니라 과거 기술 통계이며, S&P 500 · S&P 400 최종 판정에서 검증을 통과한 전략은 없습니다.")
                .font(.caption).fixedSize(horizontal:false,vertical:true)
        }.padding(16)
    }
}

/// Up / down share of the plain hold (no stop): closed above or below the buy after N sessions.
private struct UpDownBar:View {
    let up:Double;let days:Int?
    var body:some View {
        let down=max(0,1-up)
        let when=days.map {"\($0)일 뒤 "} ?? ""
        VStack(alignment:.leading,spacing:6) {
            GeometryReader {g in
                HStack(spacing:2) {
                    Rectangle().fill(Desk.green).frame(width:g.size.width*up)
                    Rectangle().fill(Desk.red)
                }.clipShape(RoundedRectangle(cornerRadius:4))
            }.frame(height:12)
            HStack(spacing:12) {
                Label(when+String(format:"오름 %.1f%%",up*100),systemImage:"arrow.up.circle.fill").foregroundStyle(Desk.green)
                Label(when+String(format:"내림 %.1f%%",down*100),systemImage:"arrow.down.circle.fill").foregroundStyle(Desk.red)
            }.font(.callout.weight(.medium))
        }
    }
}

/// Target-first / stop-first / 20-day share of the plan trades.
private struct FirstTouchBar:View {
    let target:Double;let stop:Double
    var body:some View {
        let time=max(0,1-target-stop)
        VStack(alignment:.leading,spacing:6) {
            GeometryReader {g in
                HStack(spacing:2) {
                    Rectangle().fill(Desk.green).frame(width:g.size.width*target)
                    Rectangle().fill(Desk.red).frame(width:g.size.width*stop)
                    Rectangle().fill(Desk.muted.opacity(0.5))
                }.clipShape(RoundedRectangle(cornerRadius:4))
            }.frame(height:12)
            HStack(spacing:12) {
                Label(String(format:"목표 먼저 %.0f%%",target*100),systemImage:"arrow.up.circle.fill").foregroundStyle(Desk.green)
                Label(String(format:"손절 먼저 %.0f%%",stop*100),systemImage:"arrow.down.circle.fill").foregroundStyle(Desk.red)
                Label(String(format:"60일 만료 %.0f%%",time*100),systemImage:"clock").foregroundStyle(Desk.ink)
            }.font(.callout.weight(.medium))
        }
    }
}

/// This ticker's past episodes for the strategy; tap a row to open its mini chart.
private struct StageCaseList:View {
    let cases:[StageCase]
    @State private var open:String?
    func pct(_ x:Double)->String {String(format:"%+.1f%%",x*100)}
    func result(_ c:StageCase)->(String,Color) {
        if let p=c.plan {
            let how=["target":"목표 도달","stop":"손절","time":"60일 만료"][p.how] ?? p.how
            return ("\(how) \(pct(p.ret))",p.ret>=0 ? Desk.green:Desk.red)
        }
        if let h=c.hold20 {return ("진입 없음 · 20일 보유 시 \(pct(h))",Desk.ink)}
        return ("진행 중",Desk.yellow)
    }
    var body:some View {
        VStack(alignment:.leading,spacing:8) {
            Text("이 종목 과거 사례 · 최근 \(cases.count)건").font(.headline)
            ForEach(cases) {c in
                let r=result(c)
                VStack(alignment:.leading,spacing:6) {
                    Button {open = open==c.id ? nil:c.id} label:{
                        HStack {
                            Text(c.session).monospacedDigit()
                            Text(c.reached).foregroundStyle(c.entry_stage==4 ? Desk.green:Desk.ink)
                            Spacer()
                            Text(r.0).foregroundStyle(r.1).monospacedDigit()
                            Image(systemName:open==c.id ? "chevron.up":"chevron.down").font(.caption)
                        }.font(.callout).contentShape(Rectangle())
                    }.buttonStyle(.plain)
                    if open==c.id {StageCaseChart(c:c).frame(height:120)}
                }.padding(.vertical,4)
                Divider()
            }
        }.padding(16).frame(maxWidth:.infinity,alignment:.leading).background(Desk.sheet.opacity(0.75),in:RoundedRectangle(cornerRadius:12)).overlay(RoundedRectangle(cornerRadius:12).stroke(Desk.line.opacity(0.6)))
    }
}

/// Closes around the signal, with the signal/entry marks and the plan's stop and T1.
private struct StageCaseChart:View {
    let c:StageCase
    var body:some View {
        Canvas {ctx,size in
            let xs=c.path.close
            guard xs.count>1 else {return}
            let levels=xs+[c.stop,c.t1].compactMap{$0}
            let lo=levels.min()!,hi=levels.max()!,span=max(hi-lo,1e-9)
            let w=size.width-44
            func x(_ i:Int)->CGFloat {CGFloat(i)/CGFloat(xs.count-1)*w}
            func y(_ v:Double)->CGFloat {size.height-6-CGFloat((v-lo)/span)*(size.height-12)}
            let lines:[(Double?,Color,String)]=[(c.stop,Desk.red,"손절"),(c.t1,Desk.green,"목표")]
            for (v,color,name) in lines {
                guard let v else {continue}
                var p=Path();p.move(to:CGPoint(x:0,y:y(v)));p.addLine(to:CGPoint(x:w,y:y(v)))
                ctx.stroke(p,with:.color(color.opacity(0.7)),lineWidth:1)
                ctx.draw(Text(name).font(.caption2).foregroundColor(color),at:CGPoint(x:w+22,y:y(v)))
            }
            var line=Path()
            for (i,v) in xs.enumerated() {i==0 ? line.move(to:CGPoint(x:x(i),y:y(v))):line.addLine(to:CGPoint(x:x(i),y:y(v)))}
            ctx.stroke(line,with:.color(Desk.ink),lineWidth:1.5)
            var marks:[(Int,Color)]=[(c.path.signal,Desk.yellow)]
            if let e=c.path.entry {marks.append((e,Desk.green))}
            for (i,color) in marks where i<xs.count {
                ctx.fill(Path(ellipseIn:CGRect(x:x(i)-4,y:y(xs[i])-4,width:8,height:8)),with:.color(color))
            }
        }
    }
}

// MARK: - 전략 해설 (rule-based plain-language reading of the popup; no model, historical only)

struct NarrativeLine:Identifiable {
    enum Tone {case good,bad,note,plain}
    let id=UUID();let text:String;let tone:Tone
    var color:Color {
        switch tone {
        case .good: return Desk.green
        case .bad: return Desk.red
        case .note: return Desk.yellow
        case .plain: return Desk.ink
        }
    }
    var icon:String {
        switch tone {
        case .good: return "arrow.up.right.circle.fill"
        case .bad: return "arrow.down.right.circle.fill"
        case .note: return "exclamationmark.circle.fill"
        case .plain: return "circle.fill"
        }
    }
}
struct NarrativeSection:Identifiable {let id=UUID();let title:String;let lines:[NarrativeLine]}

private struct NarrativeView:View {
    let sections:[NarrativeSection]
    var body:some View {
        ScrollView {
            VStack(alignment:.leading,spacing:14) {
                Text("전략 해설").font(.headline)
                ForEach(sections) {s in
                    VStack(alignment:.leading,spacing:6) {
                        Text(s.title).font(.subheadline.bold())
                        ForEach(s.lines) {l in
                            Label {Text(l.text).fixedSize(horizontal:false,vertical:true)} icon:{Image(systemName:l.icon).foregroundStyle(l.color)}
                                .font(.callout).foregroundStyle(l.tone == .plain ? Desk.ink:l.color)
                        }
                    }
                }
                Text("과거 통계이며 투자 권유가 아니에요.").font(.caption)
            }.padding(16)
        }.frame(width:420).frame(maxHeight:560).fixedSize(horizontal:false,vertical:true).background(Desk.sheet).foregroundStyle(Desk.ink)
    }
}

extension StagePerformancePanel {
    func p2(_ x:Double)->String {String(format:"%+.2f%%",x*100)}
    func p0(_ x:Double)->String {String(format:"%.0f%%",x*100)}
    /// Mean change wording: |Δ| < 0.5%p similar, else better / worse.
    func compare(_ a:Double,_ b:Double)->(String,NarrativeLine.Tone) {
        let d=a-b
        if abs(d)<0.005 {return ("비슷했어요",.plain)}
        return d>0 ? ("좋았어요",.good):("나빴어요",.bad)
    }
    func modeLine(_ c:StageStatCell,_ s:Int,_ plan:Bool)->NarrativeLine {
        let mean=c.mean ?? 0,tone:NarrativeLine.Tone=mean>=0 ? .good:.bad
        if plan {
            let stop=c.hit_stop.map{", 손절에 먼저 걸린 경우 \(p0($0))"} ?? ""
            return NarrativeLine(text:"손절·1차 목표를 지키면 평균 \(p2(mean))\(stop)예요 (\(c.n)건).",tone:tone)
        }
        let k=Int(((c.win ?? 0)*10).rounded())
        if s==5 {return NarrativeLine(text:"종가 손절·1차 목표·최대 60일로 정리하면 평균 \(p2(mean)), 10번 중 약 \(k)번 이익이었어요 (\(c.n)건).",tone:tone)}
        return NarrativeLine(text:"\(days)일 보유하면 과거 평균 \(p2(mean)), 10번 중 약 \(k)번 올랐어요 (\(c.n)건).",tone:tone)
    }
    /// Pooled cell of gauge 'c:buy-sell' keys with at least minBuy buy votes.
    func pooledBuy(_ g:StageGaugeTable?,_ s:Int,_ h:String,minBuy:Int)->(n:Int,mean:Double)? {
        let cells=g?[strategy]?[String(s)]?[h] ?? [:]
        var n=0,sum=0.0
        for (k,c) in cells where k.hasPrefix("c:") {
            let parts=k.dropFirst(2).split(separator:"-")
            guard let b=parts.first.flatMap({Int($0)}),b>=minBuy,let m=c.mean else {continue}
            n+=c.n;sum+=m*Double(c.n)
        }
        return n>0 ? (n,sum/Double(n)):nil
    }
    func narrative()->[NarrativeSection] {
        guard let u=StageV2Bundle.universe else {return []}
        var out:[NarrativeSection]=[]
        let plan=planOn,h=horizon(stage)
        let base=cell(u.stats,stage)
        let rsiOn=withRSI && stage>0
        let matched=withGauge ? gaugeCell(u.by_gauge,stage,30):nil
        let shown=rsiOn ? rsiCell(u.by_rsi,stage):withGauge ? matched?.cell:base
        // 1) What the numbers say now.
        var now:[NarrativeLine]=[]
        if let b=base,b.n>0 {now.append(modeLine(b,stage,plan))} else {now.append(NarrativeLine(text:"S&P 500에서 이 단계까지 간 기록이 없어요.",tone:.note))}
        if rsiOn,let r=rsiNow,let bm=base?.mean {
            if let c=shown,c.n>0,let m=c.mean {
                let (w,t)=compare(m,bm)
                now.append(NarrativeLine(text:"지금과 같은 \(Self.rsiText(Self.rsiKey(r))) 구간만 보면 평균 \(p2(m))(\(c.n)건)로 전체(\(p2(bm)))보다 \(w).".replacingOccurrences(of:"보다 비슷했어요",with:"와 비슷했어요"),tone:t))
            } else {now.append(NarrativeLine(text:"지금과 같은 RSI 구간의 기록이 없어요.",tone:.note))}
        }
        if withGauge,let bm=base?.mean {
            if let m=matched,let mm=m.cell.mean {
                let (w,t)=compare(mm,bm)
                now.append(NarrativeLine(text:"지금과 같은 보조지표 상황만 보면 평균 \(p2(mm))(\(m.cell.n)건)로 전체(\(p2(bm)))보다 \(w).".replacingOccurrences(of:"보다 비슷했어요",with:"와 비슷했어요"),tone:t))
            } else {now.append(NarrativeLine(text:"지금과 같은 보조지표 상황의 기록이 없어요.",tone:.note))}
        }
        if let c=shown,c.n>0,c.n<30 {now.append(NarrativeLine(text:"건수가 적어(30건 미만) 우연일 수 있어요.",tone:.note))}
        out.append(NarrativeSection(title:"지금 숫자가 말하는 것",lines:now))
        // 2) Buy now or wait, per dip (repeated candidates within 10 sessions count once).
        // Both sides use the plan result (stop on a close, T1, 60 sessions). Stage 2 is not a waiting
        // step in stage-v3 (the plan is set again on the reaction bar), so the waits are Stage 3 and 4.
        // Reach probability = episodes that got there / episodes at the current stage ('20' counts).
        var decide:[NarrativeLine]=[]
        func risk(_ c:StageStatCell)->String {c.hit_stop.map{", 손절 먼저 \(p0($0))"} ?? ""}
        if (1...3).contains(stage),let n0=u.stats[strategy]?[String(stage)]?["20"]?.n,n0>0 {
            let cur=u.stats[strategy]?[String(stage)]?["plan"]
            let cm=cur?.mean ?? 0
            if let cur,let m=cur.mean {
                let label:String=stage==1 ? "지금 사면(참고 계획대로)":"지금 사면(지지 구간 계획대로)"
                let text:String=label+": 평균 \(p2(m))\(risk(cur)) (\(cur.n)건)"
                decide.append(NarrativeLine(text:text,tone:m>=0 ? .good:.bad))
            } else {
                decide.append(NarrativeLine(text:"지금은 손절·목표 계획이 기준을 못 넘어, 같은 잣대로 비교할 '지금 사면' 기록이 없어요.",tone:.note))
            }
            var best:(s:Int,ev:Double,c:StageStatCell)?
            for s in (stage+1)...4 where s>=3 {
                guard let c=u.stats[strategy]?[String(s)]?["plan"],c.n>=30,let m=c.mean,let ns=u.stats[strategy]?[String(s)]?["20"]?.n else {continue}
                let p=min(1,Double(ns)/Double(n0))
                let ev=p*m
                decide.append(NarrativeLine(text:"Stage \(Self.names[s])까지 기다리면: 갈 확률 \(p0(p)), 가서 사면 평균 \(p2(m))\(risk(c)) → 눌림 1번당 \(p2(ev))",tone:.plain))
                if ev>(best?.ev ?? -1) {best=(s,ev,c)}
            }
            if let b=best,cur != nil {
                let diff=b.ev-cm
                var t=abs(diff)<0.003 ? "과거 통계상 기대값은 지금 사는 것과 기다리는 것이 비슷했어요."
                    : diff>0 ? "과거 통계상 기대값은 Stage \(Self.names[b.s])까지 기다리는 쪽이 \(p2(diff))p 더 컸어요."
                    : "과거 통계상 기대값은 지금 사는 쪽이 \(p2(-diff))p 더 컸어요."
                if let a=cur?.hit_stop,let z=b.c.hit_stop,a-z>=0.10 {t+=" 대신 손절 위험은 기다리는 쪽이 \(p0(a)) → \(p0(z))로 낮았어요."}
                decide.append(NarrativeLine(text:t,tone:.good))
            }
            if best != nil {decide.append(NarrativeLine(text:"눌림 한 번을 한 건으로 셌고, 못 가면 거래하지 않은 것(0%)으로 쳤어요. S&P 500 전체, 손절·1차 목표를 지킨 결과예요.",tone:.note))}
            else {decide.append(NarrativeLine(text:"다음 단계의 과거 건수가 적어(30건 미만) 비교하지 않았어요.",tone:.note))}
        }
        if !decide.isEmpty {out.append(NarrativeSection(title:"지금 살까, 기다릴까",lines:decide))}
        var past:[NarrativeLine]=[]
        if withGauge,let g=ticker?.gauge {
            let buy=g.votes.values.filter{$0==1}.count
            let curKey="c:\(buy)-\(g.votes.values.filter{$0 == -1}.count)"
            let cur=u.by_gauge?[strategy]?[String(stage)]?[h]?[curKey]
            if let p=pooledBuy(u.by_gauge,stage,h,minBuy:buy+1),p.n>=30,let cm=cur?.mean,p.mean-cm>=0.003 {
                past.append(NarrativeLine(text:"보조지표 매수 신호가 \(buy+1)개 이상이었던 경우는 평균 \(p2(p.mean))(\(p.n)건)로, 지금(매수 \(buy)개, \(p2(cm)))보다 좋았어요.",tone:.good))
            } else if buy==0 {
                past.append(NarrativeLine(text:"지금은 보조지표 매수 신호가 하나도 없어요. 반등 힘이 아직 확인되지 않은 상태예요.",tone:.note))
            }
        }
        if rsiOn,let r=rsiNow,let cm=shown?.mean {
            let cells=u.by_rsi?[strategy]?[String(stage)]?[h] ?? [:]
            let cur=Self.rsiKey(r)
            var best:(String,StageStatCell)?
            for (k,c) in cells where k != cur && c.n>=30 {if (c.mean ?? -1)>(best?.1.mean ?? -1) {best=(k,c)}}
            if let b=best,let m=b.1.mean,m-cm>=0.005 {
                past.append(NarrativeLine(text:"과거엔 \(Self.rsiText(b.0)) 구간이 평균 \(p2(m))(\(b.1.n)건)로 더 좋았어요.",tone:.good))
            } else {past.append(NarrativeLine(text:"RSI 구간에 따른 차이는 크지 않았어요.",tone:.plain))}
        }
        if !past.isEmpty {out.append(NarrativeSection(title:"과거엔 이랬어요",lines:past))}
        // 3) Stop line (plan mode only, at most two lines).
        var stop:[NarrativeLine]=[]
        if plan,let c=shown,c.n>0 {
            if let s=c.hit_stop,s>=0.5 {stop.append(NarrativeLine(text:"과거 같은 상황에서는 절반 이상(\(p0(s)))이 손절선에 먼저 닿았어요. 손절선을 특히 눈여겨볼 상황이에요.",tone:.bad))}
            let hold=withGauge ? gaugeCell(u.by_gauge,stage,30,key:"20")?.cell:u.stats[strategy]?[String(stage)]?["20"]
            if let m=c.mean,m<0,let hm=hold?.mean,hm>0 {
                stop.append(NarrativeLine(text:"손절 없이 버텼다면 평균 \(p2(hm))였지만, 중간 흔들림이 커서 손절선에 걸리는 경우가 많았어요(평균 최대 하락 \(p2(hold?.draw ?? 0))).",tone:.note))
            }
            if stop.count<2,let t=c.hit_t1,t>=0.5 {stop.append(NarrativeLine(text:"목표에 먼저 닿은 경우가 많았어요(\(p0(t))).",tone:.good))}
        } else if (1...4).contains(stage) {
            stop.append(NarrativeLine(text:"'계획대로 결과'를 켜면 손절·목표를 지켰을 때의 결과로 바꿔 볼 수 있어요.",tone:.plain))
        }
        if !stop.isEmpty {out.append(NarrativeSection(title:"손절선",lines:Array(stop.prefix(2))))}
        // 4) This ticker, one or two lines.
        if let t=ticker {
            let tc=rsiOn ? rsiCell(t.by_rsi,stage):withGauge ? gaugeCell(t.by_gauge,stage,10)?.cell:cell(t.stats,stage)
            var lines:[NarrativeLine]=[]
            if let c=tc,c.n>0,let m=c.mean {
                lines.append(NarrativeLine(text:"\(symbol)은 같은 조건으로 \(c.n)건, 평균 \(p2(m))였어요.",tone:m>=0 ? .good:.bad))
                if c.n<10 {lines.append(NarrativeLine(text:"건수가 적어 참고만 하세요.",tone:.note))}
            } else {lines.append(NarrativeLine(text:"\(symbol)은 같은 조건의 과거 기록이 없어요.",tone:.note))}
            out.append(NarrativeSection(title:"이 종목",lines:lines))
        }
        // 5) Conclusion.
        if let c=shown,c.n>0,let m=c.mean {
            let line=c.n<30 ? NarrativeLine(text:"건수가 적어 결론을 내리기 어려워요.",tone:.note)
                : m>=0 ? NarrativeLine(text:"과거 같은 상황에서는 평균적으로 벌었어요.",tone:.good)
                : NarrativeLine(text:"과거 같은 상황에서는 평균적으로 잃었어요.",tone:.bad)
            out.append(NarrativeSection(title:"결론",lines:[line]))
        }
        return out
    }
}

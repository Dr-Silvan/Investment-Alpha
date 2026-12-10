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
                else {StagePerformancePanel(symbol:symbol,strategy:strategy,current:stage,ticker:ticker)}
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
    init(symbol:String,strategy:String,current:Int,ticker:StageV2Ticker?) {
        self.symbol=symbol;self.strategy=strategy;self.current=current;self.ticker=ticker;_stage=State(initialValue:current)
    }
    static let names=["0 · 환경","1 · 신호","2 · 자리·손익비","3 · 반응 봉","4 · 진입","5 · 관리"]
    static let meaning=[
        "기준선 · 모든 거래일에 다음 날 시가로 샀을 때",
        "매수 후보 신호 다음 날 시가로 샀을 때",
        "자리·손익비 1.5:1을 통과한 신호, 다음 날 시가로 샀을 때",
        "반응 봉이 확인된 뒤 다음 날 시가로 샀을 때",
        "반응 봉 고가 돌파로 실제 진입한 가격에서",
        "진입 후 손절선 또는 20거래일 보유로 청산한 결과"]
    /// 선착순 결과 applies to stages 2–4 (the plan's stop and T1 exist there).
    var planOn:Bool {withPlan && (2...4).contains(stage)}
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
            if let c,c.n>0,let m=c.mean {VerdictLine(n:c.n,mean:m)}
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
            }
            if stage<5 && !planOn {Picker("보유 기간",selection:$days) {ForEach([2,10,20],id:\.self){Text("\($0)거래일").tag($0)}}.pickerStyle(.segmented)}
            Toggle(isOn:$withPlan) {Text("선착순 결과 · 손절·1차 목표·20일 중 먼저 닿은 것으로 청산").font(.callout.weight(.semibold))}
                .toggleStyle(.checkbox)
            if withPlan && !planOn {Text("선착순 결과는 손절·목표가 정해지는 Stage 2~4에서만 볼 수 있습니다.").font(.callout).foregroundStyle(Desk.yellow)}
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

/// One plain-language line on top of a card: did the past cases make or lose money on average.
private struct VerdictLine:View {
    let n:Int;let mean:Double
    var body:some View {
        let avg=String(format:"평균 %+.2f%% (%d건)",mean*100,n)
        let few=n<30
        let text=few ? "\(avg): 건수가 적어 우연일 수 있어요"
            : mean>=0 ? "\(avg): 과거 같은 상황에서는 평균적으로 벌었어요"
            : "\(avg): 과거 같은 상황에서는 평균적으로 잃었어요"
        let color:Color=few ? Desk.yellow:(mean>=0 ? Desk.green:Desk.red)
        let icon=few ? "questionmark.circle.fill":(mean>=0 ? "hand.thumbsup.fill":"hand.thumbsdown.fill")
        return Label(text,systemImage:icon).font(.callout.weight(.semibold)).foregroundStyle(color)
            .padding(.horizontal,10).padding(.vertical,6)
            .background(color.opacity(0.12),in:RoundedRectangle(cornerRadius:8))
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
                Label(String(format:"20일 만료 %.0f%%",time*100),systemImage:"clock").foregroundStyle(Desk.ink)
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
            let how=["target":"목표 도달","stop":"손절","time":"20일 만료"][p.how] ?? p.how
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

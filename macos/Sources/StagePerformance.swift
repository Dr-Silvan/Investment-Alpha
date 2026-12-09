import SwiftUI

// Stage v2 per-stage outcome rates (edge_lab.stage_stats). Research display only.
struct StageStatCell:Decodable {let n:Int;let win:Double?;let mean:Double?;let gain:Double?;let draw:Double?}
/// strategy → stage "0"…"5" → holding days "2"/"10"/"20" (stage 5: "rule")
typealias StageStatTable=[String:[String:[String:StageStatCell]]]
/// Same results split by the analysis gauge on the decision day:
/// strategy ("*" for the stage 0 baseline) → stage → days → key ("x:…" nine votes, "c:buy-sell", "r:sell share").
typealias StageGaugeTable=[String:[String:[String:[String:StageStatCell]]]]
/// The gauge now: votes per indicator (1 buy, 0 neutral, −1 sell) and its matching keys, finest first.
struct StageGaugeNow:Decodable {let votes:[String:Int];let keys:[String]}
struct StageV2Ticker:Decodable {let start:String;let end:String;let stats:StageStatTable;let by_gauge:StageGaugeTable?;let gauge:StageGaugeNow?}
struct StageV2Universe:Decodable {let universe:String;let tickers:Int;let start:String;let end:String;let stats:StageStatTable;let by_gauge:StageGaugeTable?}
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
    @State private var days=20
    @State private var withGauge=false
    init(symbol:String,strategy:String,current:Int,ticker:StageV2Ticker?) {
        self.symbol=symbol;self.strategy=strategy;self.current=current;self.ticker=ticker;_stage=State(initialValue:current)
    }
    static let names=["0 · 환경","1 · 신호","2 · 자리·손익비","3 · 반응 봉","4 · 진입","5 · 관리"]
    static let meaning=[
        "기준선 · 모든 거래일에 다음 날 시가로 샀을 때",
        "매수 후보 신호 다음 날 시가로 샀을 때",
        "자리·손익비 2:1을 통과한 신호, 다음 날 시가로 샀을 때",
        "반응 봉이 확인된 뒤 다음 날 시가로 샀을 때",
        "반응 봉 고가 돌파로 실제 진입한 가격에서",
        "진입 후 손절선 또는 20거래일 보유로 청산한 결과"]
    func cell(_ table:StageStatTable?,_ s:Int)->StageStatCell? {table?[strategy]?[String(s)]?[s==5 ? "rule":String(days)]}
    func pct(_ x:Double?,signed:Bool=false)->String {x.map{String(format:signed ? "%+.2f%%":"%.1f%%",$0*100)} ?? "—"}
    func metric(_ title:String,_ value:String,_ color:Color=Desk.ink)->some View {
        VStack(alignment:.leading,spacing:4) {Text(title).font(.caption);Text(value).font(.system(size:20,weight:.bold)).foregroundStyle(color)}.frame(maxWidth:.infinity,alignment:.leading)
    }
    /// Finest matching key with at least minN cases; otherwise the largest coarser match (shown as 표본 적음).
    func gaugeCell(_ g:StageGaugeTable?,_ s:Int,_ minN:Int)->(cell:StageStatCell,key:String)? {
        guard let keys=ticker?.gauge?.keys else {return nil}
        let cells=g?[s==0 ? "*":strategy]?[String(s)]?[s==5 ? "rule":String(days)] ?? [:]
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
    func card(_ title:String,_ period:String,_ table:StageStatTable?,_ gauge:StageGaugeTable?=nil,minN:Int=30)->some View {
        let plain=cell(table,stage)
        let matched=withGauge ? gaugeCell(gauge,stage,minN):nil
        let c=withGauge ? matched?.cell:plain
        let base=stage==0 || stage==5 ? nil:(withGauge ? gaugeCell(gauge,0,minN)?.cell:cell(table,0))
        return VStack(alignment:.leading,spacing:12) {
            HStack {Text(title).font(.headline);Spacer();Text("\(c?.n ?? 0)건").font(.caption)}
            Text(period).font(.caption)
            if withGauge {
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
            if (c?.n ?? 0)==0 && !withGauge {
                Label(stage==current && stage>0 ? "과거엔 이 단계까지 간 적 없음 · 지금 회차가 처음":"이 기간에 이 단계까지 간 사례 없음",systemImage:"info.circle")
                    .font(.callout).foregroundStyle(Desk.yellow)
            }
            else if (c?.n ?? 0)<30 {Label("표본 적음 · 30건 미만",systemImage:"info.circle").font(.caption).foregroundStyle(Desk.yellow)}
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
            Text(strategy).font(.title3.bold())
            HStack(spacing:10) {
                Menu {
                    ForEach(0..<6,id:\.self) {s in
                        Button {stage=s} label:{s==current ? Label("Stage "+Self.names[s]+" (현재)",systemImage:"checkmark"):Label("Stage "+Self.names[s],systemImage:"circle")}
                    }
                } label:{
                    HStack(spacing:6) {Text("Stage "+Self.names[stage]).font(.headline);Image(systemName:"chevron.down").font(.caption)}
                }.menuStyle(.borderlessButton).fixedSize().padding(.horizontal,10).padding(.vertical,6)
                    .background(Desk.yellow.opacity(0.12),in:RoundedRectangle(cornerRadius:8))
                if stage==current {Text("현재 단계").font(.caption).foregroundStyle(Desk.yellow)}
                else {Button("현재 단계로") {stage=current}.buttonStyle(.borderless).font(.caption)}
            }
            Text(Self.meaning[stage]).font(.callout)
            if stage<5 {Picker("보유 기간",selection:$days) {ForEach([2,10,20],id:\.self){Text("\($0)거래일").tag($0)}}.pickerStyle(.segmented)}
            if let g=ticker?.gauge {
                Toggle(isOn:$withGauge) {
                    let buy=g.votes.values.filter{$0==1}.count,sell=g.votes.values.filter{$0 == -1}.count
                    Text("보조지표 같은 상황만 · 지금 매수 \(buy) · 매도 \(sell) · 중립 \(g.votes.count-buy-sell)").font(.callout.weight(.semibold))
                }.toggleStyle(.checkbox)
                if withGauge && StageV2Bundle.universe?.by_gauge==nil {
                    Text("S&P 500 집계 파일에 보조지표 구분이 아직 없습니다.").font(.callout).foregroundStyle(Desk.yellow)
                }
            }
            if let u=StageV2Bundle.universe {card("S&P 500 · 10년 · \(u.tickers)종목","\(u.start) ~ \(u.end)",u.stats,u.by_gauge,minN:30)}
            else {Text("S&P 500 집계 파일을 찾지 못했습니다.").foregroundStyle(Desk.yellow)}
            if let t=ticker {card("이 종목 · \(symbol)","\(t.start) ~ \(t.end) · 분석 기준일까지 저장 일봉",t.stats,t.by_gauge,minN:10)}
            else {Text("이 종목의 단계별 성과를 계산하지 못했습니다.").foregroundStyle(Desk.yellow)}
            Text("성공률은 매수·매도 각 0.1% 비용을 뺀 수익이 0보다 큰 비율입니다. 같은 종목의 반복 신호가 겹쳐 있어 검증 결과가 아니라 과거 기술 통계이며, S&P 500 · S&P 400 최종 판정에서 검증을 통과한 전략은 없습니다.")
                .font(.caption).fixedSize(horizontal:false,vertical:true)
        }.padding(16)
    }
}

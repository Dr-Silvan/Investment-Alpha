import SwiftUI

// Stage v2 per-stage outcome rates (edge_lab.stage_stats). Research display only.
struct StageStatCell:Decodable {let n:Int;let win:Double?;let mean:Double?;let gain:Double?;let draw:Double?}
/// strategy → stage "0"…"5" → holding days "2"/"10"/"20" (stage 5: "rule")
typealias StageStatTable=[String:[String:[String:StageStatCell]]]
struct StageV2Ticker:Decodable {let start:String;let end:String;let stats:StageStatTable}
struct StageV2Universe:Decodable {let universe:String;let tickers:Int;let start:String;let end:String;let stats:StageStatTable}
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
    func card(_ title:String,_ period:String,_ table:StageStatTable?)->some View {
        let c=cell(table,stage),base=stage==0 || stage==5 ? nil:cell(table,0)
        return VStack(alignment:.leading,spacing:12) {
            HStack {Text(title).font(.headline);Spacer();Text("\(c?.n ?? 0)건").font(.caption)}
            Text(period).font(.caption)
            HStack {metric("성공률",pct(c?.win));metric("평균 수익률",pct(c?.mean,signed:true),(c?.mean ?? 0)>=0 ? Desk.green:Desk.red)}
            if (c?.n ?? 0)==0 {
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
            if strategy.hasPrefix("Laser") {
                Text("Laser는 Stage v2 매수 신호에서 제외되어 단계별 성과를 집계하지 않습니다.").foregroundStyle(Desk.yellow)
            } else {
                if let u=StageV2Bundle.universe {card("S&P 500 · 10년 · \(u.tickers)종목","\(u.start) ~ \(u.end)",u.stats)}
                else {Text("S&P 500 집계 파일을 찾지 못했습니다.").foregroundStyle(Desk.yellow)}
                if let t=ticker {card("이 종목 · \(symbol)","\(t.start) ~ \(t.end) · 분석 기준일까지 저장 일봉",t.stats)}
                else {Text("이 종목의 단계별 성과를 계산하지 못했습니다.").foregroundStyle(Desk.yellow)}
            }
            Text("성공률은 매수·매도 각 0.1% 비용을 뺀 수익이 0보다 큰 비율입니다. 같은 종목의 반복 신호가 겹쳐 있어 검증 결과가 아니라 과거 기술 통계이며, S&P 500 · S&P 400 최종 판정에서 검증을 통과한 전략은 없습니다.")
                .font(.caption).fixedSize(horizontal:false,vertical:true)
        }.padding(16)
    }
}

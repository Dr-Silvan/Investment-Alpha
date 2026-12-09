import SwiftUI

final class PerformanceSelection:ObservableObject {
    static let shared=PerformanceSelection()
    @Published var query=PerformanceQuery()
    private var configured=false
    @Published var contextDate=""
    @Published var contextTrend="미확인"
    @Published var contextFeatures:[String:String]=[:]
    @Published var indicatorKeys:[String]=[""]
    let indicators=["RSI구간","Stochastic","MACD","CMF","OBV","Harmonics"]
    func chooseIndicator(_ key:String,at index:Int) {
        guard indicatorKeys.indices.contains(index) else {return}
        let old=indicatorKeys[index]
        if !old.isEmpty {query.filters.removeValue(forKey:old)}
        indicatorKeys[index]=key
        if !key.isEmpty {query.filters[key]=contextFeatures[key] ?? "미확인"}
    }
    func removeFilter(_ key:String) {
        query.filters.removeValue(forKey:key)
        indicatorKeys=indicatorKeys.filter{$0 != key}
        if indicatorKeys.isEmpty {indicatorKeys=[""]}
    }
    func clearFilters() {query.filters=[:];query.layer="전체";query.firstOnly=false;indicatorKeys=[""]}
    func configure(_ summary:PerformanceSummary,symbol:String,session:String?,kind:String?,strategy:String? = nil) {
        contextDate=session ?? summary.asof
        let context=summary.records.filter{$0.session==contextDate && ["상승","하락","혼재"].contains($0.features["시장 추세"] ?? "")}.sorted{($0.provenance=="실제 관측" ? 1:0)>($1.provenance=="실제 관측" ? 1:0)}
        let wasContext=query.filters["시장 추세"]==contextTrend && contextTrend != "미확인"
        contextTrend=context.first?.features["시장 추세"] ?? "미확인"
        if wasContext {query.filters["시장 추세"]=contextTrend=="미확인" ? nil:contextTrend}
        let localContext=summary.records.filter{$0.ticker==symbol && $0.session==contextDate}.sorted {
            let a=$0.provenance=="실제 관측" || $0.cohort=="실시간 누적" || $0.cohort=="기존 기록 분석"
            let b=$1.provenance=="실제 관측" || $1.cohort=="실시간 누적" || $1.cohort=="기존 기록 분석"
            return a && !b
        }
        contextFeatures=localContext.first?.features ?? [:]
        for key in indicatorKeys where !key.isEmpty {query.filters[key]=contextFeatures[key] ?? "미확인"}
        if let strategy=strategy {query.strategy=strategy;query.kind="매수";query.rule="current/"+strategy;query.cohort="현재 전략의 성과";if ![2,10,20].contains(query.days){query.days=20};configured=true;reconcile(summary);return}
        let candidates=summary.records.filter{$0.ticker==symbol && $0.cohort == "현재 전략의 성과" && (session==nil || $0.session==session!)}
        if let row=candidates.sorted(by:{($0.session,$0.kind == kind ? 1:0)>($1.session,$1.kind == kind ? 1:0)}).first {
            let previousStrategy=query.strategy
            query.strategy=row.strategy;query.kind=row.kind
            if !configured || previousStrategy != row.strategy {query.days=row.strategy=="Swing" ? 10:row.strategy=="Discount" ? 2:21}
            if !configured {query.cohort="현재 전략의 성과";query.rule=row.rule}
            configured=true
            reconcile(summary)
        } else {reconcile(summary)}
    }
    func reconcile(_ summary:PerformanceSummary) {
        if query.strategy=="Harmonics" {query.kind="매수"}
        if query.strategy=="Laser" {query.strategy="Swing"}  // Laser removed (2026-12-09)
        query.days=[2,10,20].contains(query.days) ? query.days:(query.strategy=="Swing" ? 10:2)
        let candidates=summary.records.filter{$0.strategy==query.strategy && $0.kind==query.kind && $0.cohort==query.cohort}
        if !candidates.contains(where:{$0.rule==query.rule}) {query.rule=candidates.sorted{$0.session>$1.session}.first?.rule ?? ""}
        if query.strategy != "Discount" {query.layer="전체"}
    }
}
struct PerformancePanel:View {
    let summary:PerformanceSummary;let symbol:String;var compact=false;var open:(()->Void)?=nil
    @ObservedObject var selection=PerformanceSelection.shared
    var filtered:[PerformanceRecord]{selection.query.filtered(summary.records)}
    var local:PerformanceStats{PerformanceStats(rows:filtered.filter{$0.ticker==symbol})}
    var overall:PerformanceStats{PerformanceStats(rows:filtered)}
    var body:some View {
        VStack(alignment:.leading,spacing:16) {
            HStack {Text("현재 전략의 성과").font(.system(size:17,weight:.semibold,design:.serif));Spacer();Text("체결 후 \(selection.query.days)거래일").font(.caption).foregroundStyle(Desk.muted)}
            HStack(spacing:12) {
                Picker("전략",selection:$selection.query.strategy){ForEach(["Swing","Discount","Harmonics"],id:\.self){Text($0)}}.labelsHidden().frame(width:130)
                    .onChange(of:selection.query.strategy){_,_ in selection.reconcile(summary)}
                Picker("신호",selection:$selection.query.kind){Text("의심").tag("의심");Text("매수").tag("매수")}.pickerStyle(.segmented).frame(width:130)
                    .onChange(of:selection.query.kind){_,_ in selection.reconcile(summary)}
                Picker("기간",selection:$selection.query.days){ForEach([2,10,20],id:\.self){Text("\($0)거래일").tag($0)}}.labelsHidden().frame(width:125)
                Spacer(minLength:0)
            }
            filterBar
            if !selection.query.filters.isEmpty {
                LazyVGrid(columns:[GridItem(.adaptive(minimum:190),alignment:.leading)],alignment:.leading,spacing:6) {
                    ForEach(selection.query.filters.keys.sorted(),id:\.self){key in
                        Button {selection.removeFilter(key)} label:{Label(displayName(key)+" · "+(selection.query.filters[key] ?? "미확인"),systemImage:"xmark.circle.fill")
                            .font(.caption)
                            .padding(.horizontal,10)
                            .padding(.vertical,7)
                            .background(Desk.green.opacity(0.09),in:Capsule())}
                            .buttonStyle(.plain)
                            .foregroundStyle(Desk.green)
                    }
                }
                HStack {Text("필터 적용 · 선택 조건 모두 일치").font(.caption2).foregroundStyle(Desk.muted);Spacer();Button("모두 해제"){selection.clearFilters()}.font(.caption)}
                if selection.query.filters.values.contains("미확인") {Text("선택한 지표의 당일 자료가 없습니다. ‘미확인’인 과거 사례만 표시하며 상승·하락으로 추정하지 않습니다.").font(.caption).foregroundStyle(Desk.yellow)}
            }
            if overall.rows.isEmpty {Label("조건에 맞는 사례가 없습니다. 필터를 줄여 비교해보세요.",systemImage:"line.3.horizontal.decrease.circle").font(.caption).foregroundStyle(Desk.muted)}
            if compact {
                comparisonCard("이 종목 · \(symbol)",local)
                comparisonCard("관측 종목군 · \(Set(selection.query.base(summary.records).map(\.ticker)).count)종목",overall)
                Button("전략 성과 자세히 보기 ↗"){open?()}.frame(maxWidth:.infinity,alignment:.trailing)
            } else {
                HStack(alignment:.top,spacing:14){comparisonCard("이 종목 · \(symbol)",local);comparisonCard("관측 종목군 · \(Set(selection.query.base(summary.records).map(\.ticker)).count)종목",overall)}
                detailCards
            }
            Text("체결일 0일차 · 선택 기간 뒤 종가 평가 · 비용·배당 제외").font(.caption2).foregroundStyle(Desk.muted)
        }.padding(compact ? 16:4).foregroundStyle(Desk.ink)
    }
    var filterBar:some View {
        VStack(alignment:.leading,spacing:8) {
            HStack(spacing:10) {
                Text(selection.contextDate).font(.caption.monospaced())
                Toggle("필터 적용",isOn:Binding(get:{selection.contextTrend != "미확인" && selection.query.filters["시장 추세"]==selection.contextTrend},set:{enabled in selection.query.filters["시장 추세"]=enabled ? selection.contextTrend:nil})).toggleStyle(.checkbox).disabled(selection.contextTrend=="미확인")
                indicatorPicker(0)
                Button {if selection.indicatorKeys.count<selection.indicators.count {selection.indicatorKeys.append("")}} label:{Image(systemName:"plus.circle.fill")
                    .font(.title3)}
                    .buttonStyle(.plain)
                    .help("보조지표 필터 추가")
                    .accessibilityLabel("보조지표 필터 추가")
                    .disabled(selection.indicatorKeys.contains("") || selection.indicatorKeys.count>=selection.indicators.count)
                Spacer(minLength:0)
            }
            if selection.indicatorKeys.count>1 {
                ForEach(1..<selection.indicatorKeys.count,id:\.self){i in HStack {indicatorPicker(i)
                Button {guard selection.indicatorKeys.indices.contains(i) else {return}
                let key=selection.indicatorKeys[i]
                selection.indicatorKeys.remove(at:i)
                selection.query.filters.removeValue(forKey:key)} label:{Image(systemName:"minus.circle")}.buttonStyle(.plain).accessibilityLabel("추가 지표 제거")
                Spacer()}}
            }
            Text("시장 체크는 해당 거래일 추세를, 지표 선택은 \(symbol)의 당시 상태를 적용합니다.").font(.caption2).foregroundStyle(Desk.muted)
        }.padding(12).background(Desk.ink.opacity(0.035),in:RoundedRectangle(cornerRadius:10))
    }
    func indicatorPicker(_ index:Int)->some View {
        Picker("보조지표",selection:Binding(get:{selection.indicatorKeys.indices.contains(index) ? selection.indicatorKeys[index] : ""},set:{selection.chooseIndicator($0,at:index)})) {
            Text("보조지표 선택").tag("")
            ForEach(selection.indicators.filter{!selection.indicatorKeys.contains($0) || (selection.indicatorKeys.indices.contains(index) && selection.indicatorKeys[index]==$0)},id:\.self){key in Text(displayName(key)).tag(key)}
        }.labelsHidden().frame(width:145).accessibilityLabel("보조지표 \(index+1)")
    }
    func displayName(_ key:String)->String {key=="RSI구간" ? "RSI 구간":key}
    func pct(_ x:Double?,signed:Bool=false)->String {x.map{String(format:signed ? "%+.2f%%":"%.1f%%",$0*100)} ?? "—"}
    func metric(_ title:String,_ value:String,_ color:Color=Desk.ink)->some View {
        VStack(alignment:.leading,spacing:5){Text(title).font(.caption).foregroundStyle(Desk.muted);Text(value).font(.system(size:20,weight:.semibold,design:.monospaced)).foregroundStyle(color).lineLimit(1).minimumScaleFactor(0.7)}.frame(maxWidth:.infinity,alignment:.leading)
    }
    func comparisonCard(_ title:String,_ stats:PerformanceStats)->some View {
        return VStack(alignment:.leading,spacing:12) {
            HStack {Text(title).font(.headline);Spacer();Text("완료 \(stats.count)건").font(.caption).foregroundStyle(Desk.muted)}
            HStack {metric("성공률",pct(stats.win));metric("평균 수익률",pct(stats.mean,signed:true),(stats.mean ?? 0)>=0 ? Desk.green:Desk.red)}
            if let notice=stats.sampleNotice {Label(notice,systemImage:"info.circle").font(.caption).foregroundStyle(Desk.muted)}
            Divider()
            HStack {metric("평균 최대 하락",pct(stats.draw,signed:true),Desk.red);metric("평균 최대 상승",pct(stats.gain,signed:true),Desk.green)}
        }.padding(16).frame(maxWidth:.infinity,alignment:.leading).background(Desk.sheet.opacity(0.75),in:RoundedRectangle(cornerRadius:12)).overlay(RoundedRectangle(cornerRadius:12).stroke(Desk.line.opacity(0.6)))
    }
    var detailCards:some View {
        VStack(alignment:.leading,spacing:14) {
            HStack {
                if selection.query.strategy=="Discount" {Picker("구간",selection:$selection.query.layer){Text("50·200일 통합").tag("전체");Text("50일").tag("50");Text("200일").tag("200")}.frame(width:220)}
                Toggle("겹치는 관찰 기간 제외",isOn:$selection.query.firstOnly).toggleStyle(.checkbox);Spacer()
            }
            HStack {metric("미체결 취소","\(overall.canceled)건");metric("평가 대기·불확실","\(overall.pending)건");metric("감지 지연 제외","\(overall.late)건")}.padding(14).background(Desk.ink.opacity(0.03),in:RoundedRectangle(cornerRadius:10))
            DisclosureGroup("추가 성과 비교") {
                Grid(alignment:.leading,horizontalSpacing:24,verticalSpacing:12) {
                    GridRow {Text("중앙 수익률");Text(pct(overall.median,signed:true));Text("실패율");Text(pct(overall.loss))}
                    GridRow {Text("최악의 가격 하락");Text(pct(overall.worst,signed:true));Text("종목 동일 비중 평균");Text(pct(overall.equalSymbol,signed:true))}
                    GridRow {Text("SPY 대비¹");Text(pct(overall.excess,signed:true));Text("이 종목 제외 평균");Text(pct(PerformanceStats(rows:filtered.filter{$0.ticker != symbol}).mean,signed:true))}
                }.font(.caption).padding(.vertical,10)
                Text("¹ 시가 체결·시장 자료 확보 사례만 비교합니다.").font(.caption2)
            }
            DisclosureGroup("분석 기준 · 규칙·자료 출처") {
                VStack(alignment:.leading,spacing:8) {
                    Text("과거 재현 \(filtered.filter{$0.provenance=="과거 재현"}.count)건 · 실제 관측 \(filtered.filter{$0.provenance=="실제 관측"}.count)건")
                    Text(summary.note)
                    Text("동일한 현재 규칙만 통합하며 중복은 실제 관측을 우선합니다. 관측 종목군에는 이 종목이 포함됩니다. 연구용 백수십 종목 결과는 혼합하지 않습니다. 현재 선정한 종목의 과거 재현이며 당시에도 같은 재무 기준을 통과했다는 뜻은 아닙니다. 시장 추세는 과거 SPY 대체 지표를 포함합니다.")
                    Text("30건 미만은 탐색용입니다. 필터를 늘리면 표본이 줄며, 30건 이상도 미래 성과를 보장하지 않습니다. 최대 변동은 진입가 대비이며 장중 체결일의 고저가는 제외합니다.")
                }.font(.caption).foregroundStyle(Desk.muted).padding(.vertical,8)
            }
            DisclosureGroup("포함된 거래 · \(filtered.count)건") {
                LazyVStack(alignment:.leading,spacing:8) {ForEach(filtered){r in HStack {Text(r.ticker).bold().frame(width:65,alignment:.leading)
                Text(r.session)
                Spacer()
                Text(status(r.status))
                Text(pct(r.returnValue,signed:true)).frame(width:90,alignment:.trailing)}.font(.caption.monospaced()).padding(8).background(Desk.ink.opacity(0.03),in:RoundedRectangle(cornerRadius:5))}}
            }
        }
    }
    func status(_ s:String)->String {["complete":"평가 완료","unfilled":"미체결 취소","late":"감지 지연 제외","filled":"평가 대기","waiting":"주문 대기","touch_uncertain":"체결 불확실","data_pending":"자료 대기"][s] ?? s}
}
struct PerformanceHover:View {
    let summary:PerformanceSummary;let symbol:String;let session:String;let label:String;var strategy:String? = nil;let open:()->Void
    @State private var shown=false
    @State private var pending:Task<Void,Never>?
    var body:some View {
        Button {pending?.cancel();configure();shown.toggle()} label:{HStack(spacing:10){Text(symbol).font(.system(size:23,weight:.bold,design:.monospaced));Text(label).font(.system(size:12,weight:.semibold)).padding(6).background(Desk.ink.opacity(0.06))}}.buttonStyle(.plain)
            .accessibilityLabel(symbol+" "+label+" 성과 비교")
            .onHover {inside in
                pending?.cancel()
                if inside && !shown {pending=Task {try? await Task.sleep(for:.milliseconds(300));guard !Task.isCancelled else{return};configure();shown=true}}
            }
            .popover(isPresented:$shown,arrowEdge:.bottom) {
                PerformancePanel(summary:summary,symbol:symbol,compact:true,open:{shown=false;open()}).frame(width:510).background(Desk.sheet)
            }
            .onDisappear{pending?.cancel()}
    }
    func configure(){PerformanceSelection.shared.configure(summary,symbol:symbol,session:session,kind:label=="매수 후보" ? "매수":"의심",strategy:strategy)}
}

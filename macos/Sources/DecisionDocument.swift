import CryptoKit
import SwiftUI

private struct DecisionReply:Decodable {let ok:Bool;let item:DecisionItem?;let error:String?}
private struct DecisionItem:Decodable {
    let ticker:String;let session:String;let config_hash:String;let performance_ruleset:String;var stage:DecisionStage;var plan:DecisionPlan
    let chart:[DecisionBar];var clusters:DecisionClusters;var conflicts:[String]
    let indicators:[String:DecisionIndicator];let atr14:Double?;let atr200:Double?;let atr_ratio:Double?
    let freshness_note:String?
    let stage_v2_stats:StageV2Ticker?;let stage_v2_error:String?
    let general_swings:[DecisionSwing]
    let divergences:[DecisionDivergence]?
    let recent:DecisionRecent?
    var source_strategy:DecisionStrategy
    let strategy_documents:[DecisionStrategyDocument]
    func selecting(_ index:Int)->DecisionItem {
        var result=self
        if strategy_documents.indices.contains(index) {
            let d=strategy_documents[index]
            result.source_strategy=d.source_strategy;result.stage=d.stage;result.plan=d.plan;result.clusters=d.clusters;result.conflicts=d.conflicts
        }
        return result
    }
}
private struct DecisionStrategyDocument:Decodable {let source_strategy:DecisionStrategy;let stage:DecisionStage;let plan:DecisionPlan;let clusters:DecisionClusters;let conflicts:[String]}
private struct DecisionStrategy:Decodable {let strategy_id:String;let name:String;let status:String;let reason:String;let session:String;let original_buy_signal:Bool;let primary_levels:[DecisionPrimary];let origin:String;let original_event_id:String?}
private struct DecisionPrimary:Decodable {let price:Double?;let source:String;let as_of:String?;let role:String;let validity:String}

private struct DecisionSwing:Decodable {let kind:String;let label:String?;let price:Double;let pivot_session:String;let confirmed_session:String?;let intrabar_order_unknown:Bool}
private struct DecisionStage:Decodable {let lifecycle:String
let stage:Int
let peak_stage:Int
let stage_dwell_sessions:Int
let assessment:String
let contact_session:String?
let current_conditions:[String:DecisionCondition]
let invalidation_price:Double?
let frozen_source:DecisionStrategy?
let history_status:String?
let evidence:[String:DecisionStageEvidence]
let transitions:[DecisionTransition]
// Stage v2 (edge_lab) fields; absent only when the v2 calculation failed.
let version:String?;let focus:String?;let summary:String?;let principles:[String]?;let validation:String?
let strategy:String?;let grade:String?;let score:Int?;let badge:String?;let chart:StageChart?;let entry_window:EntryWindow?}
/// A live divergence at the analysis date (price pivot vs indicator pivot, confirmed, not yet broken).
private struct DecisionDivergence:Decodable {let indicator:String;let vote:String;let first:String;let second:String;let confirmed:String}
private struct DecisionStageEvidence:Decodable {let session:String;let reason:String}
private struct DecisionTransition:Decodable {let session:String;let reason:String}
private struct DecisionCondition:Decodable {let status:String;let reason:String}
private struct DecisionPlan:Decodable {let status:String;let entry:Double?;let stop:Double?;let target:Double?;let max_entry:Double?;let rr:Double?;let entry_quality:String?;let note:String?;let stop_basis:[DecisionBasis];let target_basis:DecisionBasis?
    /// 2nd target and exit mode ('H' = half at each target, stop to entry after the first).
    var target2:Double?=nil;var exit:String?=nil
}
/// Virtual trade measured from the latest close (or the real entry of a held position), never from a hypothetical fill.
private struct TradeBasis {
    let price:Double;let held:Bool;let stop:Double;let target:Double
    var loss:Double {(stop-price)/price*100}
    var gain:Double {(target-price)/price*100}
    var rr:Double? {price>stop ? (target-price)/(price-stop) : nil}
    var redShare:Double {min(1,max(0,(price-stop)/(target-stop)))}
}
/// Last six sessions (oldest first) for short-term gauge reads.
private struct DecisionRecent:Decodable {
    let close:[Double];let MACD:[Double?];let MACD_signal:[Double?];let RSI:[Double?];let Stochastic:[Double?]
}
private struct DecisionBasis:Decodable {let source:String;let price:Double;let as_of:String;let tier:String}
private struct DecisionBar:Decodable {let date:String;let close:Double}
private struct DecisionClusters:Decodable {let status:String;let items:[DecisionCluster]}
private struct DecisionCluster:Decodable {let low:Double;let high:Double;let distance_atr:Double;let levels:[DecisionLevel];let primary_price:Double;let primary:DecisionPrimary}
private struct DecisionLevel:Decodable {let price:Double;let sources:[DecisionSource]}
private struct DecisionSource:Decodable {let source:String}
private struct DecisionIndicator:Decodable {let current:Double?;let windows:[String:DecisionChange]}
private struct DecisionChange:Decodable {let status:String;let delta:Double?;let slope_per_session:Double?}

struct DecisionWorkspace:View {
    let events:[Signal]
    var companies:[CompanyItem] = []
    /// The day chosen in the timeline (nil = all days) and the ticker filter, so that
    /// Stage v2 episodes still in progress are listed alongside the day's new signals.
    var selectedDate:String? = nil
    var tickerFilter:String? = nil
    @State private var index=0
    @State private var strategyIndex=0
    @State private var item:DecisionItem?
    @State private var error=""
    @State private var loading=false
    @State private var tracker:StageTrackerState?
    @State private var summary:[String:SignalSummaryRow]=[:]
    @State private var summarizing=false
    @State private var showTable=false
    /// Account size for the suggested share count (1% of it at risk per trade); 0 = not set.
    @AppStorage("riskAccountUSD") private var riskAccount:Double=0
    /// Documents already read, kept across date/ticker changes for this app run (key: entry id + session).
    @MainActor private static var cache:[String:DecisionItem]=[:]
    nonisolated private static func key(_ e:DeskEntry)->String {e.id+"|"+e.session}
    /// Day's signals plus still-tracked episodes, highest Stage first once the summary is in.
    private var entries:[DeskEntry] {
        // "전체 날짜" shows today's snapshot (latest session + tracked); a picked date shows that day.
        let newest=max(tracker?.session ?? "",events.map(\.session).max() ?? "")
        let latest=newest
        let shown=selectedDate==nil ? events.filter{$0.session==newest}:events
        // A ticker already being tracked since an earlier day is not a new entry, even with a new signal today.
        var older=Set<String>()
        for item in tracker?.tracked.values.map({$0}) ?? [] where item.started<latest {older.insert(item.ticker)}
        var list=shown.map{e in
            DeskEntry(id:e.id,ticker:e.ticker,session:e.session,eventID:e.id,tracked:older.contains(e.ticker),
                      isNew:e.session==latest && !older.contains(e.ticker))
        }
        if let t=tracker,selectedDate==nil || selectedDate==t.session {
            // One page per ticker: a tracked ticker that also has a new signal shows once (the signal).
            let today=Set(list.map(\.ticker))
            let day=selectedDate ?? newest
            var added=Set<String>()
            for item in t.tracked.values.sorted(by:{($0.stage,$0.ticker)>($1.stage,$1.ticker)})
            where !today.contains(item.ticker) && !added.contains(item.ticker) && (tickerFilter==nil || item.ticker==tickerFilter) {
                added.insert(item.ticker)
                list.append(DeskEntry(id:"tracked|"+item.ticker,ticker:item.ticker,session:day,eventID:nil,tracked:true,isNew:item.started==day))
            }
        }
        let order=Dictionary(list.enumerated().map{($1.id,$0)},uniquingKeysWith:{a,_ in a})
        return list.sorted {a,b in
            StageGroup.before(summary[a.id],summary[b.id]) ?? ((order[a.id] ?? 0)<(order[b.id] ?? 0))
        }
    }
    private var selectedEvent:DeskEntry? {let e=entries;return e.isEmpty ? nil:e[min(index,e.count-1)]}
    private var symbol:String {selectedEvent?.ticker ?? ""}
    func number(_ x:Double?)->String {x.map{String(format:"%.2f",$0)} ?? "—"}
    var body:some View {
        VStack(alignment:.leading,spacing:14) {
            HStack {
                Button {showTable=true} label:{Label("요약표",systemImage:"tablecells")}.font(.headline).disabled(entries.isEmpty)
                if summarizing {ProgressView().controlSize(.small)}
                if let e=selectedEvent,e.isNew {NewSticker()} else if selectedEvent?.tracked==true {Text("추적 중").font(.caption.bold()).foregroundStyle(Desk.green)}
                Spacer()
                Button("이전") {index=max(0,index-1)}.disabled(index==0 || loading)
                Text("\(entries.isEmpty ? 0:index+1) / \(entries.count)").monospacedDigit()
                Button("다음") {index=min(entries.count-1,index+1)}.disabled(index>=entries.count-1 || loading)
            }
            .sheet(isPresented:$showTable) {
                // 요약표 is a one-day snapshot: the selected day, or the latest session in "전체 날짜".
                // Ended episodes from earlier days drop out; tracked ones are listed on the latest session only.
                let all=entries,day=selectedDate ?? all.map(\.session).max() ?? ""
                let today=all.enumerated().filter{$0.element.session==day}
                SignalSummaryTable(events:today.map(\.element),summary:summary,companies:companies,loading:summarizing) {i in index=today[i].offset}
            }
            if loading {ProgressView("\(symbol) 저장 일봉 재현 중…").frame(maxWidth:.infinity,maxHeight:.infinity)}
            else if !error.isEmpty {Text(error).foregroundStyle(Desk.red).frame(maxWidth:.infinity,maxHeight:.infinity)}
            else if let base=item {
                let x=base.selecting(strategyIndex)
                ScrollView {
                    VStack(alignment:.leading,spacing:22) {
                        HStack(alignment:.firstTextBaseline) {
                            Text(x.ticker).font(.system(size:34,weight:.bold))
                            Text(x.stage.badge ?? location(x.stage.lifecycle)).font(.headline).padding(8).background(Desk.yellow.opacity(0.12)).cornerRadius(8)
                            StageInformationButtons(symbol:x.ticker,strategy:x.stage.strategy ?? x.source_strategy.name,stage:x.stage.stage,
                                ticker:x.stage_v2_stats,company:companies.first{$0.ticker==x.ticker})
                                .id(x.source_strategy.strategy_id+"|"+x.session+"|"+String(x.stage.stage))
                            Spacer();Text(x.session+" 마감").foregroundStyle(Desk.muted)
                        }
                        if stale(x) || (x.freshness_note?.contains("읽기 보류") ?? false) {
                            Text(x.freshness_note ?? "자료 기준일 확인 필요").font(.caption).foregroundStyle(Desk.yellow)
                        }
                        Divider()
                        if let w=x.stage.entry_window {EntryWindowCard(w:w)}
                        HStack(alignment:.top) {
                            VStack(alignment:.leading,spacing:10) {
                                Text("현재 가격 · 저장 종가").foregroundStyle(Desk.muted)
                                Text("$"+number(x.chart.last?.close)).font(.system(size:30,weight:.bold))
                                if let m=x.stage.chart?.entry_mark,let c=x.chart.last?.close {
                                    let r=c/m.price-1
                                    Text(String(format:"매수 $%.2f (%@) · 수익률 %+.1f%%",m.price,String(m.session.suffix(5)).replacingOccurrences(of:"-",with:"/"),r*100))
                                        .font(.system(size:14,weight:.semibold)).foregroundStyle(r>=0 ? Desk.green:Desk.red)
                                }
                            }.frame(maxWidth:.infinity,alignment:.leading)
                            VStack(alignment:.leading,spacing:10) {
                                Text("분석 유형").foregroundStyle(Desk.muted)
                                Menu {
                                    ForEach(Array(base.strategy_documents.enumerated()),id:\.offset) {i,d in
                                        Button(d.source_strategy.name) {strategyIndex=i}
                                    }
                                } label: {
                                    HStack(spacing:6) {
                                        Text(x.source_strategy.name).font(.system(size:21,weight:.semibold))
                                        Image(systemName:"chevron.down").font(.caption)
                                    }
                                }.menuStyle(.borderlessButton).fixedSize()
                                Text((x.stage.version.map{$0.replacingOccurrences(of:"stage-v",with:"Stage v")} ?? "Stage")+" · 연구용 규칙").font(.caption).foregroundStyle(Desk.muted)
                                Text("Stage \(x.stage.stage) / 5").foregroundStyle(Desk.yellow)
                            }.frame(maxWidth:.infinity,alignment:.leading)
                        }
                        VStack(alignment:.leading,spacing:16) {
                            Text("반전 확인 진행 상황").font(.headline)
                            HStack {ForEach(0..<6) {step in VStack {
                                Capsule().fill(step==x.stage.stage ? Desk.yellow:step<x.stage.stage ? Desk.green:Desk.line).frame(height:10)
                                Text("\(step)").foregroundStyle(Desk.muted)
                            }}}
                            Text(focus(x)).font(.title3).foregroundStyle(Desk.yellow)
                            Text(stageSummary(x)).fixedSize(horizontal:false,vertical:true)
                            if let failure=base.stage_v2_error {Text(failure).font(.callout).foregroundStyle(Desk.red)}
                            DisclosureGroup("단계별 확인 근거") {
                                VStack(alignment:.leading,spacing:8) {
                                    ForEach(0..<6,id:\.self) {step in
                                        if let c=x.stage.current_conditions[String(step)] {
                                            HStack(alignment:.firstTextBaseline,spacing:8) {
                                                Image(systemName:c.status=="pass" ? "checkmark.circle.fill":c.status=="fail" ? "xmark.circle.fill":"circle")
                                                    .foregroundStyle(c.status=="pass" ? Desk.green:c.status=="fail" ? Desk.red:Desk.line)
                                                Text("Stage \(step) · "+c.reason).fixedSize(horizontal:false,vertical:true)
                                            }
                                        }
                                    }
                                    if let principles=x.stage.principles {
                                        Divider().padding(.vertical,4)
                                        Text("Stage v2 원칙").font(.headline)
                                        ForEach(principles,id:\.self) {Text($0).fixedSize(horizontal:false,vertical:true)}
                                        if let validation=x.stage.validation {Text(validation).foregroundStyle(Desk.yellow).fixedSize(horizontal:false,vertical:true)}
                                    }
                                }.font(.callout).padding(.top,8)
                            }
                        }.padding(18).background(Desk.ink.opacity(0.055)).cornerRadius(12)
                        VStack(alignment:.leading,spacing:12) {
                            Text("지금 차트에서 확인할 것").font(.headline)
                            Text(focus(x)).font(.title2).bold()
                            if x.stage.version != nil {
                                StageChartView(points:x.chart.map{StageChartPoint(date:$0.date,close:$0.close)},
                                               swings:x.general_swings.compactMap{s in s.label.map{StageChartSwing(label:$0,price:s.price,date:s.pivot_session)}},
                                               chart:x.stage.chart,session:x.session)
                                    .id(x.source_strategy.strategy_id+"|"+x.session)
                                if let s=x.stage.chart?.scenario {
                                    Text("↗ "+s.success+" · 목표 $"+number(s.target)).foregroundStyle(Desk.green)
                                    Text("↘ "+s.failure+" · 손절 $"+number(s.stop)).foregroundStyle(Desk.red)
                                } else {Text("시나리오 없음 · "+(x.stage.focus ?? "진행 중인 관찰 회차가 없습니다.")).foregroundStyle(Desk.yellow)}
                                if let c=x.stage.chart,!(c.bands ?? []).isEmpty {StageBandExplanation(chart:c).font(.callout)}
                            } else {
                                priceChart(x).frame(height:340)
                                scenarioExplanation(x)
                            }
                        }
                        Divider()
                        Text("핵심 분석").font(.title3).bold()
                        SignalGauge(votes:gaugeVotes(x))
                        VStack(alignment:.leading,spacing:18) {
                            Text("가상 매매 계획").font(.title3).bold()
                            if x.plan.status=="valid",!stale(x),x.stage.lifecycle=="Active" || x.stage.lifecycle=="Touched" {
                                if let t=basis(x) {tradeLines(x,t)}
                                Button {planTrade(x)} label:{Label("진입 결정 · 투자 장부에서 계획 만들기",systemImage:"square.and.pencil")}
                                    .buttonStyle(.borderedProminent).tint(Desk.green)
                                    .help("II · 투자 장부의 Trade planner를 열고 종목·진입·손절·목표·전략을 채워 둡니다. 저장은 직접 누릅니다.")
                            } else {
                                Text("계획 산정 보류").font(.title2).foregroundStyle(Desk.yellow)
                                Text(stale(x) ? "최신 거래일 자료를 갱신한 뒤 다시 판단합니다.":x.stage.stage==0 ? "활성 관찰 회차가 없습니다. 새로운 관찰 조건을 먼저 확인합니다.":"기존 가격대와 확정 구조로 유효한 진입·손절·목표 조합을 구성하지 못했습니다.")
                            }
                        }.padding(18).background(Desk.ink.opacity(0.055)).cornerRadius(12)
                        Divider()
                        Text("다음에 확인할 조건").font(.title3).bold()
                        Text("□ "+focus(x)).font(.title3)
                        Text("자료 신뢰도 · "+(stale(x) ? "갱신 필요":x.stage.assessment=="unknown" ? "일부 근거 미확인":"공급자 수정주가 대조 미검증")).foregroundStyle(Desk.yellow)
                        ForEach(x.conflicts,id:\.self) {Text($0).foregroundStyle(Desk.red)}
                        DisclosureGroup("계산 근거 자세히 보기") {
                            VStack(alignment:.leading,spacing:14) {
                        VStack(alignment:.leading,spacing:8) {
                            Text("현재 기존 전략 결과 · "+signalLabel(x.source_strategy.status)).font(.headline)
                            Text(sourceReason(x.source_strategy))
                            Text(x.source_strategy.original_event_id.map{"원본 감지 기록 · "+$0} ?? "저장 일봉으로 과거 재구성 · 원본 감지 기록 미연결").font(.caption).foregroundStyle(Desk.muted)
                            if let frozen=x.stage.frozen_source {
                                Text("관찰 시작 "+(x.stage.contact_session ?? "—")+" · "+sourceReason(frozen)).font(.callout).foregroundStyle(Desk.muted)
                            }
                            ForEach(Array(x.source_strategy.primary_levels.enumerated()),id:\.offset) {_,p in
                                if p.validity=="valid" {
                                    Text(p.source+"  $"+number(p.price)+" · 기준 "+(p.as_of ?? "미확인")).font(.callout)
                                }
                            }
                        }
                                ForEach(Array(x.clusters.items.enumerated()),id:\.offset) {_,g in
                                    Text("$\(number(g.low))–$\(number(g.high)) · 현재 종가와 원본 기준선 거리 \(number(g.distance_atr)) ATR14\n"+g.levels.flatMap{$0.sources.map{$0.source}}.joined(separator:" · "))
                                }
                                ForEach(x.indicators.keys.sorted(),id:\.self) {name in
                                    if let v=x.indicators[name] {Text("\(name) \(number(v.current)) · 3일 변화 \(number(v.windows["3"]?.delta)) · 5일 변화 \(number(v.windows["5"]?.delta))")}
                                }
                                Text("최고 단계 \(x.stage.peak_stage) · 현 단계 \(x.stage.stage_dwell_sessions)거래일 · 보조 점수 \(x.stage.score ?? 0)/5\nATR14 \(number(x.atr14)) / ATR200 \(number(x.atr200)) · 비율 \(number(x.atr_ratio))\n과거 재구성 · 초기 연구 가설 · 기존 알림 조건 불변")
                            }.padding(.top,14).frame(maxWidth:.infinity,alignment:.leading)
                        }

                    }.font(.system(size:14)).padding(20).frame(maxWidth:960).frame(maxWidth:.infinity)
                }.id(selectedEvent?.id)
            } else {Text("이 기간에 실제 감지된 신호가 없습니다.")}
        }.padding(20).background(Desk.paper).task(id:selectedEvent?.id){await load()}
        .task(id:events.map(\.id).joined(separator:",")) {
            tracker=await StageTrackerFile.load()
            let all=entries
            guard !all.isEmpty else {return}
            // Read every document ahead (disk cache first, three at a time) while the summary runs,
            // so switching tickers needs no wait.
            async let ahead:Void=Self.prefetch(all,from:index)
            summarizing=true
            let result=await SignalSummaryJob.run(all)
            guard !Task.isCancelled else {return}
            let previous=selectedEvent?.id
            summary=result;summarizing=false
            // Keep the open document when the order changes.
            // Start from the highest Stage unless the user already moved on; then keep their document.
            if index != 0,let previous,let i=entries.firstIndex(where:{$0.id==previous}) {index=i}
            await ahead
        }
    }
    private func metric(_ title:String,_ value:String)->some View {VStack(alignment:.leading,spacing:6){Text(title).font(.system(size:14,weight:.medium));Text(value).font(.system(size:20,weight:.bold))}.frame(maxWidth:.infinity,alignment:.leading)}
    private func location(_ s:String)->String { ["Unobserved":"감지 대기","Approaching":"접근 중","Touched":"접촉 확인","Active":"후속 반전 관찰","Expired":"관찰 만료","Invalidated":"구조 무효화"][s] ?? s }
    /// '진입 결정': open the ledger's Trade planner prefilled with this plan (nothing is saved automatically).
    private func planTrade(_ x:DecisionItem) {
        var payload:[String:Any]=["ticker":x.ticker,"strategy":x.stage.strategy ?? x.source_strategy.name,
                                  "stage":x.stage.stage,"session":x.session,"nonce":UUID().uuidString]
        if let v=basis(x)?.price ?? x.plan.entry {payload["entry"]=v}
        if let v=x.plan.stop {payload["stop"]=v}
        if let v=x.plan.target {payload["target"]=v}
        guard let data=try? JSONSerialization.data(withJSONObject:payload),let json=String(data:data,encoding:.utf8) else {return}
        NotificationCenter.default.post(name:.planTrade,object:json)
    }
    @ViewBuilder private func tradeLines(_ x:DecisionItem,_ t:TradeBasis)->some View {
        HStack {metric(t.held ? "보유 진입":"현재가 진입", "$"+number(t.price))
        metric("손절 후보","$"+number(t.stop)).help(x.plan.stop_basis.map{"손절 근거 · \($0.source) $\(number($0.price)) − ATR14 완충폭"}.joined(separator:"\n"))
        metric("저항 목표","$"+number(t.target)).help(x.plan.target_basis.map{"목표 근거 · \($0.source) $\(number($0.price)) · \($0.as_of)"} ?? "")}
        HStack {Text("손실 \(number(t.loss))%").foregroundStyle(Desk.red);Spacer();Text("수익 "+(t.gain>=0 ? "+":"")+number(t.gain)+"%").foregroundStyle(Desk.green)}
        GeometryReader {g in HStack(spacing:0) {Rectangle().fill(Desk.red).frame(width:g.size.width*t.redShare);Rectangle().fill(Desk.green)}}.frame(height:12).cornerRadius(6)
        HStack {Text("손익비 1 : "+number(t.rr));Spacer();Text("최대 진입가 $"+number(x.plan.max_entry))}
        if x.plan.exit=="H" {
            Text("청산 · 1차 목표 $"+number(t.target)+"에서 절반, 2차 목표 $"+number(x.plan.target2 ?? t.target)+"에서 절반 · 1차 체결 뒤 남은 절반의 손절은 매수가로")
                .font(.callout).fixedSize(horizontal:false,vertical:true)
        }
        positionSize(t)
        Text(t.held ? "보유 진입가 기준":"현재가 기준 · 계획 지정가 $"+number(x.plan.entry)+(x.plan.note.map{" ("+$0+")"} ?? "")).font(.callout)
        Label((t.rr ?? 0)>=1.5 ? "손익비 조건 충족":"손익비 기준(1.5) 미달",systemImage:(t.rr ?? 0)>=1.5 ? "checkmark.circle.fill":"exclamationmark.triangle.fill")
            .font(.headline)
            .foregroundStyle((t.rr ?? 0)>=1.5 ? Desk.green:Desk.yellow)
    }
    /// Suggested shares so that a stop-out costs 1% of the account: account × 1% ÷ (entry − stop).
    @ViewBuilder private func positionSize(_ t:TradeBasis)->some View {
        HStack(spacing:10) {
            Text("계좌").font(.callout)
            TextField("달러",value:$riskAccount,format:.number).frame(width:110).textFieldStyle(.roundedBorder)
            if riskAccount>0,t.price>t.stop {
                let shares=Int((riskAccount*0.01/(t.price-t.stop)).rounded(.down))
                Text("권장 \(shares)주 · 손절 시 손실 약 $"+number(Double(shares)*(t.price-t.stop))+" (계좌의 1%)").font(.callout.bold())
            } else {
                Text("계좌 금액을 넣으면 손절 시 1%만 잃는 주식 수를 계산합니다").font(.callout)
            }
        }
    }
    /// Price the virtual trade is measured from: the real entry for a held position, otherwise the latest close.
    private func basis(_ x:DecisionItem)->TradeBasis? {
        guard let st=x.plan.stop,let t=x.plan.target else {return nil}
        let held=x.plan.note=="보유 중 진입가"
        guard let p=held ? x.plan.entry:(x.chart.last?.close ?? x.plan.entry) else {return nil}
        return TradeBasis(price:p,held:held,stop:st,target:t)
    }
    private func stale(_ x:DecisionItem)->Bool {x.freshness_note?.contains("갱신 필요") ?? true}
    private func latestLow(_ x:DecisionItem)->DecisionSwing? {x.general_swings.last{$0.kind=="low" && !$0.intrabar_order_unknown}}
    private func latestHigh(_ x:DecisionItem)->DecisionSwing? {x.general_swings.last{$0.kind=="high" && !$0.intrabar_order_unknown && $0.pivot_session < (latestLow(x)?.pivot_session ?? "")}}
    private func active(_ x:DecisionItem)->Bool {x.stage.lifecycle=="Active" || x.stage.lifecycle=="Touched"}
    private func focus(_ x:DecisionItem)->String {
        if stale(x) {return "먼저 최신 거래일 자료를 확인하세요"}
        if let v2=x.stage.focus {return v2}
        if !active(x) {return "기존 전략의 새 감지 이벤트를 기다립니다"}
        if x.stage.stage==3 {return "이전 저점보다 높은 저점(HL)과 직전 고점 돌파를 확인"}
        if x.stage.stage>=4 {return "확인된 가격 구조와 진입 손익비를 확인"}
        if x.source_strategy.strategy_id.hasPrefix("discount") {return "감지 당시 Discount 가격대에서 가격 반응을 확인"}
        if x.source_strategy.strategy_id=="swing" {return "기존 Dynamic AVWAP과 종가의 회복 관계를 확인"}
        return "기존 전략의 감지 조건과 후속 가격 반응을 확인"
    }
    private func stageSummary(_ x:DecisionItem)->String {
        if let v2=x.stage.summary {return v2}
        if x.stage.history_status=="latest_snapshot_only" {return "현재 거래일 결과만 연결됨 · 과거 관찰 이력 미연결"}
        if x.stage.lifecycle=="Expired" {return "보조 분석의 관찰 기간 만료 · 기존 전략 신호는 별도 보존"}
        return "현재 \(x.stage.stage)단계 · 최고 \(x.stage.peak_stage)단계 · 미검증·연구용 분석 규칙"
    }
    private func signalLabel(_ s:String)->String {
        ["BUY_CANDIDATE":"매수 후보","SUSPICION_STARTED":"의심 신호","SUSPICION_CONTINUES":"관찰 지속","INACTIVE":"감지 조건 미충족","NOT_READY":"회복 조건 미충족","ARMED":"접촉 대기","NONE":"새 신호 없음"][s] ?? s
    }
    private func sourceReason(_ s:DecisionStrategy)->String {
        ["SUSPICION_STARTED":"기존 전략의 관찰 조건 충족","MACD_CROSS_UP":"MACD가 신호선 위로 교차","RSI_RECOVER30":"RSI가 30 위로 회복",
            "STOCH_RECOVER20":"Stochastic 과매도 구간 회복","TOP_TOUCH":"Discount 경계에 장중 접촉","GAP_BELOW_TOP":"Discount 경계 아래 가격 형성",
            "GAP_BELOW_BOX":"Discount 영역 아래 가격 형성","NEAR_ABOVE":"Discount 근접 조건 충족","FAR":"Discount 근접 범위 밖","NEAR":"Discount 근접 관찰 지속","BELOW_OR_TOUCH":"Discount 접촉 또는 하회"][s.reason] ?? s.reason
    }

    /// MACD vs signal today, naming a cross that happened today.
    private func macdCross(_ x:DecisionItem)->GaugeVote? {
        guard let r=x.recent,r.MACD.count>=2,let m=r.MACD[r.MACD.count-1],let s=r.MACD_signal[r.MACD.count-1],
              let pm=r.MACD[r.MACD.count-2],let ps=r.MACD_signal[r.MACD.count-2] else {return nil}
        let gap=m-s,prev=pm-ps
        let detail:String
        if prev<=0 && gap>0 {detail="오늘 골든크로스"}
        else if prev>=0 && gap<0 {detail="오늘 데드크로스"}
        else {detail=(gap>=0 ? "신호선 위":"신호선 아래")+(abs(gap)<abs(prev) ? " · 간격 좁아짐":" · 간격 넓어짐")}
        return GaugeVote(name:"MACD 교차",detail:detail,side:gap>0 ? 1:gap<0 ? -1:0)
    }
    /// MACD direction from today's one-day change, noting a turn against the prior three days.
    private func macdTurn(_ x:DecisionItem)->GaugeVote? {
        guard let r=x.recent,r.MACD.count>=5,let m=r.MACD[r.MACD.count-1],let p=r.MACD[r.MACD.count-2],let old=r.MACD[r.MACD.count-5] else {return nil}
        let today=m-p,before=p-old
        let detail:String
        if today<0 && before>0 {detail="오늘 하락 전환"}
        else if today>0 && before<0 {detail="오늘 상승 전환"}
        else {detail=today>0 ? "오늘 상승":today<0 ? "오늘 하락":"오늘 보합"}
        return GaugeVote(name:"MACD 방향",detail:detail,side:today>0 ? 1:today<0 ? -1:0)
    }
    /// Short-term divergence over the last 5 sessions: price moved ≥1% one way while RSI (≥3 points)
    /// or Stochastic (≥5 points) moved the other way. MACD lags too much for a 5-day read.
    private func shortDivergence(_ x:DecisionItem)->GaugeVote? {
        guard let r=x.recent,r.close.count>=6,let first=r.close.first,let last=r.close.last,first>0 else {return nil}
        let move=last/first-1
        var buy:[String]=[],sell:[String]=[]
        let checks:[(String,[Double?],Double)]=[("RSI",r.RSI,3.0),("Stochastic",r.Stochastic,5.0)]
        for (name,values,need) in checks {
            guard let a=values.first.flatMap({$0}),let b=values.last.flatMap({$0}) else {continue}
            let d=b-a
            if move <= -0.01 && d>=need {buy.append(name)}
            if move >= 0.01 && d <= -need {sell.append(name)}
        }
        let price=String(format:"5일 가격 %+.1f%%",move*100)
        if !buy.isEmpty {return GaugeVote(name:"다이버전스",detail:"강세 · "+buy.joined(separator:", ")+" 상승 · "+price,side:1)}
        if !sell.isEmpty {return GaugeVote(name:"다이버전스",detail:"약세 · "+sell.joined(separator:", ")+" 하락 · "+price,side:-1)}
        return GaugeVote(name:"다이버전스",detail:"최근 5일 없음",side:0)
    }
    private func gaugeVotes(_ x:DecisionItem)->[GaugeVote] {
        var v:[GaugeVote]=[]
        func f(_ d:Double?)->String {d.map{String(format:"%.1f",$0)} ?? "—"}
        func now(_ n:String)->Double? {x.indicators[n]?.current}
        func change(_ n:String)->Double? {x.indicators[n]?.windows["3"]?.delta}
        func trend(_ d:Double)->String {d>0 ? "3일 상승":d<0 ? "3일 하락":"3일 보합"}
        if let c=now("RSI"),let d=change("RSI") {
            let rising:Bool=(c<30 && d>0) || (c>=50 && c<70 && d>0)
            let falling:Bool=(c>70 && d<0) || (c>30 && c<50 && d<0)
            let side:Int=rising ? 1:falling ? -1:0
            v.append(GaugeVote(name:"RSI",detail:"\(f(c)) · \(trend(d))",side:side))
        }
        if let k=now("Stochastic"),let d=now("D") {
            v.append(GaugeVote(name:"Stochastic",detail:"%K \(f(k)) / %D \(f(d))",side:k>d && k<80 ? 1:k<d && k>20 ? -1:0))
        }
        if let vote=macdCross(x) {v.append(vote)}
        if let vote=macdTurn(x) {v.append(vote)}
        // Money flow: CMF when valid; when the gap policy holds CMF, use OBV instead (OBV is not distorted by gaps).
        if let c=now("CMF"),let d=change("CMF") {
            v.append(GaugeVote(name:"자금 흐름 CMF",detail:String(format:"%+.2f · ",c)+trend(d),side:c>0 && d>=0 ? 1:c<0 && d<=0 ? -1:0))
        } else if let o=now("OBV"),let e=now("OBV_ema"),let slope=change("OBV_ema") {
            let side=o>e && slope>0 ? 1:o<e && slope<0 ? -1:0
            v.append(GaugeVote(name:"자금 흐름 OBV",detail:(o>=e ? "20일 평균 위":"20일 평균 아래")+" · 평균 "+(slope>0 ? "상승":slope<0 ? "하락":"보합"),side:side))
        }
        if let vote=shortDivergence(x) {v.append(vote)}
        if let l=latestLow(x),let label=l.label {
            v.append(GaugeVote(name:"가격 구조",detail:label=="HL" ? "저점 높아짐":label=="LL" ? "저점 낮아짐":"저점 확인 중",side:label=="HL" ? 1:label=="LL" ? -1:0))
        }
        let closes=x.chart.map{$0.close}
        if let last=closes.last {
            for n in [20,50] where closes.count>=n {
                let avg=closes.suffix(n).reduce(0,+)/Double(n)
                v.append(GaugeVote(name:"\(n)일 평균",detail:last>=avg ? "가격이 평균 위":"가격이 평균 아래",side:last>avg ? 1:last<avg ? -1:0))
            }
        }
        if x.plan.status=="valid",let rr=basis(x)?.rr {
            v.append(GaugeVote(name:"손익비",detail:"1 : "+String(format:"%.2f",rr),side:rr>=2 ? 1:rr<1 ? -1:0))
        }
        return v
    }
    private func scenarioExplanation(_ x:DecisionItem)->some View {
        VStack(alignment:.leading,spacing:10) {
            if stale(x) || !active(x) || latestLow(x)==nil || latestHigh(x)==nil {
                Text("시나리오 보류 · "+(stale(x) ? "최신 자료가 필요합니다.":!active(x) ? "활성 관찰 회차가 없습니다.":"확정 고점·저점 근거가 부족합니다.")).foregroundStyle(Desk.yellow)
            } else {
                Text("↗ 긍정 조건 · "+(latestLow(x)?.label=="HL" ? "높아진 저점을 유지하고 직전 고점 위에서 마감":"이전 저점 위에서 새 저점 형성 → 후속 봉으로 HL 확정 → 직전 고점 돌파")).foregroundStyle(Desk.green)
                if let stop=x.stage.invalidation_price {Text("↘ 부정 조건 · $"+number(stop)+" 아래 종가 마감 시 현재 관찰 회차 무효").foregroundStyle(Desk.red)}

            }
        }.fixedSize(horizontal:false,vertical:true)
    }
    private func priceChart(_ x:DecisionItem)->some View {
        Canvas(rendersAsynchronously:true) {ctx,size in
            guard let current=x.chart.last?.close,x.chart.count>1 else{return}
            let low=latestLow(x),high=latestHigh(x)
            let show = !stale(x) && active(x) && low != nil && high != nil && x.stage.invalidation_price != nil
            let stop=x.stage.invalidation_price ?? current
            let target=max(high?.price ?? current,current)
            let candidate=max(low?.price ?? current,stop)+(max(current-(low?.price ?? current),0))*0.4
            let canDraw=show && stop<current && (low?.price ?? current)<current && candidate<max(current,target)
            let nearby=x.clusters.items.sorted{abs(($0.low+$0.high)/2-current)<abs(($1.low+$1.high)/2-current)}.prefix(2)
            let all=x.chart.map{$0.close}+nearby.flatMap{[$0.low,$0.high]}+(canDraw ? [stop,target,candidate,low!.price,high!.price]:[])
            guard let lo=all.min(),let hi=all.max(),hi>lo else{return}
            let left:CGFloat=12,right=size.width-12,split=size.width*(canDraw ? 0.60:0.95)
            func y(_ p:Double)->CGFloat {45+(hi-p)/(hi-lo)*(size.height-90)}
            for g in nearby {
                ctx.fill(Path(CGRect(x:left,y:y(g.high),width:right-left,height:max(3,y(g.low)-y(g.high)))),with:.color(Desk.green.opacity(0.12)))
                var reference=Path();reference.move(to:CGPoint(x:left,y:y(g.primary_price)));reference.addLine(to:CGPoint(x:right,y:y(g.primary_price)))
                ctx.stroke(reference,with:.color(Desk.green),lineWidth:1)
                ctx.draw(Text(g.primary.source+" $"+number(g.primary_price)).font(.caption).foregroundColor(Desk.green),at:CGPoint(x:left,y:y(g.primary_price)-8),anchor:.bottomLeading)
            }
            var path=Path()
            for (i,b) in x.chart.enumerated() {let p=CGPoint(x:left+CGFloat(i)/CGFloat(x.chart.count-1)*(split-left),y:y(b.close));if i==0 {path.move(to:p)} else {path.addLine(to:p)}}
            ctx.stroke(path,with:.color(Desk.ink),lineWidth:3)
            ctx.fill(Path(ellipseIn:CGRect(x:split-6,y:y(current)-6,width:12,height:12)),with:.color(Desk.yellow))
            ctx.draw(Text("$"+number(current)).font(.headline).foregroundColor(Desk.ink),at:CGPoint(x:split-8,y:y(current)-18),anchor:.trailing)
            if canDraw {
                func dotted(_ points:[CGPoint],_ color:Color) {var p=Path();p.addLines(points);ctx.stroke(p,with:.color(color),style:StrokeStyle(lineWidth:3,dash:[8,7]))}
                let w=right-split
                dotted([CGPoint(x:split,y:y(current)),CGPoint(x:split+w*0.25,y:y(max(current,candidate))),CGPoint(x:split+w*0.55,y:y(candidate)),CGPoint(x:right,y:y(target))],Desk.green)
                dotted([CGPoint(x:split,y:y(current)),CGPoint(x:split+w*0.4,y:y((current+stop)/2)),CGPoint(x:right,y:y(stop))],Desk.red)
                ctx.draw(Text(low?.label=="HL" ? "HL 유지?":"HL 형성?").font(.headline).foregroundColor(Desk.green),at:CGPoint(x:split+w*0.55,y:y(candidate)-20),anchor:.bottom)
                if let h=high {
                    var line=Path();line.move(to:CGPoint(x:split,y:y(h.price)));line.addLine(to:CGPoint(x:right,y:y(h.price)))
                    ctx.stroke(line,with:.color(Desk.green.opacity(0.35)),lineWidth:1)
                    ctx.draw(Text("직전 고점 $"+number(h.price)).font(.callout).foregroundColor(Desk.green),at:CGPoint(x:right,y:y(h.price)-10),anchor:.bottomTrailing)
                }
                if let l=low {
                    var line=Path();line.move(to:CGPoint(x:left,y:y(l.price)));line.addLine(to:CGPoint(x:split,y:y(l.price)))
                    ctx.stroke(line,with:.color(Desk.muted.opacity(0.4)),lineWidth:1)
                    ctx.draw(Text("이전 저점 $"+number(l.price)).font(.callout).foregroundColor(Desk.muted),at:CGPoint(x:left,y:y(l.price)+10),anchor:.topLeading)
                }
                ctx.draw(Text("무효 기준 $"+number(stop)).font(.callout).foregroundColor(Desk.red),at:CGPoint(x:right,y:y(stop)+15),anchor:.topTrailing)
            }
            ctx.draw(Text(x.chart.first?.date ?? "").font(.caption).foregroundColor(Desk.muted),at:CGPoint(x:left,y:size.height-3),anchor:.bottomLeading)
            ctx.draw(Text(x.session+" 관측 종료").font(.caption).foregroundColor(Desk.muted),at:CGPoint(x:split,y:size.height-3),anchor:.bottomTrailing)
            if canDraw {ctx.draw(Text("조건부 시나리오").font(.caption).foregroundColor(Desk.muted),at:CGPoint(x:right,y:5),anchor:.topTrailing)}
        }.accessibilityLabel("실선은 실제 종가, 초록과 붉은 점선은 긍정·부정 조건의 예시. 예측이 아닙니다.")
    }
    private func load() async {
        guard let event=selectedEvent else{item=nil;error="";loading=false;return}
        if let cached=Self.cache[Self.key(event)] {item=cached;error="";loading=false;strategyIndex=bestStrategy(cached);return}
        loading=true;error="";item=nil;strategyIndex=0
        let result=await Self.fetch(event)
        guard !Task.isCancelled else{return}
        if let cached=Self.cache[Self.key(event)],result?.item==nil {item=cached;error="";loading=false;strategyIndex=bestStrategy(cached);return}
        item=result?.item;error=result?.error ?? (result?.ok==true ? "":"분석 자료를 읽지 못했습니다.");loading=false
        if let loaded=item {Self.cache[Self.key(event)]=loaded;strategyIndex=bestStrategy(loaded)}
    }
    /// Fills the memory cache for every entry, nearest to the open one first, three processes at a time.
    @MainActor private static func prefetch(_ list:[DeskEntry],from start:Int) async {
        let order=list.indices.sorted{abs($0-start)<abs($1-start)}.map{list[$0]}.filter{cache[key($0)]==nil}
        await withTaskGroup(of:(String,DecisionItem?).self) {group in
            var next=0
            func add() {
                guard next<order.count else {return}
                let e=order[next];next+=1
                let k=key(e);group.addTask {(k,await fetch(e)?.item)}
            }
            for _ in 0..<3 {add()}
            for await (k,item) in group {
                if let item,cache[k]==nil {cache[k]=item}
                if Task.isCancelled {group.cancelAll();return}
                add()
            }
        }
    }
    /// Runs decision_data.py for one entry (a few seconds: full replay plus Stage v2), or reads the
    /// saved reply from disk. The disk key includes the ticker's and SPY's saved bars and this app
    /// build, so new data or a new app version recomputes.
    private static func fetch(_ event:DeskEntry) async->DecisionReply? {
        let selected=event.ticker
        let eventID=event.eventID ?? ""  // tracked episodes: analysis at the latest session, no event link
        let session=event.session
        return await Task.detached(priority:.utility) {
            let fm=FileManager.default
            let runtime=fm.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/PulseDesk/engine")
            guard let script=Bundle.main.url(forResource:"decision_data",withExtension:"py") else{return nil}
            func stamp(_ url:URL)->String {
                let a=try? fm.attributesOfItem(atPath:url.path)
                return String(Int(((a?[.modificationDate] as? Date)?.timeIntervalSince1970 ?? 0)*1000))+"-"+String((a?[.size] as? Int) ?? 0)
            }
            let history=runtime.appendingPathComponent("data/watchlist/history")
            let id=[selected,eventID,session,stamp(history.appendingPathComponent(selected+".json")),
                    stamp(history.appendingPathComponent("SPY.json")),stamp(script),stamp(Bundle.main.executableURL ?? script)].joined(separator:"|")
            let name=SHA256.hash(data:Data(id.utf8)).map{String(format:"%02x",$0)}.joined()
            let folder=fm.urls(for:.cachesDirectory,in:.userDomainMask)[0].appendingPathComponent("PulseDesk/decision")
            let file=folder.appendingPathComponent(name+".json")
            if let bytes=try? Data(contentsOf:file),let reply=try? JSONDecoder().decode(DecisionReply.self,from:bytes),reply.ok {return reply}
            let p=Process();p.executableURL=runtime.appendingPathComponent(".venv/bin/python");p.arguments=["-B",script.path,runtime.path,selected,eventID,session]
            let pipe=Pipe();p.standardOutput=pipe;p.standardError=FileHandle.nullDevice
            do {
                try p.run();let bytes=pipe.fileHandleForReading.readDataToEndOfFile();p.waitUntilExit()
                let reply=try JSONDecoder().decode(DecisionReply.self,from:bytes)
                if reply.ok && reply.item != nil {
                    try? fm.createDirectory(at:folder,withIntermediateDirectories:true)
                    try? bytes.write(to:file,options:.atomic)
                    pruneDiskCache(folder)
                }
                return reply
            } catch {return nil}
        }.value
    }
    /// Keeps the disk cache small: files older than 14 days are removed.
    nonisolated private static func pruneDiskCache(_ folder:URL) {
        let fm=FileManager.default,limit=Date().addingTimeInterval(-14*86400)
        for url in (try? fm.contentsOfDirectory(at:folder,includingPropertiesForKeys:[.contentModificationDateKey])) ?? [] {
            if let d=try? url.resourceValues(forKeys:[.contentModificationDateKey]).contentModificationDate,d<limit {try? fm.removeItem(at:url)}
        }
    }
    /// The most urgent strategy opens first: entry next (3·4) → watching (1·2) → holding (5) → ended.
    private func bestStrategy(_ x:DecisionItem)->Int {
        let docs=x.strategy_documents
        func key(_ s:DecisionStage)->(Int,Int,Int) {
            let g=s.lifecycle != "Active" ? 3:[3,4].contains(s.stage) ? 0:s.stage==5 ? 2:1
            return (g,-s.stage,-s.peak_stage)
        }
        return docs.indices.min(by:{key(docs[$0].stage)<key(docs[$1].stage)}) ?? 0
    }
}

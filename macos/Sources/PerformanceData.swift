import Foundation

struct PerformanceRecord:Codable,Equatable,Identifiable {
    let id:String;let ticker:String;let session:String;let strategy:String;let layer:String;let kind:String
    let cohort:String;let rule:String;let days:Int;let status:String;let features:[String:String]
    let returnValue:Double?;let maxGain:Double?;let maxLoss:Double?;let excess:Double?
    let provenance:String?
    let entryDate:String?;let entryPrice:Double?;let exitDate:String?;let entryMethod:String;let reason:String;let episodeEnd:String
}
struct PerformanceSummary:Codable,Equatable {
    let asof:String;let activated:String;let note:String;let records:[PerformanceRecord]
}
struct PerformanceQuery:Equatable {
    var strategy="Swing";var kind="매수";var days=10;var cohort="현재 전략의 성과";var rule=""
    var filters:[String:String]=[:];var layer="전체";var firstOnly=false
    func base(_ rows:[PerformanceRecord])->[PerformanceRecord] {
        rows.filter{$0.strategy==strategy && $0.kind==kind && $0.days==days && $0.cohort==cohort && $0.rule==rule && (layer=="전체" || $0.layer==layer)}
    }
    func filtered(_ rows:[PerformanceRecord])->[PerformanceRecord] {
        let sorted=base(rows).sorted{($0.session,$0.provenance == "실제 관측" ? 0:1,$0.id)<($1.session,$1.provenance == "실제 관측" ? 0:1,$1.id)}
        var seen=Set<String>();var lastEnd:[String:String]=[:];var result:[PerformanceRecord]=[]
        for r in sorted {
            guard filters.allSatisfy({r.features[$0.key] == $0.value}) else {continue}
            // One underlying trade per symbol/session/family/kind, even with 50+200 zones.
            let key=r.ticker+"|"+r.session
            if seen.contains(key) {continue};seen.insert(key)
            if firstOnly {
                if r.session <= (lastEnd[r.ticker] ?? "") {continue}
                // Pending executions have no endpoint: conservatively hold the episode open.
                lastEnd[r.ticker]=r.episodeEnd
            }
            result.append(r)
        }
        return result
    }
}
struct PerformanceStats {
    let rows:[PerformanceRecord]
    var done:[PerformanceRecord]{rows.filter{$0.status=="complete" && $0.returnValue != nil}}
    var values:[Double]{done.compactMap(\.returnValue)}
    var count:Int {values.count}
    // Shared by compact and detail cards; sample size never changes the calculation.
    var sampleNotice:String? {count == 0 ? "평가 완료 사례 없음" : (count < 30 ? "표본 적음 · 탐색용 (30건 미만)" : nil)}
    var mean:Double?{average(values)}
    var median:Double?{let a=values.sorted();guard !a.isEmpty else{return nil};return a.count%2==0 ? (a[a.count/2-1]+a[a.count/2])/2:a[a.count/2]}
    var win:Double?{count==0 ? nil:Double(values.filter{$0>0}.count)/Double(count)}
    var loss:Double?{count==0 ? nil:Double(values.filter{$0<0}.count)/Double(count)}
    var gain:Double?{average(done.compactMap(\.maxGain))}
    var draw:Double?{average(done.compactMap(\.maxLoss))}
    var worst:Double?{done.compactMap(\.maxLoss).min()}
    var excess:Double?{average(done.compactMap(\.excess))}
    var equalSymbol:Double?{average(Dictionary(grouping:done,by:{$0.ticker}).values.compactMap{average($0.compactMap(\.returnValue))})}
    var canceled:Int{rows.filter{$0.status=="unfilled"}.count}
    var late:Int{rows.filter{$0.status=="late"}.count}
    var pending:Int{rows.count-count-canceled-late}
    func average(_ a:[Double])->Double?{a.isEmpty ? nil:a.reduce(0,+)/Double(a.count)}
}

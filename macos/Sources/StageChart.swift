import SwiftUI

// Stage v2 chart: what we are watching now (focus zone, key lines, swing structure)
// and the dotted scenario that would move the setup to its next stage.
struct StageLevel:Decodable {let label:String;let price:Double;let kind:String}
struct StageZone:Decodable {let low:Double;let high:Double;let label:String}
struct StageScenario:Decodable {let kind:String;let success:String;let failure:String;let stop:Double;let target:Double;let pivot:Double}
struct StageChart:Decodable {let levels:[StageLevel];let zone:StageZone?;let scenario:StageScenario?}
struct StageChartPoint {let date:String;let close:Double}
struct StageChartSwing {let label:String;let price:Double;let date:String}

struct StageChartView:View {
    let points:[StageChartPoint];let swings:[StageChartSwing];let chart:StageChart?;let session:String
    @State private var showSupport=true
    @State private var showResistance=true
    @State private var showSwing=true
    @State private var showScenario=true
    static let swingColor=Color(hex:0x5B76B5)
    func money(_ x:Double)->String {String(format:"$%.2f",x)}
    func color(_ kind:String)->Color {
        switch kind {
        case "stop":return Desk.red
        case "target":return Desk.green
        case "trigger","trend":return Desk.yellow
        case "entry":return Desk.ink
        default:return Desk.green.opacity(0.8)
        }
    }
    var current:Double {points.last?.close ?? 0}
    var scenario:StageScenario? {showScenario ? chart?.scenario:nil}
    func visible(_ l:StageLevel)->Bool {l.price<current ? showSupport:showResistance}
    var range:(Double,Double)? {
        var values=points.map(\.close)
        if let s=chart?.scenario {values+=[s.stop,s.target,s.pivot]}
        if let z=chart?.zone {values+=[z.low,z.high]}
        guard var lo=values.min(),var hi=values.max(),hi>lo else {return nil}
        let pad=(hi-lo)*0.06;lo-=pad;hi+=pad
        return (lo,hi)
    }
    var outside:[StageLevel] {
        guard let (lo,hi)=range else {return []}
        return (chart?.levels ?? []).filter{$0.price<lo || $0.price>hi}
    }
    var body:some View {
        VStack(alignment:.leading,spacing:10) {
            canvas.frame(height:360)
            if !outside.isEmpty {
                Text("화면 밖 · "+outside.map{"\($0.label) \(money($0.price)) \($0.price>current ? "↑":"↓")"}.joined(separator:" · ")).font(.caption)
            }
            HStack(spacing:18) {
                toggle("지지선",$showSupport);toggle("저항선",$showResistance)
                toggle("스윙 구조",$showSwing);toggle("가상 시나리오",$showScenario)
            }
        }
    }
    func toggle(_ title:String,_ value:Binding<Bool>)->some View {
        Button {value.wrappedValue.toggle()} label:{
            Label(title,systemImage:value.wrappedValue ? "checkmark.circle.fill":"circle").font(.callout)
        }.buttonStyle(.plain).foregroundStyle(value.wrappedValue ? Desk.ink:Desk.muted)
    }
    var canvas:some View {
        Canvas(rendersAsynchronously:true) {ctx,size in
            guard points.count>1,let (lo,hi)=range else {return}
            let left:CGFloat=12,right=size.width-12,split=size.width*(scenario==nil ? 0.86:0.64)
            func y(_ p:Double)->CGFloat {30+(hi-p)/(hi-lo)*(size.height-60)}
            func x(_ i:Int)->CGFloat {left+CGFloat(i)/CGFloat(points.count-1)*(split-left)}
            // Focus zone.
            if showSupport,let z=chart?.zone {
                ctx.fill(Path(CGRect(x:left,y:y(z.high),width:right-left,height:max(4,y(z.low)-y(z.high)))),with:.color(Desk.green.opacity(0.13)))
                ctx.draw(Text(z.label).font(.caption).foregroundColor(Desk.green),at:CGPoint(x:left+4,y:y(z.low)+3),anchor:.topLeading)
            }
            // Key lines, labels nudged apart.
            var used:[CGFloat]=[]
            for l in (chart?.levels ?? []).filter({visible($0) && $0.price>=lo && $0.price<=hi}).sorted(by:{$0.price>$1.price}) {
                var line=Path();line.move(to:CGPoint(x:left,y:y(l.price)));line.addLine(to:CGPoint(x:right,y:y(l.price)))
                ctx.stroke(line,with:.color(color(l.kind).opacity(0.85)),style:StrokeStyle(lineWidth:1.6,dash:[7,5]))
                var ly=y(l.price)-3
                while used.contains(where:{abs($0-ly)<15}) {ly+=15}
                used.append(ly)
                ctx.draw(Text(l.label+" "+money(l.price)).font(.system(size:13,weight:.semibold)).foregroundColor(color(l.kind)),at:CGPoint(x:right,y:ly),anchor:.bottomTrailing)
            }
            // Price.
            var path=Path()
            for (i,p) in points.enumerated() {let pt=CGPoint(x:x(i),y:y(p.close));if i==0 {path.move(to:pt)} else {path.addLine(to:pt)}}
            ctx.stroke(path,with:.color(Desk.ink),lineWidth:2.6)
            // Swing structure.
            if showSwing {
                let index=Dictionary(points.enumerated().map{($1.date,$0)},uniquingKeysWith:{a,_ in a})
                for s in swings {
                    guard let i=index[s.date] else {continue}
                    let high=s.label.hasPrefix("H") && s.label != "HL" || s.label=="LH"
                    let pt=CGPoint(x:x(i),y:y(s.price))
                    ctx.fill(Path(ellipseIn:CGRect(x:pt.x-6,y:pt.y-6,width:12,height:12)),with:.color(Self.swingColor))
                    ctx.draw(Text(s.label).font(.system(size:15,weight:.bold)).foregroundColor(Desk.ink),at:CGPoint(x:pt.x,y:pt.y+(high ? -10:10)),anchor:high ? .bottom:.top)
                }
            }
            let now=CGPoint(x:split,y:y(current))
            ctx.fill(Path(ellipseIn:CGRect(x:now.x-7,y:now.y-7,width:14,height:14)),with:.color(Desk.yellow))
            // Scenario: success path toward the target, failure path through the stop.
            if let s=scenario {
                let w=right-split
                func p(_ f:CGFloat,_ price:Double)->CGPoint {CGPoint(x:split+w*f,y:y(price))}
                let up:[CGPoint]
                switch s.kind {
                case "reaction":
                    let dip=max(s.stop,min(current,(chart?.zone).map{($0.low+$0.high)/2} ?? current))
                    up=[now,p(0.15,dip),p(0.35,max(current,s.pivot)+(s.target-max(current,s.pivot))*0.25),p(0.5,max(current,s.pivot)),p(1,s.target)]
                case "breakout":
                    up=[now,p(0.25,s.pivot),p(0.4,s.pivot-(s.pivot-current)*0.4),p(0.55,s.pivot+(s.target-s.pivot)*0.2),p(1,s.target)]
                default:
                    up=[now,p(0.3,current+(s.target-current)*0.35),p(0.45,current+(s.target-current)*0.2),p(1,s.target)]
                }
                let down=[now,p(0.25,current-(current-s.stop)*0.6),p(0.4,current-(current-s.stop)*0.35),p(1,s.stop-(current-s.stop)*0.25)]
                func dotted(_ pts:[CGPoint],_ c:Color) {var path=Path();path.addLines(pts);ctx.stroke(path,with:.color(c),style:StrokeStyle(lineWidth:3,dash:[6,6]))}
                dotted(up,Desk.green);dotted(down,Desk.red)
                ctx.draw(Text(s.success).font(.system(size:15,weight:.bold)).foregroundColor(Desk.green),at:CGPoint(x:right,y:min(y(s.target),y(current))-22),anchor:.bottomTrailing)
                ctx.draw(Text(s.failure).font(.system(size:15,weight:.bold)).foregroundColor(Desk.red),at:CGPoint(x:right,y:min(size.height-4,down.last!.y+14)),anchor:.topTrailing)
            }
            ctx.draw(Text(points.first?.date ?? "").font(.caption).foregroundColor(Desk.muted),at:CGPoint(x:left,y:size.height-2),anchor:.bottomLeading)
            ctx.draw(Text(session).font(.caption).foregroundColor(Desk.muted),at:CGPoint(x:split,y:size.height-2),anchor:.bottomTrailing)
        }.accessibilityLabel("실선은 실제 종가, 점선은 다음 단계로 가는 경우와 실패하는 경우의 예시입니다. 예측이 아닙니다.")
    }
}

// 요약표: one row per detected signal, Stage v2 summary.
struct SignalSummaryRow:Decodable,Identifiable {
    let id:String;let ticker:String;let session:String
    let strategy:String?;let stage:Int?;let peak:Int?;let badge:String?;let active:Bool?
    let expected:Double?;let rr:Double?;let win:Double?;let mean:Double?;let n:Int?
    let score:Int?;let families:[String]?;let grade:String?;let error:String?
}
struct SignalSummaryReply:Decodable {let ok:Bool;let rows:[SignalSummaryRow];let error:String?}
/// One row of the analysis list: a detected signal, or a Stage v2 episode still tracked today.
struct DeskEntry:Identifiable,Equatable {
    let id:String;let ticker:String;let session:String;let eventID:String?;let tracked:Bool;let isNew:Bool
}
struct StageTrackerItem:Decodable {let ticker:String;let strategy:String;let signal_session:String;let stage:Int;let first_seen:String?}
struct StageTrackerState:Decodable {let session:String;let tracked:[String:StageTrackerItem]}
enum StageTrackerFile {
    static var url:URL {FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/PulseDesk/engine/data/stage_tracker.json")}
    static func load() async->StageTrackerState? {
        await Task.detached(priority:.utility) {
            guard let data=try? Data(contentsOf:url) else {return nil}
            return try? JSONDecoder().decode(StageTrackerState.self,from:data)
        }.value
    }
}
enum SignalSummaryJob {
    static func run(_ entries:[DeskEntry]) async->[String:SignalSummaryRow] {
        let input=entries.map{["id":$0.id,"ticker":$0.ticker,"session":$0.session]}
        return await Task.detached(priority:.utility) { ()->[String:SignalSummaryRow] in
            let runtime=FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/PulseDesk/engine")
            guard let script=Bundle.main.url(forResource:"signal_summary",withExtension:"py"),
                  let body=try? JSONSerialization.data(withJSONObject:input) else {return [:]}
            let p=Process();p.executableURL=runtime.appendingPathComponent(".venv/bin/python");p.arguments=["-B",script.path,runtime.path]
            let out=Pipe(),inp=Pipe();p.standardOutput=out;p.standardInput=inp;p.standardError=FileHandle.nullDevice
            do {
                try p.run();inp.fileHandleForWriting.write(body);try? inp.fileHandleForWriting.close()
                let bytes=out.fileHandleForReading.readDataToEndOfFile();p.waitUntilExit()
                let reply=try JSONDecoder().decode(SignalSummaryReply.self,from:bytes)
                return Dictionary(reply.rows.map{($0.id,$0)},uniquingKeysWith:{a,_ in a})
            } catch {return [:]}
        }.value
    }
}
struct SignalSummaryTable:View {
    let events:[DeskEntry];let summary:[String:SignalSummaryRow];let companies:[CompanyItem];let loading:Bool
    let open:(Int)->Void
    @Environment(\.dismiss) private var dismiss
    struct Line:Identifiable {let id:Int;let ticker:String;let isNew:Bool;let tracked:Bool;let sector:String;let strategy:String;let stage:String;let expected:String;let rr:String;let win:String;let mean:String;let support:String}
    func pct(_ x:Double?,signed:Bool=false)->String {x.map{String(format:signed ? "%+.1f%%":"%.0f%%",$0*100)} ?? "—"}
    var lines:[Line] {
        events.enumerated().map {i,e in
            let r=summary[e.id]
            let sector=companies.first{$0.ticker==e.ticker}?.profile.sector ?? "—"
            let stage=r?.stage.map{"\($0) · "+(r?.badge ?? "")} ?? (r?.error != nil ? "계산 실패":"—")
            let support=r.map{"\($0.score ?? 0)/5"+(($0.families ?? []).isEmpty ? "":" · "+($0.families ?? []).joined(separator:", "))} ?? "—"
            return Line(id:i,ticker:e.ticker,isNew:e.isNew,tracked:e.tracked,sector:sector,strategy:(r?.stage ?? 0)>0 ? (r?.strategy ?? "—"):"—",stage:stage,
                        expected:pct(r?.expected,signed:true),rr:r?.rr.map{String(format:"1 : %.1f",$0)} ?? "—",
                        win:pct(r?.win),mean:pct(r?.mean,signed:true),support:support)
        }
    }
    var body:some View {
        VStack(alignment:.leading,spacing:12) {
            HStack {
                Text("요약표 · \(events.map(\.session).max() ?? "")").font(.title3.bold())
                if loading {ProgressView().controlSize(.small)}
                Spacer()
                Button("닫기") {dismiss()}.keyboardShortcut(.cancelAction)
            }
            Table(lines) {
                TableColumn("종목") {l in
                    HStack(spacing:6) {
                        Button(l.ticker) {open(l.id);dismiss()}.buttonStyle(.borderless).font(.headline)
                        if l.isNew {NewSticker()}
                        else if l.tracked {Text("추적").font(.system(size:10,weight:.bold)).padding(.horizontal,5).padding(.vertical,2).background(Desk.green.opacity(0.15),in:Capsule()).foregroundStyle(Desk.green)}
                    }
                }.width(110)
                TableColumn("섹터",value:\.sector)
                TableColumn("전략",value:\.strategy).width(110)
                TableColumn("Stage",value:\.stage).width(110)
                TableColumn("목표까지",value:\.expected).width(70)
                TableColumn("손익비",value:\.rr).width(60)
                TableColumn("성공률",value:\.win).width(60)
                TableColumn("평균 수익률",value:\.mean).width(80)
                TableColumn("보조지표",value:\.support)
            }.frame(minHeight:300)
            Text("NEW = 이번 거래일에 새로 잡힌 신호 · 추적 = 예전 신호지만 아직 Stage가 진행 중. 목표까지 = 가상 계획의 진입가 → 1차 목표. 성공률·평균 수익률 = S&P 500 10년, 같은 전략·같은 Stage, 20거래일 보유(5단계는 관리 규칙 결과). 보조지표 = 모멘텀·자금 흐름·추세·패턴·다이버전스 중 충족 수. 연구용 기술 통계입니다.")
                .font(.caption).fixedSize(horizontal:false,vertical:true)
        }.padding(20).frame(minWidth:980,minHeight:440).background(Desk.sheet).foregroundStyle(Desk.ink)
    }
}

struct NewSticker:View {
    var body:some View {
        Text("NEW").font(.system(size:10,weight:.heavy)).padding(.horizontal,6).padding(.vertical,2)
            .background(Color(hex:0xC0392B),in:Capsule()).foregroundStyle(.white).rotationEffect(.degrees(-6))
    }
}

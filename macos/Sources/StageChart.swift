import AppKit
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
    let expected:Double?;let risk:Double?;let rr:Double?;let win:Double?;let mean:Double?;let n:Int?
    let own_win:Double?;let own_mean:Double?;let own_n:Int?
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
    static let families=["모멘텀","자금 흐름","추세","패턴","다이버전스"]
    func pct(_ x:Double?,signed:Bool=false)->String {x.map{String(format:signed ? "%+.1f%%":"%.0f%%",$0*100)} ?? "—"}
    /// Short Korean sector name ("Consumer & Retail — 소비재·유통" → "소비재·유통"), cut at the first comma.
    func sector(_ ticker:String)->String {
        guard let raw=companies.first(where:{$0.ticker==ticker})?.profile.sector,!raw.isEmpty else {return "섹터 미정"}
        let short=["Electronics & Semiconductor Infrastructure":"반도체·전자","Financial Infrastructure & Services":"금융",
                   "Software & Digital Platforms":"소프트웨어","Energy & Utilities":"에너지","Consumer & Retail":"소비재",
                   "Industrial & Defense":"산업·방산","Transportation & Travel":"운송·여행","Materials & Commodity":"소재","Healthcare":"헬스케어"]
        let parts=raw.components(separatedBy:"—")
        if let known=short[parts[0].trimmingCharacters(in:.whitespaces)] {return known}
        var name=(parts.count>1 ? parts[1]:parts[0]).trimmingCharacters(in:.whitespaces)
        if let cut=name.firstIndex(where:{",(/".contains($0)}) {name=String(name[..<cut]).trimmingCharacters(in:.whitespaces)}
        return name.count>12 ? String(name.prefix(11))+"…":name
    }
    static let sectorPalette:[Color]=[Color(hex:0x365D44),Color(hex:0x805E1B),Color(hex:0x5B76B5),Color(hex:0x874C40),Color(hex:0x6B5B95),Color(hex:0x2F7A78),Color(hex:0x9A6B3F)]
    func sectorChip(_ ticker:String)->some View {
        let name=sector(ticker)
        let color=Self.sectorPalette[abs(name.unicodeScalars.reduce(0){$0&+Int($1.value)})%Self.sectorPalette.count]
        return Text(name).font(.system(size:12,weight:.semibold)).lineLimit(1).padding(.horizontal,8).padding(.vertical,3)
            .background(color.opacity(0.14),in:Capsule()).foregroundStyle(color)
            .help(companies.first(where:{$0.ticker==ticker})?.profile.sector ?? "")
    }
    func copy() {
        let head=["종목","구분","섹터","전략","Stage","상태","목표까지","손절까지","손익비","성공률 S&P500","평균 S&P500","성공률 종목","평균 종목","보조지표"]
        let rows=events.map {e->[String] in
            let r=summary[e.id]
            return [e.ticker,e.isNew ? "NEW":e.tracked ? "추적":"",sector(e.ticker),(r?.stage ?? 0)>0 ? (r?.strategy ?? ""):"",
                    "\(r?.stage ?? 0)",r?.badge ?? "",pct(r?.expected,signed:true),pct(r?.risk,signed:true),r?.rr.map{String(format:"1:%.1f",$0)} ?? "",
                    pct(r?.win),pct(r?.mean,signed:true),(r?.own_n ?? 0)>0 ? pct(r?.own_win):"",(r?.own_n ?? 0)>0 ? pct(r?.own_mean,signed:true):"",
                    "\(r?.score ?? 0)/5 "+(r?.families ?? []).joined(separator:",")]
        }
        let text=([head]+rows).map{$0.joined(separator:"\t")}.joined(separator:"\n")
        NSPasteboard.general.clearContents();NSPasteboard.general.setString(text,forType:.string)
    }
    func section(_ title:String,_ color:Color)->some View {
        Text(title).font(.system(size:14,weight:.bold)).foregroundStyle(color).padding(.horizontal,14).padding(.top,12).padding(.bottom,6)
            .frame(maxWidth:.infinity,alignment:.leading).background(Desk.paper.opacity(0.7))
    }
    func header(_ t:String,_ w:CGFloat)->some View {Text(t).font(.system(size:13,weight:.semibold)).frame(width:w,alignment:.leading)}
    func stagePips(_ stage:Int,_ active:Bool)->some View {
        HStack(spacing:3) {ForEach(0..<6,id:\.self) {i in
            Capsule().fill(i==stage ? (active ? Desk.yellow:Desk.muted):i<stage ? Desk.green:Desk.line).frame(width:20,height:9)
        }}
    }
    func rateBar(_ label:String,_ win:Double?,_ n:Int?)->some View {
        HStack(spacing:6) {
            Text(label).font(.system(size:12,weight:.semibold)).frame(width:38,alignment:.leading)
            ZStack(alignment:.leading) {
                Capsule().fill(Desk.line.opacity(0.6)).frame(width:80,height:9)
                Capsule().fill((win ?? 0)>=0.55 ? Desk.green:Desk.yellow).frame(width:80*CGFloat(win ?? 0),height:9)
            }
            Text((n ?? 0)>0 ? pct(win):"—").font(.system(size:14,weight:.bold)).frame(width:42,alignment:.trailing)
        }
    }
    func row(_ i:Int,_ e:DeskEntry)->some View {
        let r=summary[e.id],stage=r?.stage ?? 0
        return Button {open(i);dismiss()} label:{
            HStack(spacing:14) {
                VStack(alignment:.leading,spacing:3) {
                    HStack(spacing:6) {
                        Text(e.ticker).font(.system(size:19,weight:.bold))
                        if e.isNew {NewSticker()} else if e.tracked {Text("추적").font(.system(size:11,weight:.bold)).padding(.horizontal,6).padding(.vertical,2).background(Desk.green.opacity(0.16),in:Capsule()).foregroundStyle(Desk.green)}
                    }
                    sectorChip(e.ticker)
                }.frame(width:190,alignment:.leading)
                Text(stage>0 ? (r?.strategy ?? "—"):"—").font(.system(size:15,weight:.semibold)).lineLimit(1).frame(width:120,alignment:.leading)
                VStack(alignment:.leading,spacing:4) {
                    stagePips(stage,r?.active ?? false)
                    Text("\(stage)단계 · "+(r?.badge ?? (r?.error != nil ? "계산 실패":"계산 중"))).font(.system(size:14,weight:.semibold))
                        .foregroundStyle((r?.active ?? false) ? Desk.yellow:Desk.ink).lineLimit(1)
                }.frame(width:170,alignment:.leading)
                VStack(alignment:.leading,spacing:3) {
                    if r?.expected != nil {
                        HStack(spacing:8) {
                            Text("▲ "+pct(r?.expected,signed:true)).foregroundStyle(Desk.green)
                            Text("▼ "+pct(r?.risk,signed:true)).foregroundStyle(Desk.red)
                        }.font(.system(size:15,weight:.bold))
                        Text("손익비 "+(r?.rr.map{String(format:"1 : %.1f",$0)} ?? "—")).font(.system(size:13,weight:.semibold))
                    } else {Text("계획 없음").font(.system(size:14))}
                }.frame(width:150,alignment:.leading)
                VStack(alignment:.leading,spacing:4) {
                    rateBar("S&P",r?.win,r?.n)
                    rateBar("종목",r?.own_win,r?.own_n)
                }.frame(width:180,alignment:.leading)
                HStack(spacing:5) {
                    ForEach(Self.families,id:\.self) {f in
                        Circle().fill((r?.families ?? []).contains(f) ? Desk.green:Desk.line).frame(width:12,height:12).help(f)
                    }
                    Text("\(r?.score ?? 0)/5").font(.system(size:14,weight:.bold))
                }.frame(width:120,alignment:.leading)
            }.padding(.vertical,10).padding(.horizontal,14).frame(maxWidth:.infinity,alignment:.leading)
                .background(i%2==0 ? Desk.sheet:Desk.paper.opacity(0.45)).contentShape(Rectangle())
        }.buttonStyle(.plain)
    }
    var body:some View {
        VStack(alignment:.leading,spacing:12) {
            HStack {
                Text("요약표 · \(events.map(\.session).max() ?? "") · \(events.count)건").font(.title2.bold())
                if loading {ProgressView().controlSize(.small)}
                Spacer()
                Button {copy()} label:{Label("표 복사",systemImage:"doc.on.doc")}.help("엑셀에 붙여 넣을 수 있게 복사")
                Button("닫기") {dismiss()}.keyboardShortcut(.cancelAction)
            }
            HStack(spacing:14) {
                header("종목 · 섹터",190);header("전략",120);header("Stage",170);header("목표 ▲ · 손절 ▼",150)
                header("성공률 (20거래일)",180);header("보조지표",120)
            }.padding(.horizontal,14)
            ScrollView {
                LazyVStack(alignment:.leading,spacing:0) {
                    let all=Array(events.enumerated())
                    let live=all.filter{summary[$0.element.id]?.active==true}
                    let rest=all.filter{summary[$0.element.id]?.active != true}
                    if !live.isEmpty {section("Stage 진행 중 · \(live.count)",Desk.yellow);ForEach(live,id:\.element.id) {i,e in row(i,e)}}
                    if !rest.isEmpty {section("관찰 종료 · 대기 · \(rest.count)",Desk.ink);ForEach(rest,id:\.element.id) {i,e in row(i,e)}}
                }
            }.background(Desk.sheet).clipShape(RoundedRectangle(cornerRadius:10)).overlay(RoundedRectangle(cornerRadius:10).stroke(Desk.line))
            HStack(spacing:16) {
                Label("NEW 오늘 새로 잡힌 신호",systemImage:"sparkle")
                Label("추적 예전 신호, Stage 진행 중",systemImage:"arrow.triangle.2.circlepath")
                Label("보조지표 점: 모멘텀 · 자금 흐름 · 추세 · 패턴 · 다이버전스",systemImage:"circle.fill")
            }.font(.system(size:13,weight:.medium))
        }.padding(22).frame(minWidth:1060,minHeight:520).background(Desk.paper).foregroundStyle(Desk.ink)
    }
}

struct NewSticker:View {
    var body:some View {
        Text("NEW").font(.system(size:10,weight:.heavy)).padding(.horizontal,6).padding(.vertical,2)
            .background(Color(hex:0xC0392B),in:Capsule()).foregroundStyle(.white).rotationEffect(.degrees(-6))
    }
}

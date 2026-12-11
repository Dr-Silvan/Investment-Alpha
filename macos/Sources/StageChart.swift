import AppKit
import SwiftUI

// Stage v2 chart: what we are watching now (focus zone, key lines, swing structure)
// and the dotted scenario that would move the setup to its next stage.
struct StageLevel:Decodable {let label:String;let price:Double;let kind:String}
struct StageZone:Decodable {let low:Double;let high:Double;let label:String}
struct StageScenario:Decodable {let kind:String;let success:String;let failure:String;let stop:Double;let target:Double;let pivot:Double}
/// One piece of evidence inside a cluster: which family (VP, Fibonacci, EMA, swing, strategy line) and its price.
struct StageBandMember:Decodable {let family:String;let name:String;let price:Double?}
/// Support / target / resistance cluster: price levels from two or more families within 0.5 ATR of each other.
struct StageBand:Decodable {
    let low:Double;let high:Double;let kind:String;let families:[String];let members:[StageBandMember]
    var title:String {kind=="support" ? "지지 구간":kind=="target" ? "1차 목표 구간":"저항 구간"}
    var isPoint:Bool {high-low<1e-9}
}
struct StageChart:Decodable {let levels:[StageLevel];let zone:StageZone?;let bands:[StageBand]?;let scenario:StageScenario?;let entry_mark:StageEntryMark?;let avwap:[StageAVWAPLine]?;let discount:[StageDiscountPoint]?;let discount_period:Int?}
/// Discount 50/200 zone per session: discount [low, high] under the N-day low, premium above the N-day high.
struct StageDiscountPoint:Decodable {let date:String;let low:Double;let high:Double;let premium_low:Double;let premium_high:Double}
/// Swing · Dynamic AVWAP: one line made of regimes, each starting at its anchor pivot
/// (support = anchored at a swing low, red; resistance = at a swing high, green).
struct StageAVWAPPoint:Decodable {let date:String;let value:Double}
struct StageAVWAPLine:Decodable {let kind:String;let anchor:String;let price:Double;let label:String?;let points:[StageAVWAPPoint]}
/// Holding episodes: where the (virtual) buy happened; the chart marks it and tracks the price from there.
struct StageEntryMark:Decodable {let session:String;let price:Double}
struct StageChartPoint {let date:String;let close:Double}
struct StageChartSwing {let label:String;let price:Double;let date:String}

struct StageChartView:View {
    let points:[StageChartPoint];let swings:[StageChartSwing];let chart:StageChart?;let session:String
    @State private var showSupport=true
    @State private var showResistance=true
    @State private var showSwing=true
    @State private var showScenario=true
    /// 확대: fit the price axis to the last ~6 weeks and the zones (older extremes are clipped).
    @AppStorage("stageChartZoom") private var zoom=true
    static let recent=30
    static let swingColor=Color(hex:0x5B76B5)
    static func avwapColor(_ kind:String)->Color {kind=="support" ? Color(hex:0xC8463D):Color(hex:0x3E9B5A)}
    static let resistColor=Color(hex:0xB4553A)
    static func bandColor(_ kind:String)->Color {kind=="support" ? Desk.green:kind=="target" ? Color(hex:0x3F7FA6):resistColor}
    func money(_ x:Double)->String {String(format:"$%.2f",x)}
    func color(_ kind:String)->Color {
        switch kind {
        case "stop":return Desk.red
        case "target":return Desk.green
        case "trigger":return Desk.yellow
        default:return Desk.ink
        }
    }
    var current:Double {points.last?.close ?? 0}
    /// Discount zone points placed on their drawn dates.
    var discountPoints:[(Int,StageDiscountPoint)] {
        let index=Dictionary(points.enumerated().map{($1.date,$0)},uniquingKeysWith:{a,_ in a})
        return (chart?.discount ?? []).compactMap{d in index[d.date].map{($0,d)}}
    }
    /// AVWAP curves with each value placed on its drawn date (x index).
    var avwapLines:[(line:StageAVWAPLine,points:[(Int,StageAVWAPPoint)])] {
        let index=Dictionary(points.enumerated().map{($1.date,$0)},uniquingKeysWith:{a,_ in a})
        return (chart?.avwap ?? []).map{l in (l,l.points.compactMap{p in index[p.date].map{($0,p)}})}.filter{!$0.points.isEmpty}
    }
    var scenario:StageScenario? {showScenario ? chart?.scenario:nil}
    /// Clusters to draw; falls back to the Stage 2 zone for older documents.
    var bands:[StageBand] {
        if let b=chart?.bands,!b.isEmpty {return b}
        if let z=chart?.zone {return [StageBand(low:z.low,high:z.high,kind:"support",families:[],members:[])]}
        return []
    }
    func bandText(_ b:StageBand)->String {
        let range:String=b.isPoint ? money(b.low):money(b.low)+"–"+money(b.high)
        let count:String=b.families.isEmpty ? "":" · 근거 \(b.families.count)"
        return b.title+" "+range+count
    }
    func visible(_ b:StageBand)->Bool {b.kind=="support" ? showSupport:showResistance}
    var range:(Double,Double)? {
        let from=zoom ? max(0,points.count-Self.recent):0
        var values=points[from...].map(\.close)+avwapLines.flatMap{$0.points.filter{$0.0>=from}.map(\.1.value)}
        if let s=chart?.scenario {values+=[s.stop,s.target,s.pivot]}
        for b in bands where b.kind != "resistance" {values+=[b.low,b.high]}
        guard var lo=values.min(),var hi=values.max(),hi>lo else {return nil}
        // Include the second resistance only when it is close, so the price line keeps its room.
        for b in bands where b.kind=="resistance" && b.low<=hi+(hi-lo)*0.25 {hi=max(hi,b.high)}
        // Discount / premium zones join the range when they are reasonably near the price.
        let span=hi-lo
        for (i,d) in discountPoints where i>=from {
            if d.low>=lo-span*0.6 {lo=min(lo,d.low);hi=max(hi,d.high)}
            if d.premium_high<=hi+span*0.6 {hi=max(hi,d.premium_high)}
        }
        let pad=(hi-lo)*0.06;lo-=pad;hi+=pad
        return (lo,hi)
    }
    var outside:[String] {
        guard let (lo,hi)=range else {return []}
        let b=bands.filter{$0.high<lo || $0.low>hi}.map{"\($0.title) \(money($0.low))\($0.isPoint ? "":"–"+money($0.high)) \($0.low>current ? "↑":"↓")"}
        let l=(chart?.levels ?? []).filter{$0.price<lo || $0.price>hi}.map{"\($0.label) \(money($0.price)) \($0.price>current ? "↑":"↓")"}
        var d:[String]=[]
        if let z=discountPoints.last?.1 {
            let n=chart?.discount_period ?? 50
            if !(z.high>=lo && z.low<=hi) {d.append("디스카운트 \(n) \(money(z.low))–\(money(z.high)) \(z.low>current ? "↑":"↓")")}
            if !(z.premium_high>=lo && z.premium_low<=hi) {d.append("프리미엄 \(n) \(money(z.premium_low))–\(money(z.premium_high)) \(z.premium_low>current ? "↑":"↓")")}
        }
        return b+l+d
    }
    var body:some View {
        VStack(alignment:.leading,spacing:10) {
            canvas.frame(height:440)
            if !outside.isEmpty {Text("화면 밖 · "+outside.joined(separator:" · ")).font(.callout)}
            HStack(spacing:18) {
                toggle("지지 구간",$showSupport);toggle("목표·저항 구간",$showResistance)
                toggle("스윙 구조",$showSwing);toggle("가상 시나리오",$showScenario);toggle("확대",$zoom)
            }
        }
    }
    func toggle(_ title:String,_ value:Binding<Bool>)->some View {
        Button {value.wrappedValue.toggle()} label:{
            Label(title,systemImage:value.wrappedValue ? "checkmark.circle.fill":"circle").font(.callout)
        }.buttonStyle(.plain).foregroundStyle(value.wrappedValue ? Desk.ink:Desk.muted)
    }
    /// Spread label centres so no two are closer than `gap`, keeping them inside [top, bottom].
    static func spread(_ ys:[CGFloat],gap:CGFloat,top:CGFloat,bottom:CGFloat)->[CGFloat] {
        let order=ys.indices.sorted{ys[$0]<ys[$1]}
        var out=ys
        var last=top-gap
        for i in order {out[i]=max(ys[i],last+gap);last=out[i]}
        // Push back up if the stack ran past the bottom.
        var limit=bottom
        for i in order.reversed() {out[i]=min(out[i],limit);limit=out[i]-gap}
        return out
    }
    /// Grid step: 1, 2, 2.5 or 5 × 10^k, the first at or above `raw`.
    static func niceStep(_ raw:Double)->Double {
        guard raw>0,raw.isFinite else {return 1}
        let k=pow(10,floor(log10(raw)))
        for m in [1,2,2.5,5,10] where m*k>=raw {return m*k}
        return 10*k
    }
    static func axisMoney(_ v:Double,_ step:Double)->String {step<1 ? String(format:"$%.2f",v):step.truncatingRemainder(dividingBy:1)==0 ? String(format:"$%.0f",v):String(format:"$%.1f",v)}
    /// Text on a paper-coloured pill so it stays readable over lines and bands.
    static func tag(_ ctx:GraphicsContext,_ text:Text,_ at:CGPoint,_ anchor:UnitPoint,_ tint:Color) {
        let r=ctx.resolve(text),size=r.measure(in:CGSize(width:400,height:40))
        let w=size.width+12,h=size.height+6
        let origin=CGPoint(x:at.x-anchor.x*w,y:at.y-anchor.y*h)
        let box=CGRect(origin:origin,size:CGSize(width:w,height:h))
        ctx.fill(Path(roundedRect:box,cornerRadius:6),with:.color(Desk.sheet.opacity(0.94)))
        ctx.stroke(Path(roundedRect:box,cornerRadius:6),with:.color(tint.opacity(0.55)),lineWidth:1)
        ctx.draw(r,at:CGPoint(x:box.midX,y:box.midY),anchor:.center)
    }
    var canvas:some View {
        Canvas(rendersAsynchronously:true) {ctx,size in
            guard points.count>1,let (lo,hi)=range else {return}
            // Left gutter for the price axis; right side keeps room for the tags so they never cover the price.
            // Every label lives in the right-hand column; the price area stops before the widest one,
            // so no label box ever covers the chart.
            let shownBands=bands.filter{visible($0) && $0.high>=lo && $0.low<=hi}
            var labels:[String]=[]
            for b in shownBands {labels.append(bandText(b))}
            for l in chart?.levels ?? [] {labels.append(l.label+" "+money(l.price))}
            if let l=avwapLines.last?.points.last?.1 {labels.append("AVWAP "+money(l.value))}
            if let d=discountPoints.last?.1 {
                if d.high>=lo && d.low<=hi {labels.append("디스카운트 \(chart?.discount_period ?? 50) "+money(d.low)+"–"+money(d.high))}
                if d.premium_high>=lo && d.premium_low<=hi {labels.append("프리미엄 \(chart?.discount_period ?? 50) "+money(d.premium_low)+"–"+money(d.premium_high))}
            }
            if let s=scenario {labels.append("↗ "+s.success);labels.append("↘ "+s.failure)}
            var widest:CGFloat=0
            for t in labels {
                let r:GraphicsContext.ResolvedText=ctx.resolve(Text(t).font(.system(size:13,weight:.bold)))
                widest=max(widest,r.measure(in:CGSize(width:500,height:40)).width+12)
            }
            let left:CGFloat=54,right=size.width-12
            let share:CGFloat=scenario != nil ? 0.74:0.94
            let gutter:CGFloat=scenario != nil ? 60:16
            let split:CGFloat=min(size.width*share,right-widest-gutter)
            func y(_ p:Double)->CGFloat {30+(hi-p)/(hi-lo)*(size.height-60)}
            func x(_ i:Int)->CGFloat {left+CGFloat(i)/CGFloat(points.count-1)*(split-left)}
            // Everything priced on the axis is clipped to the plot, so zoomed-out history never spills over.
            var plot=ctx
            plot.clip(to:Path(CGRect(x:left,y:22,width:right-left,height:size.height-44)))
            // Grid: price steps of 1·2·2.5·5×10^k chosen for about five lines, months on the time axis.
            let step=Self.niceStep((hi-lo)/5)
            var g=(lo/step).rounded(.up)*step
            while g<=hi {
                var line=Path();line.move(to:CGPoint(x:left,y:y(g)));line.addLine(to:CGPoint(x:right,y:y(g)))
                ctx.stroke(line,with:.color(Desk.line.opacity(0.55)),lineWidth:0.8)
                ctx.draw(Text(Self.axisMoney(g,step)).font(.system(size:11,weight:.medium).monospacedDigit()).foregroundColor(Desk.ink.opacity(0.75)),
                         at:CGPoint(x:left-6,y:y(g)),anchor:.trailing)
                g+=step
            }
            for i in 1..<points.count where points[i].date.prefix(7) != points[i-1].date.prefix(7) {
                var line=Path();line.move(to:CGPoint(x:x(i),y:24));line.addLine(to:CGPoint(x:x(i),y:size.height-24))
                ctx.stroke(line,with:.color(Desk.line.opacity(0.55)),lineWidth:0.8)
                let m=Int(points[i].date.dropFirst(5).prefix(2)) ?? 0
                if x(i)>split-70 {continue}  // leave room for the last session's date
                ctx.draw(Text("\(m)월").font(.system(size:11,weight:.medium)).foregroundColor(Desk.ink.opacity(0.75)),at:CGPoint(x:x(i),y:size.height-4),anchor:.bottom)
            }
            // Discount / premium zones of the Discount rule, day by day (clipped to the plot).
            let dz=discountPoints
            if dz.count>1 {
                func area(_ lowOf:(StageDiscountPoint)->Double,_ highOf:(StageDiscountPoint)->Double,_ c:Color) {
                    var top:[CGPoint]=[],bottom:[CGPoint]=[]
                    // A zone wholly off the axis draws nothing (no edge line along the border).
                    guard dz.contains(where:{highOf($0.1)>=lo && lowOf($0.1)<=hi}) else {return}
                    for (i,d) in dz {
                        top.append(CGPoint(x:x(i),y:y(highOf(d))));bottom.append(CGPoint(x:x(i),y:y(lowOf(d))))
                    }
                    var shape=Path();shape.addLines(top+bottom.reversed());shape.closeSubpath()
                    plot.fill(shape,with:.color(c.opacity(0.07)))
                    var edge=Path();edge.addLines(top);plot.stroke(edge,with:.color(c.opacity(0.35)),lineWidth:1)
                }
                area({$0.low},{$0.high},Desk.green)
                area({$0.premium_low},{$0.premium_high},Self.resistColor)
            }
            // Clusters: one shaded band each, one label each (no per-level lines).
            // Bands cover the last ~6 weeks only, so the older price path stays clear.
            let shown=shownBands
            let bandLeft:CGFloat=x(max(0,points.count-30))
            for b in shown {
                let c=Self.bandColor(b.kind)
                let top=y(min(hi,b.high)),bottom=y(max(lo,b.low))
                let rect=CGRect(x:bandLeft,y:top-(b.isPoint ? 3:0),width:right-bandLeft,height:max(6,bottom-top))
                ctx.fill(Path(rect),with:.color(c.opacity(b.isPoint ? 0.30:0.15)))
                var edge=Path();edge.move(to:CGPoint(x:bandLeft,y:rect.minY));edge.addLine(to:CGPoint(x:right,y:rect.minY))
                edge.move(to:CGPoint(x:bandLeft,y:rect.maxY));edge.addLine(to:CGPoint(x:right,y:rect.maxY))
                ctx.stroke(edge,with:.color(c.opacity(0.45)),lineWidth:1)
            }
            // Price.
            var path=Path()
            for (i,p) in points.enumerated() {let pt=CGPoint(x:x(i),y:y(p.close));if i==0 {path.move(to:pt)} else {path.addLine(to:pt)}}
            plot.stroke(path,with:.color(Desk.ink),lineWidth:2.6)
            // Dynamic AVWAP (Swing strategy): each regime from its anchor pivot; the current
            // anchor's price is carried right as a thin dashed level.
            for (k,(l,pts)) in avwapLines.enumerated() {
                let c=Self.avwapColor(l.kind)
                if k==avwapLines.count-1,let a=pts.first,l.price>=lo,l.price<=hi {
                    var level=Path();level.move(to:CGPoint(x:x(a.0),y:y(l.price)));level.addLine(to:CGPoint(x:split,y:y(l.price)))
                    plot.stroke(level,with:.color(Desk.ink.opacity(0.7)),style:StrokeStyle(lineWidth:1.2,dash:[6,5]))
                }
                var line=Path()
                for (n,(i,p)) in pts.enumerated() {
                    let pt=CGPoint(x:x(i),y:y(p.value))
                    if n==0 {line.move(to:pt)} else {line.addLine(to:pt)}
                }
                plot.stroke(line,with:.color(c),style:StrokeStyle(lineWidth:3,lineCap:.round,lineJoin:.round))
            }
            // Holding: highlight the path since the buy and mark the buy itself.
            let entryIndex=chart?.entry_mark.flatMap{m in points.firstIndex{$0.date==m.session}}
            if let e=entryIndex,let m=chart?.entry_mark {
                var track=Path();track.move(to:CGPoint(x:x(e),y:y(m.price)))
                for i in e+1..<max(e+1,points.count) {track.addLine(to:CGPoint(x:x(i),y:y(points[i].close)))}
                let up=current>=m.price
                plot.stroke(track,with:.color(up ? Desk.green:Desk.red),lineWidth:4.5)
            }
            // Swing structure.
            if showSwing {
                let index=Dictionary(points.enumerated().map{($1.date,$0)},uniquingKeysWith:{a,_ in a})
                for s in swings {
                    guard let i=index[s.date],points[i].close>=lo,points[i].close<=hi else {continue}
                    let high=s.label.hasPrefix("H") && s.label != "HL" || s.label=="LH"
                    // On the drawn close line, so the mark sits on the price it labels.
                    let pt=CGPoint(x:x(i),y:y(points[i].close))
                    ctx.fill(Path(ellipseIn:CGRect(x:pt.x-5,y:pt.y-5,width:10,height:10)),with:.color(Self.swingColor))
                    let above=high ? pt.y-28>10:pt.y+28>size.height-26
                    ctx.draw(Text(s.label).font(.system(size:13,weight:.bold)).foregroundColor(Self.swingColor),
                             at:CGPoint(x:min(max(pt.x,14),split-14),y:pt.y+(above ? -8:8)),anchor:above ? .bottom:.top)
                }
            }
            let now=CGPoint(x:split,y:y(current))
            // Right-hand tags: key prices and scenario outcomes, laid out together so they never overlap.
            var tags:[(Text,CGFloat,Color)]=[]
            if let d=discountPoints.last?.1 {
                let n=chart?.discount_period ?? 50
                let inside=d.high>=lo && d.low<=hi,pInside=d.premium_high>=lo && d.premium_low<=hi
                // Off-range zones are listed under the chart ("화면 밖"), not tagged here.
                if inside {tags.append((Text("디스카운트 \(n) "+money(d.low)+"–"+money(d.high)).font(.system(size:12,weight:.semibold)).foregroundColor(Desk.green),
                                        y((max(d.low,lo)+min(d.high,hi))/2),Desk.green))}
                if pInside {tags.append((Text("프리미엄 \(n) "+money(d.premium_low)+"–"+money(d.premium_high)).font(.system(size:12,weight:.semibold)).foregroundColor(Self.resistColor),
                                         y((max(d.premium_low,lo)+min(d.premium_high,hi))/2),Self.resistColor))}
            }
            if let (l,pts)=avwapLines.last,let last=pts.last?.1,last.value>=lo,last.value<=hi {
                let c=Self.avwapColor(l.kind)
                tags.append((Text("AVWAP "+money(last.value)).font(.system(size:12,weight:.bold)).foregroundColor(c),y(last.value),c))
            }
            for l in (chart?.levels ?? []).filter({$0.price>=lo && $0.price<=hi}) {
                // The entry level starts at the buy itself, so the dot sits on its own line.
                let from=l.kind=="entry" ? entryIndex.map{x($0)} ?? split:split
                var line=Path();line.move(to:CGPoint(x:from,y:y(l.price)));line.addLine(to:CGPoint(x:right,y:y(l.price)))
                ctx.stroke(line,with:.color(color(l.kind).opacity(0.7)),style:StrokeStyle(lineWidth:1.2,dash:[4,4]))
                tags.append((Text(l.label+" "+money(l.price)).font(.system(size:12,weight:.semibold)).foregroundColor(color(l.kind)),y(l.price),color(l.kind)))
            }
            if let s=scenario {
                let w=right-split
                func p(_ f:CGFloat,_ price:Double)->CGPoint {CGPoint(x:split+w*f,y:y(price))}
                let up:[CGPoint]
                switch s.kind {
                case "reaction":
                    let support=bands.first{$0.kind=="support"}
                    let dip=max(s.stop,min(current,support.map{($0.low+$0.high)/2} ?? current))
                    up=[now,p(0.15,dip),p(0.35,max(current,s.pivot)+(s.target-max(current,s.pivot))*0.25),p(0.5,max(current,s.pivot)),p(0.85,s.target)]
                case "pullback":
                    // Stage 1 reference plan: a dip to the R:R 1.5 price, then the move toward T1.
                    let dip=min(current,s.pivot)
                    up=[now,p(0.2,dip),p(0.35,dip),p(0.55,dip+(s.target-dip)*0.45),p(0.85,s.target)]
                case "breakout":
                    up=[now,p(0.25,s.pivot),p(0.4,s.pivot-(s.pivot-current)*0.4),p(0.55,s.pivot+(s.target-s.pivot)*0.2),p(0.85,s.target)]
                default:
                    up=[now,p(0.3,current+(s.target-current)*0.35),p(0.45,current+(s.target-current)*0.2),p(0.85,s.target)]
                }
                let down=[now,p(0.25,current-(current-s.stop)*0.6),p(0.4,current-(current-s.stop)*0.35),p(0.85,s.stop-(current-s.stop)*0.25)]
                func dotted(_ pts:[CGPoint],_ c:Color) {var path=Path();path.addLines(pts);ctx.stroke(path,with:.color(c),style:StrokeStyle(lineWidth:3,dash:[6,6]))}
                dotted(up,Desk.green);dotted(down,Desk.red)
                tags.append((Text("↗ "+s.success).font(.system(size:13,weight:.bold)).foregroundColor(Desk.green),up.last!.y,Desk.green))
                tags.append((Text("↘ "+s.failure).font(.system(size:13,weight:.bold)).foregroundColor(Desk.red),min(size.height-30,down.last!.y),Desk.red))
            }
            if let e=entryIndex,let m=chart?.entry_mark {
                let pt=CGPoint(x:x(e),y:y(m.price))
                ctx.fill(Path(ellipseIn:CGRect(x:pt.x-7,y:pt.y-7,width:14,height:14)),with:.color(Desk.yellow))
                Self.tag(ctx,Text("매수 "+money(m.price)).font(.system(size:12,weight:.bold)).foregroundColor(Desk.yellow),
                         CGPoint(x:pt.x,y:pt.y+14),UnitPoint(x:0.5,y:0),Desk.yellow)
            } else {
                ctx.fill(Path(ellipseIn:CGRect(x:now.x-7,y:now.y-7,width:14,height:14)),with:.color(Desk.yellow))
            }
            // Band labels join the right-hand column at their band's middle.
            for b in shown {
                let c=Self.bandColor(b.kind)
                tags.append((Text(bandText(b)).font(.system(size:12,weight:.semibold)).foregroundColor(c),y((min(hi,b.high)+max(lo,b.low))/2),c))
            }
            for (t,ty) in zip(tags,Self.spread(tags.map{$0.1},gap:24,top:16,bottom:size.height-30)) {
                Self.tag(ctx,t.0,CGPoint(x:right,y:ty),UnitPoint(x:1,y:0.5),t.2)
            }
            let md=session.dropFirst(5).split(separator:"-").compactMap{Int($0)}
            ctx.draw(Text(md.count==2 ? "\(md[0])/\(md[1])":session).font(.system(size:11,weight:.semibold)).foregroundColor(Desk.ink.opacity(0.75)),
                     at:CGPoint(x:split,y:size.height-4),anchor:.bottom)
        }.accessibilityLabel("색칠된 띠는 여러 근거가 겹친 지지·목표·저항 구간, 실선은 실제 종가, 빨강·초록 선은 스윙 저점·고점에서 다시 시작하는 Dynamic AVWAP(Swing 전략), 점선은 다음 단계로 가는 경우와 실패하는 경우의 예시입니다. 예측이 아닙니다.")
    }
}

/// "지지·저항은 어떻게 정했나": each cluster with its evidence, then the rules in plain words.
struct StageBandExplanation:View {
    let chart:StageChart
    func money(_ x:Double)->String {String(format:"$%.2f",x)}
    var body:some View {
        DisclosureGroup("지지·저항은 어떻게 정했나") {
            VStack(alignment:.leading,spacing:14) {
                ForEach(Array((chart.bands ?? []).enumerated()),id:\.offset) {_,b in
                    let c=StageChartView.bandColor(b.kind)
                    VStack(alignment:.leading,spacing:6) {
                        HStack(spacing:8) {
                            RoundedRectangle(cornerRadius:3).fill(c.opacity(0.35)).frame(width:18,height:12)
                            Text(b.title).font(.headline).foregroundStyle(c)
                            Text(b.isPoint ? money(b.low):money(b.low)+" – "+money(b.high)).font(.headline.monospacedDigit())
                            Spacer()
                            if !b.families.isEmpty {Text("근거 \(b.families.count)종류 겹침").font(.callout).foregroundStyle(c)}
                        }
                        Grid(alignment:.leading,horizontalSpacing:16,verticalSpacing:4) {
                            ForEach(Array(b.members.enumerated()),id:\.offset) {_,m in
                                GridRow {
                                    Text(m.family).foregroundStyle(c)
                                    Text(m.name)
                                    Text(m.price.map(money) ?? "").monospacedDigit().gridColumnAlignment(.trailing)
                                }
                            }
                        }.font(.callout).padding(.leading,26)
                    }.padding(10).background(c.opacity(0.06),in:RoundedRectangle(cornerRadius:8))
                }
                VStack(alignment:.leading,spacing:6) {
                    Text("정하는 규칙").font(.headline)
                    rule("1","가격대 후보를 5종류에서 모읍니다: 거래량 분포(POC·VAH·VAL), 피보나치(되돌림 0.382~0.786, 확장 1.272·1.618), 이동평균 EMA 21·50·89, 스윙 고저점, 전략 기준선(AVWAP·Discount 상단·PRZ).")
                    rule("2","서로 0.5 ATR 안에 있는 후보를 한 구간으로 묶습니다. 구간 폭은 1.5 ATR까지입니다.")
                    rule("3","2종류 이상의 근거가 겹친 구간만 남깁니다. 한 종류뿐인 선은 그리지 않습니다.")
                    rule("4","손절선 = 지지 구간 바닥 − 0.5 ATR. 1차 목표 = 기준가 위 가장 가까운 저항 구간의 바닥(없으면 피보나치 확장).")
                    rule("5","손절·목표는 신호가 나온 날 정해서 고정합니다. 차트의 구간은 오늘 기준으로 다시 계산하므로 목표와 조금 다를 수 있습니다.")
                }.font(.callout)
            }.padding(.top,8)
        }
    }
    func rule(_ n:String,_ text:String)->some View {
        HStack(alignment:.firstTextBaseline,spacing:8) {
            Text(n).font(.caption.bold()).frame(width:18,height:18).background(Desk.yellow.opacity(0.25),in:Circle())
            Text(text).fixedSize(horizontal:false,vertical:true)
        }
    }
}

// 요약표: one row per detected signal, Stage v2 summary.
struct SignalSummaryRow:Decodable,Identifiable {
    let id:String;let ticker:String;let session:String
    let strategy:String?;let stage:Int?;let peak:Int?;let badge:String?;let active:Bool?
    let expected:Double?;let risk:Double?;let rr:Double?;let win:Double?;let mean:Double?;let n:Int?
    let own_win:Double?;let own_mean:Double?;let own_n:Int?
    let score:Int?;let families:[String]?;let grade:String?;let error:String?
    let priority:Int?;let holding:StageHolding?;let entry_window:EntryWindow?;let end_reason:String?
    /// Set when today's close is above the max entry: the plan waits for a pullback limit.
    let wait:PullbackWait?
    /// 0 진입 직전(Stage 3·4) · 1 관찰 중(1·2) · 2 보유 관리(5) · 3 대기(새 신호 대기) · 4 관찰 종료
    var group:Int {priority ?? (active != true ? (end_reason == nil ? 3:4):[3,4].contains(stage ?? 0) ? 0:(stage ?? 0)==5 ? 2:1)}
}
/// Stage 3 → 4 (stage-v3): an opening reservation on the next session. trigger = max_entry = the cap:
/// buy at the open when it is at or under the cap, else a limit at the cap for that session only.
struct EntryWindow:Decodable {
    let trigger:Double;let max_entry:Double;let stop:Double;let target:Double;let rr:Double?
    let sessions_left:Int;let start:String?;let until:String?
    /// Wording of the applied operating rule (edge_lab.operating), when the engine sends it.
    let mode:String?;let rule:String?
    static func day(_ s:String?)->String {
        guard let s,let d=ISO8601DateFormatter.day.date(from:s) else {return "—"}
        let f=DateFormatter();f.locale=Locale(identifier:"ko_KR");f.timeZone=TimeZone(identifier:"UTC");f.dateFormat="M/d(E)"
        return f.string(from:d)
    }
    var period:String {start==until ? Self.day(start):Self.day(start)+" ~ "+Self.day(until)}
}
extension ISO8601DateFormatter {
    static let day:ISO8601DateFormatter={let f=ISO8601DateFormatter();f.formatOptions=[.withFullDate];return f}()
}
struct EntryWindowCard:View {
    let w:EntryWindow
    func money(_ x:Double)->String {String(format:"$%.2f",x)}
    var body:some View {
        VStack(alignment:.leading,spacing:10) {
            HStack(spacing:8) {
                Image(systemName:"scope").font(.title3)
                Text("매수 고려 시점").font(.system(size:18,weight:.bold))
                Text(w.sessions_left>1 ? "다음 \(w.sessions_left)거래일":"다음 거래일 하루").font(.system(size:12,weight:.bold)).padding(.horizontal,8).padding(.vertical,3)
                    .background(Desk.yellow.opacity(0.18),in:Capsule())
                Spacer()
            }
            HStack(alignment:.firstTextBaseline,spacing:18) {
                VStack(alignment:.leading,spacing:2) {
                    Text("언제").font(.caption).foregroundStyle(Desk.muted)
                    Text(w.period).font(.system(size:20,weight:.bold))
                    Text("장 시작 예약 매수").font(.caption).foregroundStyle(Desk.muted)
                }
                VStack(alignment:.leading,spacing:2) {
                    Text("매수 상한 (이 가격 이하에서만)").font(.caption).foregroundStyle(Desk.muted)
                    Text(money(w.max_entry)+" ↓").font(.system(size:24,weight:.heavy)).foregroundStyle(Desk.green)
                    Text("시가가 낮으면 시가, 높으면 지정가").font(.caption).foregroundStyle(Desk.muted)
                }
                VStack(alignment:.leading,spacing:2) {
                    Text("손절 · 1차 목표").font(.caption).foregroundStyle(Desk.muted)
                    Text(money(w.stop)+" · "+money(w.target)).font(.system(size:16,weight:.semibold))
                    Text("손익비 "+(w.rr.map{String(format:"1 : %.1f",$0)} ?? "—")+" (상한 기준)").font(.caption).foregroundStyle(Desk.muted)
                }
            }
            Text(w.rule.map{"규칙: 다음 거래일 장 시작 예약 매수 · "+$0+" 시가가 손절 \(money(w.stop)) 아래면 건너뜁니다."} ?? "규칙: 다음 거래일 장 시작에 예약 매수합니다. 시가가 \(money(w.max_entry)) 이하면 시가에, 더 높으면 \(money(w.max_entry)) 지정가로 그날만 기다립니다. 시가가 손절 \(money(w.stop)) 아래면 건너뜁니다.")
                .font(.callout).fixedSize(horizontal:false,vertical:true)
            Text("연구용 규칙 · 주문 기능 없음 · 투자 판단은 직접").font(.caption).foregroundStyle(Desk.muted)
        }.padding(16).frame(maxWidth:.infinity,alignment:.leading)
            .background(Desk.green.opacity(0.08),in:RoundedRectangle(cornerRadius:12))
            .overlay(RoundedRectangle(cornerRadius:12).stroke(Desk.green,lineWidth:2))
    }
}
struct PullbackWait:Decodable {let close:Double;let max_entry:Double;let limit:Double;let gap:Double;let now_rr:Double?}
struct StageHolding:Decodable {let held:Int;let hold_days:Int;let unrealized:Double?;let stop:Double?}
enum StageGroup {
    static let titles=["진입 직전 · Stage 3·4","관찰 중 · Stage 1·2","보유 관리 · Stage 5","대기 · 새 신호 기다림","관찰 종료"]
    /// Most urgent first, then higher Stage inside a group.
    static func before(_ a:SignalSummaryRow?,_ b:SignalSummaryRow?)->Bool? {
        let ka=(a?.group ?? 5,-(a?.stage ?? -1)),kb=(b?.group ?? 5,-(b?.stage ?? -1))
        return ka==kb ? nil:ka<kb
    }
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
        let head=["종목","구분","묶음","매수 상한","매수일","최대 진입가","섹터","전략","Stage","상태","목표까지","손절까지","손익비","현재가 기준 손익비","진입 상태","성공률 S&P500","평균 S&P500","성공률 종목","평균 종목","보조지표"]
        let rows=events.map {e->[String] in
            let r=summary[e.id]
            return [e.ticker,e.isNew ? "NEW":e.tracked ? "추적":"",StageGroup.titles[min(r?.group ?? 4,4)],
                    r?.entry_window.map{String(format:"%.2f",$0.trigger)} ?? "",r?.entry_window?.period ?? "",r?.entry_window.map{String(format:"%.2f",$0.max_entry)} ?? "",sector(e.ticker),r?.strategy ?? "",
                    "\(r?.stage ?? 0)",r?.end_reason ?? r?.badge ?? "",pct(r?.expected,signed:true),pct(r?.risk,signed:true),r?.rr.map{String(format:"1:%.1f",$0)} ?? "",
                    r?.wait?.now_rr.map{String(format:"1:%.2f",$0)} ?? "",r?.wait != nil ? "진입 불가 · 대기":"",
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
                Text(r?.strategy ?? "—").font(.system(size:15,weight:.semibold)).lineLimit(1).frame(width:120,alignment:.leading)
                VStack(alignment:.leading,spacing:4) {
                    stagePips(stage,r?.active ?? false)
                    Text("\(stage)단계 · "+(r?.badge ?? (r?.error != nil ? "계산 실패":"계산 중"))).font(.system(size:14,weight:.semibold))
                        .foregroundStyle((r?.active ?? false) ? Desk.yellow:Desk.ink).lineLimit(1)
                }.frame(width:170,alignment:.leading)
                VStack(alignment:.leading,spacing:3) {
                    if let w=r?.entry_window {
                        Text("매수 ≤ "+String(format:"$%.2f",w.max_entry)).font(.system(size:15,weight:.heavy)).foregroundStyle(Desk.green)
                        Text(EntryWindow.day(w.start)+" 장 시작 예약").font(.system(size:12,weight:.semibold)).lineLimit(1).minimumScaleFactor(0.8)
                    } else if let h=r?.holding {
                        Text("보유 \(h.held)/\(h.hold_days)거래일").font(.system(size:15,weight:.bold))
                        Text("평가 "+pct(h.unrealized,signed:true)+" · 손절 "+(h.stop.map{String(format:"$%.2f",$0)} ?? "—")).font(.system(size:13,weight:.semibold))
                            .foregroundStyle((h.unrealized ?? 0)>=0 ? Desk.green:Desk.red)
                    } else if let w=r?.wait {
                        Text("진입 불가 · 대기").font(.system(size:15,weight:.heavy)).foregroundStyle(Desk.red)
                        Text(String(format:"≤ $%.2f · 지금 1 : %@",w.max_entry,w.now_rr.map{String(format:"%.1f",$0)} ?? "—"))
                            .font(.system(size:13,weight:.semibold)).lineLimit(1).minimumScaleFactor(0.8)
                            .help(String(format:"현재 $%.2f · 눌림 지정가 $%.2f까지 %.1f%% 더 내려와야 합니다",w.close,w.limit,w.gap*100))
                    } else if r?.expected != nil {
                        HStack(spacing:8) {
                            Text("▲ "+pct(r?.expected,signed:true)).foregroundStyle(Desk.green)
                            Text("▼ "+pct(r?.risk,signed:true)).foregroundStyle(Desk.red)
                        }.font(.system(size:15,weight:.bold))
                        Text("손익비 "+(r?.rr.map{String(format:"1 : %.1f",$0)} ?? "—")).font(.system(size:13,weight:.semibold))
                    } else {Text(r?.end_reason ?? (r?.group==3 ? "새 신호 대기":"—")).font(.system(size:14,weight:.semibold))}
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
                header("성공률 (계획대로)",180);header("보조지표",120)
            }.padding(.horizontal,14)
            ScrollView {
                LazyVStack(alignment:.leading,spacing:0) {
                    let all=Array(events.enumerated())
                    ForEach(0..<5,id:\.self) {g in
                        let part=all.filter{(summary[$0.element.id]?.group ?? 4)==g}
                        if !part.isEmpty {
                            section(StageGroup.titles[g]+" · \(part.count)",g==0 ? Desk.yellow:g==1 ? Desk.green:Desk.ink)
                            ForEach(part,id:\.element.id) {i,e in row(i,e)}
                        }
                    }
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

import SwiftUI
import AppKit

struct ChartRequest:Identifiable {let id=UUID();let symbol:String;var session:String?;var reason:String?;var recalculated=false;var showPerformance=false;var strategy:String?=nil}
struct Zone:Decodable,Equatable {let period:Int;let discountTop:Double;let discountBottom:Double;let premiumBottom:Double;let premiumTop:Double;let proximityTop:Double?}
struct Candle:Decodable,Equatable {let date:String;let open:Double;let high:Double;let low:Double;let close:Double;let volume:Double;let vwap:Double?;let direction:Int;let changed:Bool;let zones:[Zone]}
struct VolumeDelta:Decodable {let period:Int;let value:Double?;let positive:Double;let negative:Double}
struct ChartPayload:Decodable {let ok:Bool;let symbol:String;let session:String;let start:String;let calculationBars:Int;let retrieved:String;let bars:[Candle];let deltas:[VolumeDelta];let note:String}

// Bound by file revision and historical endpoint; cache never masks updated prices.
actor ChartCache {
    static let shared=ChartCache()
    private var entries:[String:ChartPayload]=[:]
    private var order:[String]=[]
    private var pending:[String:Task<ChartPayload,Error>]=[:]
    func load(runtime:URL,symbol:String,session:String?) async throws->ChartPayload {
        let file=runtime.appendingPathComponent("data/watchlist/history/\(symbol).json")
        let attrs=try FileManager.default.attributesOfItem(atPath:file.path)
        let modified=(attrs[.modificationDate] as? Date)?.timeIntervalSince1970 ?? 0
        let revision="\(modified)|\(attrs[.size] ?? "")"
        let key="\(runtime.path)|\(symbol)|\(session ?? "latest")|\(revision)"
        if let cached=entries[key] {touch(key);return cached}
        if let task=pending[key] {return try await task.value}
        let task=Task.detached(priority:.userInitiated) { () throws->ChartPayload in
            let p=Process();p.executableURL=runtime.appendingPathComponent(".venv/bin/python")
            guard let script=Bundle.main.url(forResource:"chart_data",withExtension:"py") else {throw NSError(domain:"chart",code:1,userInfo:[NSLocalizedDescriptionKey:"차트 구성 파일이 없습니다."])}
            var args=["-B",script.path,runtime.path,symbol,"--count","90"]
            if let session=session {args += ["--through",session]}
            p.arguments=args;let output=Pipe();p.standardOutput=output;p.standardError=FileHandle.nullDevice
            try p.run();let bytes=output.fileHandleForReading.readDataToEndOfFile();p.waitUntilExit()
            if let result=try? JSONDecoder().decode(ChartPayload.self,from:bytes),!result.bars.isEmpty {return result}
            let reply=try JSONDecoder().decode(Reply.self,from:bytes)
            throw NSError(domain:"chart",code:2,userInfo:[NSLocalizedDescriptionKey:reply.error ?? "자료를 읽지 못했습니다."])
        }
        pending[key]=task
        do {
            let result=try await task.value
            pending[key]=nil;entries[key]=result;touch(key)
            while order.count>12 {entries.removeValue(forKey:order.removeFirst())}
            return result
        } catch {pending[key]=nil;throw error}
    }
    private func touch(_ key:String){order.removeAll{$0==key};order.append(key)}
}
extension ChartPayload {
    func window(_ count:Int)->ChartPayload {
        ChartPayload(ok:ok,symbol:symbol,session:session,start:start,calculationBars:calculationBars,retrieved:retrieved,bars:Array(bars.suffix(count)),deltas:deltas,note:note)
    }
}

struct ChartFolio:View {
    let request:ChartRequest
    @ObservedObject var model:DeskModel
    let onClose:()->Void
    var panelHeight:CGFloat=760
    @State private var payload:ChartPayload?
    @State private var error=""
    @State private var loading=true
    @State private var historical=false
    @State private var count=60
    @State private var layer=50
    @State private var fullZones=false
    @State private var hovered:Int?
    @State private var remove=false
    @State private var page=0
    var body:some View {
        VStack(spacing:12) {
            HStack {
                VStack(alignment:.leading,spacing:5){SmallLabel(text:"OBSERVATORY  /  MARKET ATLAS")
                HStack(alignment:.firstTextBaseline,spacing:14){Text(request.symbol).font(.system(size:28,weight:.semibold,design:.serif))
                Text(request.session.map{"신호 기록 \($0) · \(historical ? "당시 차트":"최신 차트")"} ?? "최근 저장된 거래일").font(.system(size:12)).foregroundStyle(Desk.muted)}}
                Spacer()
                Button("접어 두기",systemImage:"xmark"){onClose()}.keyboardShortcut(.cancelAction)
            }
            Picker("화면",selection:$page) {
                Label("차트",systemImage:"chart.xyaxis.line").tag(0)
                Label("전략 성과",systemImage:"chart.bar.xaxis").tag(1)
            }.pickerStyle(.segmented).frame(width:310)
            Divider()
            if page==0 {
                ScrollView {chartPage.padding(.bottom,12)}
            } else {
                ScrollView {
                    if let performance=model.data?.performance {
                        PerformancePanel(summary:performance,symbol:request.symbol).padding(.bottom,12)
                    } else {ContentUnavailableView("성과 자료 준비 중",systemImage:"chart.bar")}
                }
            }
        }.padding(24).frame(width:1020,height:panelHeight)
            .background(PaperSurface()).foregroundStyle(Desk.ink)
            .onAppear {
                page=request.showPerformance ? 1:0
                if !request.showPerformance, let performance=model.data?.performance {
                    PerformanceSelection.shared.configure(performance,symbol:request.symbol,session:request.session,kind:nil,strategy:request.strategy)
                }
            }
            .task(id:"\(count)|\(historical)"){await load()}
            .alert("\(request.symbol) 문서를 감시 목록에서 보관할까요?",isPresented:$remove){Button("취소",role:.cancel){};Button("감시 해제",role:.destructive){model.command(["remove",request.symbol]){onClose()}}} message:{Text("과거 기록은 남습니다. 보관 서랍에서 다시 추가할 수 있습니다.")}
            .overlay(alignment:.bottom){if !model.error.isEmpty {Text(model.error).font(.system(size:12)).foregroundStyle(Desk.red).padding(10).background(Desk.sheet)}}
    }
    var chartPage:some View {
        VStack(alignment:.leading,spacing:10) {
            if let value=model.data?.valuations?[request.symbol] {PriceLevelStrip(value:value)}
            if let reason=request.reason {Text((request.recalculated ? "재계산 근거 · ":"발생 당시 근거 · ")+reason).font(.system(size:12,weight:.medium)).foregroundStyle(Desk.green).lineLimit(3)}
            HStack {
                choices([30,60,90],selection:$count,label:"표시 기간")
                if request.session != nil {
                    Button(historical ? "최신 차트 보기":"신호 당시 차트 보기") {historical.toggle()}.font(.system(size:11)).help("신호 발생 당시의 근거는 유지하며 차트 표시 시점만 바꿉니다.")
                }
                Spacer()
                Button {fullZones.toggle()} label:{Label(fullZones ? "전체 Zone":"가격 중심",systemImage:fullZones ? "arrow.up.left.and.arrow.down.right":"scope")
                    .font(.system(size:11,weight:.medium))
                    .padding(.horizontal,10)
                    .padding(.vertical,8)
                    .background(Desk.ink.opacity(0.06))}
                    .buttonStyle(.plain)
                    .help("가격 중심은 캔들과 AVWAP에 맞춰 축을 잡습니다. 화면 밖 Zone은 하단 가격표에 남습니다.")
                Text("ZONE").font(.system(size:11,design:.monospaced)).foregroundStyle(Desk.muted)
                choices([50,200,0],selection:$layer,label:"Zone 기간")
            }
            if loading {VStack(spacing:15){ProgressView();Text("과거 자료를 펼치는 중…").font(.system(size:13))}.frame(maxWidth:.infinity,maxHeight:.infinity)}
            else if let p=payload {
                let b=p.bars[min(hovered ?? (p.bars.count-1),p.bars.count-1)]
                HStack(spacing:16){Text(b.date).bold();Text(String(format:"O %.2f   H %.2f   L %.2f   C %.2f",b.open,b.high,b.low,b.close));Spacer();Text(b.vwap.map{String(format:"AVWAP %.2f",$0)} ?? "AVWAP —").foregroundStyle(Desk.green)}.font(.system(size:11,design:.monospaced))
                CandlePlot(bars:p.bars,layer:layer,fullZones:fullZones,hovered:$hovered).frame(height:340)
                HStack(spacing:18){legend("상승: 빈 몸통 · 하락: 채움",Color(hex:0x345A72));legend("AVWAP 상승",Desk.green);legend("하락",Desk.red);legend("Discount",Color(hex:0x477E8C));legend("Premium",Desk.red);Text(fullZones ? "전체 Zone 축":"가격·AVWAP 중심 축").font(.system(size:11)).foregroundStyle(Desk.muted)}
                ForEach(b.zones.filter{layer==0 || $0.period==layer},id:\.period){z in
                    Text(String(format:"%d일   Discount  $%.2f–%.2f     Premium  $%.2f–%.2f",z.period,z.discountBottom,z.discountTop,z.premiumBottom,z.premiumTop)+(z.proximityTop.map{String(format:"   현행 의심 ≤ $%.2f",$0)} ?? "")).font(.system(size:11,design:.monospaced)).foregroundStyle(Desk.muted)
                }
                HStack(spacing:14){ForEach(p.deltas,id:\.period){d in
                    VStack(alignment:.leading,spacing:5){SmallLabel(text:"\(d.period)일 추정 DELTA")
                    Text(d.value.map{String(format:"%+.1f%%",$0)} ?? "계산 불가")
                        .font(.system(size:18,weight:.medium,design:.serif))
                        .foregroundStyle((d.value ?? 0)>=0 ? Desk.green:Desk.red)}
                        .padding(.horizontal,18)
                        .padding(.vertical,6)
                        .frame(maxWidth:.infinity,alignment:.leading)
                        .background(Desk.ink.opacity(0.04))
                        .overlay(Rectangle()
                        .stroke(Desk.line,lineWidth:0.6))
                }}
                Text(p.note).font(.system(size:11)).foregroundStyle(Desk.muted)
                HStack {Text("표시 \(p.bars.count)봉 / 계산 \(p.calculationBars.formatted())봉 · \(p.start)부터 · 자료 \(p.session)").font(.system(size:11,design:.monospaced)).foregroundStyle(Desk.muted)
                Spacer()
                if model.data?.stocks.contains(where:{$0.symbol==request.symbol && $0.active})==true {Button {remove=true} label:{Label("감시 해제 · 보관",systemImage:"archivebox")
                    .font(.system(size:12,weight:.semibold))
                    .padding(9)
                    .foregroundStyle(Desk.red)
                    .overlay(RoundedRectangle(cornerRadius:2)
                    .stroke(Desk.red,lineWidth:1.5))
                    .rotationEffect(.degrees(-2))}
                    .buttonStyle(.plain)
                    .disabled(model.busy)}}
            } else {VStack(spacing:16){Image(systemName:"doc.questionmark").font(.largeTitle);Text(error).multilineTextAlignment(.center);Button("다시 읽기"){Task{await load()}}}.frame(maxWidth:.infinity,maxHeight:.infinity)}
        }
    }
    func choices(_ values:[Int],selection:Binding<Int>,label:String)->some View {
        HStack(spacing:2){ForEach(values,id:\.self){v in Button {selection.wrappedValue=v} label:{Text(v==0 ? "둘 다":"\(v)일")
            .font(.system(size:12,weight:.medium))
            .padding(.horizontal,15)
            .padding(.vertical,7)
            .background(selection.wrappedValue==v ? Desk.green:Color.clear)
            .foregroundStyle(selection.wrappedValue==v ? Desk.sheet:Desk.ink)}
            .buttonStyle(.plain)
            .accessibilityLabel("\(label) \(v==0 ? "둘 다":String(v)+"일")")
            .accessibilityAddTraits(selection.wrappedValue==v ? .isSelected:[])}}
            .padding(3)
            .background(Desk.ink.opacity(0.06))
            .overlay(Rectangle()
            .stroke(Desk.line,lineWidth:0.7))
    }
    func legend(_ text:String,_ color:Color)->some View {HStack(spacing:5){Circle().fill(color).frame(width:5,height:5);Text(text).font(.system(size:11)).foregroundStyle(Desk.muted)}}
    func load() async {
        if payload==nil {loading=true};error="";hovered=nil
        do {
            let result=try await ChartCache.shared.load(runtime:model.runtime,symbol:request.symbol,session:historical ? request.session:nil)
            try Task.checkCancellation()
            payload=result.window(count)
        } catch is CancellationError {return}
        catch {self.error=error.localizedDescription;payload=nil}
        loading=false
    }

}

struct ChartInk:View,Equatable {
    let bars:[Candle];let layer:Int;var fullZones=false
    var selectedZones:[Zone] {bars.flatMap{$0.zones.filter{layer==0 || $0.period==layer}}}
    var bounds:(Double,Double) {
        let values=bars.flatMap{[$0.low,$0.high]+($0.vwap.map{[$0]} ?? [])}+(fullZones ? selectedZones.flatMap{[$0.discountBottom,$0.premiumTop]}:[])
        let lo=values.min() ?? 0;let hi=values.max() ?? 1;let pad=max((hi-lo)*0.08,0.1);return (lo-pad,hi+pad)
    }
    var body:some View {
        GeometryReader {geo in
            Canvas(rendersAsynchronously:true) {ctx,size in
                let left:CGFloat=12,right:CGFloat=64,top:CGFloat=16
                let width=size.width-left-right,priceHeight=size.height-110
                let step=width/CGFloat(bars.count)
                let (lo,hi)=bounds
                func x(_ i:Int)->CGFloat {left+(CGFloat(i)+0.5)*step}
                func y(_ v:Double)->CGFloat {top+CGFloat((hi-v)/(hi-lo))*priceHeight}
                for tick in 0...4 {
                    let value=lo+(hi-lo)*Double(tick)/4
                    var line=Path();line.move(to:CGPoint(x:left,y:y(value)));line.addLine(to:CGPoint(x:size.width-right,y:y(value)))
                    ctx.stroke(line,with:.color(Desk.ink.opacity(0.12)),style:StrokeStyle(lineWidth:0.6,dash:[3,4]))
                    ctx.draw(Text(String(format:"%.2f",value)).font(.system(size:11,design:.monospaced)).foregroundColor(Desk.muted),at:CGPoint(x:size.width-right+8,y:y(value)),anchor:.leading)
                }
                // Clip out-of-range prices instead of letting remote zones flatten the axis.
                var priceCtx=ctx
                priceCtx.clip(to:Path(CGRect(x:left,y:top,width:width,height:priceHeight)))
                for period in [200,50] where layer==0 || layer==period {
                    for discount in [true,false] {
                        var band=Path();var edge=Path();var lower:[CGPoint]=[]
                        for (i,b) in bars.enumerated() {
                            guard let z=b.zones.first(where:{$0.period==period}) else{continue}
                            let upper=discount ? z.discountTop:z.premiumTop
                            let bottom=discount ? z.discountBottom:z.premiumBottom
                            let a=CGPoint(x:x(i)-step/2,y:y(upper)),c=CGPoint(x:x(i)+step/2,y:y(upper))
                            if i==0 {band.move(to:a);edge.move(to:a)} else {band.addLine(to:a);edge.addLine(to:a)}
                            band.addLine(to:c);edge.addLine(to:c)
                            lower.append(CGPoint(x:x(i)-step/2,y:y(bottom)));lower.append(CGPoint(x:x(i)+step/2,y:y(bottom)))
                        }
                        for point in lower.reversed(){band.addLine(to:point)};band.closeSubpath()
                        let color=discount ? Color(hex:0x477E8C):Desk.red
                        priceCtx.fill(band,with:.color(color.opacity(period==50 ? 0.16:0.08)))
                        priceCtx.stroke(edge,with:.color(color.opacity(0.7)),style:StrokeStyle(lineWidth:period==50 ? 1:0.8,dash:period==50 ? []:[4,3]))
                        if let z=bars.last?.zones.first(where:{$0.period==period}) {
                            let v=discount ? z.discountTop:z.premiumTop
                            if v>=lo && v<=hi {ctx.draw(Text("\(period) \(discount ? "DISCOUNT":"PREMIUM")").font(.system(size:10,weight:.semibold,design:.monospaced)).foregroundColor(color),at:CGPoint(x:left+6,y:y(v)-7),anchor:.leading)}
                        }
                    }
                }
                let volumeMax=max(bars.map{$0.volume}.max() ?? 1,1)
                var previous:Candle?
                for (i,b) in bars.enumerated() {
                    let color=Color(hex:0x345A72)
                    var wick=Path();wick.move(to:CGPoint(x:x(i),y:y(b.high)));wick.addLine(to:CGPoint(x:x(i),y:y(b.low)))
                    priceCtx.stroke(wick,with:.color(color),lineWidth:1)
                    let body=CGRect(x:x(i)-step*0.28,y:min(y(b.open),y(b.close)),width:step*0.56,height:max(abs(y(b.open)-y(b.close)),1))
                    priceCtx.fill(Path(body),with:.color(b.close<b.open ? color:Color(hex:0xF4E9D0)))
                    priceCtx.stroke(Path(body),with:.color(color),lineWidth:1)
                    if let v=b.vwap,let prev=previous,let pv=prev.vwap,!b.changed {
                        var line=Path();line.move(to:CGPoint(x:x(i-1),y:y(pv)));line.addLine(to:CGPoint(x:x(i),y:y(v)))
                        priceCtx.stroke(line,with:.color(b.direction>0 ? Desk.green:Desk.red),lineWidth:1.8)
                    }
                    previous=b
                    let vh=CGFloat(b.volume/volumeMax)*42
                    ctx.fill(Path(CGRect(x:x(i)-step*0.28,y:size.height-30-vh,width:step*0.56,height:vh)),with:.color((b.close>=b.open ? Desk.green:Desk.red).opacity(0.45)))
                    if i%max(1,bars.count/6)==0 || i==bars.count-1 {
                        ctx.draw(Text(String(b.date.suffix(5))).font(.system(size:10,design:.monospaced)).foregroundColor(Desk.muted),at:CGPoint(x:x(i),y:size.height-10))
                    }
                }
            }

        }.accessibilityLabel("\(bars.count)거래일 캔들, AVWAP와 \(layer==0 ? "50일 및 200일":String(layer)+"일") Discount·Premium 구간")
    }
}

// The immutable chart is independent of pointer state; only this small overlay updates.
struct CandlePlot:View {
    let bars:[Candle];let layer:Int;var fullZones=false
    @Binding var hovered:Int?
    var body:some View {
        GeometryReader {geo in
            ZStack {
                ChartInk(bars:bars,layer:layer,fullZones:fullZones).equatable()
                Canvas {ctx,size in
                    guard let i=hovered,i>=0,i<bars.count else{return}
                    let (lo,hi)=ChartInk(bars:bars,layer:layer,fullZones:fullZones).bounds
                    let x:CGFloat=12+(CGFloat(i)+0.5)*(size.width-76)/CGFloat(bars.count)
                    let y:CGFloat=16+CGFloat((hi-bars[i].close)/(hi-lo))*(size.height-110)
                    var path=Path();path.move(to:CGPoint(x:x,y:16));path.addLine(to:CGPoint(x:x,y:size.height-25))
                    ctx.stroke(path,with:.color(Desk.ink.opacity(0.45)),style:StrokeStyle(lineWidth:0.8,dash:[3,3]))
                    ctx.fill(Path(ellipseIn:CGRect(x:x-3,y:y-3,width:6,height:6)),with:.color(Desk.ink))
                }.allowsHitTesting(false).accessibilityHidden(true)
            }.contentShape(Rectangle()).onContinuousHover{phase in
                let next:Int?
                switch phase {
                case .active(let point):next=max(0,min(bars.count-1,Int((point.x-12)/max(1,geo.size.width-76)*CGFloat(bars.count))))
                case .ended:next=nil
                }
                if hovered != next {hovered=next}
            }
        }
    }
}

import SwiftUI
import AppKit

struct DeskSurface: View {
    var body: some View {
        ZStack {
            LinearGradient(colors:[Color(hex:0x33271F),Color(hex:0x171C19),Color(hex:0x30251E)],startPoint:.topLeading,endPoint:.bottomTrailing)
            Canvas(rendersAsynchronously:true) { ctx,size in
                for i in 0..<150 {
                    let y=CGFloat(i)*13
                    var p=Path();p.move(to:CGPoint(x:0,y:y))
                    p.addCurve(to:CGPoint(x:size.width,y:y+8),control1:CGPoint(x:size.width*0.3,y:y-12),control2:CGPoint(x:size.width*0.7,y:y+18))
                    ctx.stroke(p,with:.color(Color(hex:0xBA9160).opacity(i%4==0 ? 0.055:0.022)),lineWidth:1)
                }
            }
            RadialGradient(colors:[Color(hex:0xD7B877).opacity(0.13),.clear],center:.topLeading,startRadius:0,endRadius:900)
        }.allowsHitTesting(false)
    }
}
// Shared, immutable texture tiles: do not redraw hundreds of grain paths per card.
private enum MaterialGrain {
    static let light=make(dark:false)
    static let dark=make(dark:true)
    private static func make(dark:Bool)->NSImage {
        let rep=NSBitmapImageRep(bitmapDataPlanes:nil,pixelsWide:256,pixelsHigh:256,bitsPerSample:8,samplesPerPixel:4,hasAlpha:true,isPlanar:false,colorSpaceName:.deviceRGB,bytesPerRow:0,bitsPerPixel:0)!
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current=NSGraphicsContext(bitmapImageRep:rep)
        NSColor.clear.setFill();NSRect(x:0,y:0,width:256,height:256).fill()
        (dark ? NSColor.white:NSColor.black).withAlphaComponent(0.045).setFill()
        for i in 0..<160 {
            NSRect(x:CGFloat((i*137)%251),y:CGFloat((i*239)%253),width:CGFloat(i%3+1),height:0.5).fill()
        }
        NSGraphicsContext.restoreGraphicsState()
        let image=NSImage(size:NSSize(width:256,height:256));image.addRepresentation(rep);return image
    }
}
struct PaperSurface: View {
    var dark=false
    var body: some View {
        LinearGradient(colors:dark ? [Color(hex:0x384137),Color(hex:0x252D27)] : [Color(hex:0xE7D7B0),Color(hex:0xF3E8CE),Color(hex:0xDCC9A1)],startPoint:.leading,endPoint:.trailing)
            .overlay{Image(nsImage:dark ? MaterialGrain.dark:MaterialGrain.light).resizable(resizingMode:.tile).interpolation(.none)}
            .allowsHitTesting(false).accessibilityHidden(true)
    }
}
struct PaperRoll: View {
    var body: some View {
        Capsule().fill(LinearGradient(colors:[Color(hex:0x927B52),Color(hex:0xF3E5BF),Color(hex:0xC9B48A),Color(hex:0x786343)],startPoint:.top,endPoint:.bottom))
            .frame(height:12).overlay(Capsule().stroke(Color(hex:0x6A5639).opacity(0.4),lineWidth:0.6)).shadow(color:.black.opacity(0.25),radius:3,y:3)
    }
}
struct DeskOrnament: View {
    var body: some View {
        ZStack {
            Ellipse().fill(.black.opacity(0.25)).frame(width:94,height:28).offset(y:16)
            RoundedRectangle(cornerRadius:7)
                .fill(LinearGradient(colors:[Color(hex:0x48504B),Color(hex:0x101C1C)],startPoint:.topLeading,endPoint:.bottomTrailing))
                .frame(width:40,height:43)
                .rotationEffect(.degrees(-8))
                .overlay(Circle()
                .fill(Color(hex:0x101A18))
                .frame(width:22,height:22)
                .overlay(Circle()
                .stroke(Color(hex:0x9A8457),lineWidth:3))
                .offset(y:-4))
            Canvas(rendersAsynchronously:true) {ctx,size in
                var feather=Path();feather.move(to:CGPoint(x:39,y:66));feather.addCurve(to:CGPoint(x:100,y:0),control1:CGPoint(x:34,y:29),control2:CGPoint(x:77,y:0));feather.addCurve(to:CGPoint(x:39,y:66),control1:CGPoint(x:97,y:40),control2:CGPoint(x:68,y:51));feather.closeSubpath()
                ctx.fill(feather,with:.linearGradient(Gradient(colors:[Color(hex:0xF0E6CF),Color(hex:0xAE9874)]),startPoint:CGPoint(x:60,y:0),endPoint:CGPoint(x:80,y:65)))
                var spine=Path();spine.move(to:CGPoint(x:30,y:76));spine.addQuadCurve(to:CGPoint(x:98,y:3),control:CGPoint(x:57,y:22));ctx.stroke(spine,with:.color(Color(hex:0x806C4E)),lineWidth:1)
                for i in 0..<8 {var p=Path();let y=CGFloat(i)*5+15;p.move(to:CGPoint(x:82-CGFloat(i)*4,y:y+4));p.addLine(to:CGPoint(x:91-CGFloat(i)*2,y:y-3));ctx.stroke(p,with:.color(Color(hex:0x6C593E).opacity(0.24)),lineWidth:0.6)}
            }.frame(width:110,height:80).offset(x:20,y:-18)

        }.frame(width:120,height:75).accessibilityHidden(true)
    }
}
struct DeskBell: View {
    var enabled:Bool;var loading:Bool;var action:()->Void
    @AppStorage("deskSound") private var sound=true
    @Environment(\.accessibilityReduceMotion) private var reduce
    @State private var pressed=false
    @State private var requested=false
    var body: some View {
        Button {requested=true;action()} label:{
            HStack(spacing:14) {
                ZStack {
                    Circle().fill(Color(hex:0xEACD80).opacity(enabled ? 0.18:0)).frame(width:72,height:72).blur(radius:8)
                    Circle().fill(Color(hex:0x30281C)).frame(width:58,height:58).shadow(color:.black.opacity(0.5),radius:4,x:2,y:4)
                    Circle().fill(RadialGradient(colors:enabled ? [Color(hex:0xF2D993),Color(hex:0xA78543),Color(hex:0x53402A)] : [Color(hex:0xB3A17B),Color(hex:0x6A5B40),Color(hex:0x453A2C)],center:.topLeading,startRadius:2,endRadius:58)).frame(width:51,height:51)
                    Circle().stroke(Color(hex:0xE8CF90).opacity(0.6),lineWidth:1).frame(width:43,height:43)
                    Circle().fill(Color(hex:0xE2C483)).frame(width:13,height:13).shadow(color:.black.opacity(0.4),radius:2,y:2)
                }.scaleEffect(pressed && !reduce ? 0.93:1)
                VStack(alignment:.leading,spacing:5){Text(loading ? "연결 중" : enabled ? "알림 켜짐":"알림 꺼짐").font(.system(size:13,weight:.semibold));Text("TELEGRAM BELL").font(.system(size:10,design:.monospaced)).tracking(1.4).opacity(0.65)}
            }.foregroundStyle(Desk.parchment).contentShape(Rectangle())
        }.buttonStyle(.plain).disabled(loading).help("알림 발송만 전환 · 자동 검사와 기록은 유지")
        .onChange(of:enabled){old,new in
            guard requested else{return};requested=false
            if sound {NSSound(named:NSShortSoundName())?.play()}
            withAnimation(.easeOut(duration:0.12)){pressed=true}
            DispatchQueue.main.asyncAfter(deadline:.now()+0.15){withAnimation(.easeOut(duration:0.2)){pressed=false}}
        }
    }
    func NSShortSoundName()->NSSound.Name {NSSound.Name("Tink")}
}
struct FolioRow: View {
    let stock:Stock;var open:()->Void
    @State private var hover=false
    @Environment(\.accessibilityReduceMotion) private var reduce
    var body: some View {
        Button(action:open) {
            HStack(spacing:12) {
                Rectangle().fill(stock.status.contains("매수") ? Desk.green:stock.status.contains("의심") || stock.status.contains("관찰") ? Desk.yellow:Desk.muted).frame(width:4)
                VStack(alignment:.leading,spacing:6){Text(stock.symbol).font(.system(size:17,weight:.semibold,design:.serif));Text(stock.status).font(.system(size:11)).foregroundStyle(Desk.muted).lineLimit(2)}
                Spacer(minLength:0)
                Image(systemName:"arrow.up.left").font(.system(size:11)).opacity(hover ? 0.8:0.25)
            }.padding(.vertical,12).padding(.horizontal,12).frame(minHeight:63).background{PaperSurface().shadow(color:.black.opacity(0.15),radius:2,x:2,y:3)}
                .overlay(Rectangle().stroke(Color(hex:0xB7A17A),lineWidth:0.6))
                .offset(x:hover && !reduce ? -6:0)
        }.buttonStyle(.plain).foregroundStyle(Desk.ink).padding(.horizontal,12).padding(.vertical,4)
            .onHover{v in withAnimation(.easeOut(duration:reduce ? 0:0.18)){hover=v}}
            .accessibilityLabel("\(stock.symbol) 차트 열기 · \(stock.status)")
    }
}

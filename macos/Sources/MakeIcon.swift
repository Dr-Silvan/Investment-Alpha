import AppKit
let folder=URL(fileURLWithPath:CommandLine.arguments[1],isDirectory:true)
try FileManager.default.createDirectory(at:folder,withIntermediateDirectories:true)
func make(_ size:Int,_ name:String) throws {
    let rep=NSBitmapImageRep(bitmapDataPlanes:nil,pixelsWide:size,pixelsHigh:size,bitsPerSample:8,samplesPerPixel:4,hasAlpha:true,isPlanar:false,colorSpaceName:.deviceRGB,bytesPerRow:0,bitsPerPixel:0)!
    let context=NSGraphicsContext(bitmapImageRep:rep)!
    NSGraphicsContext.saveGraphicsState();NSGraphicsContext.current=context
    let s=CGFloat(size);let inset=s*0.03
    NSColor(calibratedRed:0.065,green:0.074,blue:0.070,alpha:1).setFill()
    NSBezierPath(roundedRect:NSRect(x:inset,y:inset,width:s-2*inset,height:s-2*inset),xRadius:s*0.21,yRadius:s*0.21).fill()
    NSColor(calibratedRed:0.18,green:0.20,blue:0.18,alpha:1).setStroke()
    let guide=NSBezierPath();guide.move(to:NSPoint(x:s*0.15,y:s*0.50));guide.line(to:NSPoint(x:s*0.85,y:s*0.50));guide.lineWidth=max(1,s*0.003);guide.stroke()
    let path=NSBezierPath();let points:[(CGFloat,CGFloat)]=[(0.15,0.50),(0.30,0.50),(0.38,0.61),(0.46,0.31),(0.56,0.75),(0.64,0.50),(0.85,0.50)]
    path.move(to:NSPoint(x:points[0].0*s,y:points[0].1*s));for p in points.dropFirst(){path.line(to:NSPoint(x:p.0*s,y:p.1*s))}
    path.lineWidth=s*0.032;path.lineCapStyle = .round;path.lineJoinStyle = .round
    NSColor(calibratedRed:0.86,green:0.78,blue:0.65,alpha:1).setStroke();path.stroke()
    NSColor(calibratedRed:0.70,green:0.33,blue:0.28,alpha:1).setFill();NSBezierPath(ovalIn:NSRect(x:s*0.817,y:s*0.467,width:s*0.066,height:s*0.066)).fill()
    NSGraphicsContext.restoreGraphicsState()
    try rep.representation(using:.png,properties:[:])!.write(to:folder.appendingPathComponent(name))
}
for base in [16,32,128,256,512] {try make(base,"icon_\(base)x\(base).png");try make(base*2,"icon_\(base)x\(base)@2x.png")}

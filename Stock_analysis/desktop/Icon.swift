import AppKit

// Draw the chart in the app's chat bubble at each native icon resolution.
let directory = URL(fileURLWithPath: CommandLine.arguments[1])
for size in [16, 32, 128, 256, 512] {
    for scale in [1,2] {
        let pixels = size * scale
        let bitmap = NSBitmapImageRep(bitmapDataPlanes:nil, pixelsWide:pixels, pixelsHigh:pixels,
            bitsPerSample:8, samplesPerPixel:4, hasAlpha:true, isPlanar:false,
            colorSpaceName:.deviceRGB, bytesPerRow:0, bitsPerPixel:0)!
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep:bitmap)
        let transform = NSAffineTransform()
        transform.scale(by:CGFloat(pixels)/1024)
        transform.concat()
        let tile = NSBezierPath(roundedRect:NSRect(x:93,y:93,width:838,height:838),xRadius:185,yRadius:185)
        let top = NSColor(srgbRed:0.46,green:0.43,blue:0.96,alpha:1)
        let bottom = NSColor(srgbRed:0.25,green:0.21,blue:0.67,alpha:1)
        NSGradient(starting:bottom,ending:top)!.draw(in:tile,angle:90)
        NSColor.white.setFill()
        NSBezierPath(roundedRect:NSRect(x:222,y:328,width:580,height:444),xRadius:110,yRadius:110).fill()
        let tail = NSBezierPath()
        tail.move(to:NSPoint(x:330,y:365))
        tail.line(to:NSPoint(x:330,y:228))
        tail.line(to:NSPoint(x:522,y:365))
        tail.fill()
        let chart = NSBezierPath()
        chart.move(to:NSPoint(x:324,y:457))
        for (x,y) in [(450,577),(540,495),(700,650)] {
            chart.line(to:NSPoint(x:x,y:y))
        }
        chart.lineWidth=54
        chart.lineCapStyle = .round
        chart.lineJoinStyle = .round
        bottom.setStroke()
        chart.stroke()
        NSGraphicsContext.restoreGraphicsState()
        let suffix = scale == 1 ? "" : "@2x"
        let url = directory.appendingPathComponent("icon_\(size)x\(size)\(suffix).png")
        try bitmap.representation(using:.png,properties:[:])!.write(to:url)
    }
}

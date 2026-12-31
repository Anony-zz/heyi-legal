// Offline only. The document is supplied over stdin. No files are written.
import Foundation
import Vision
import ImageIO
import CoreGraphics

let input = FileHandle.standardInput.readDataToEndOfFile() as CFData
let pages = CommandLine.arguments.dropFirst().compactMap { Int($0) }
let document = pages.isEmpty ? nil : CGDataProvider(data: input).flatMap { CGPDFDocument($0) }
let images = pages.isEmpty ? CGImageSourceCreateWithData(input, nil) : nil

func pageImage(_ n: Int) -> CGImage? {
    if let doc = document, let page = doc.page(at: n) {
        let rect = page.getBoxRect(.cropBox)
        guard !rect.isEmpty, !rect.isInfinite, rect.width.isFinite, rect.height.isFinite else { return nil }
        // About 300 dpi for A4. Bound the longer side even for oversized sheets.
        let scale = 3508.0 / max(rect.width, rect.height)
        guard scale.isFinite && scale > 0 else { return nil }
        let rotated = page.rotationAngle % 180 != 0
        let contentWidth = rotated ? rect.height : rect.width
        let contentHeight = rotated ? rect.width : rect.height
        let w = Int(ceil(scale * contentWidth))
        let h = Int(ceil(scale * contentHeight))
        guard let ctx = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 0,
                                  space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { return nil }
        let dst = CGRect(x: 0, y: 0, width: w, height: h)
        ctx.setFillColor(gray: 1, alpha: 1)
        ctx.fill(dst)
        // The PDF transform alone may center the page without enlarging it.
        // Scale explicitly and handle crop origin and rotation in page points.
        ctx.translateBy(x: (CGFloat(w) - contentWidth * scale) / 2,
                        y: (CGFloat(h) - contentHeight * scale) / 2)
        ctx.scaleBy(x: scale, y: scale)
        let pageRect = CGRect(x: 0, y: 0, width: contentWidth, height: contentHeight)
        ctx.concatenate(page.getDrawingTransform(.cropBox, rect: pageRect, rotate: 0, preserveAspectRatio: true))
        ctx.drawPDFPage(page)
        return ctx.makeImage()
    }
    guard let src = images else { return nil }
    return CGImageSourceCreateThumbnailAtIndex(src, n-1, [
        kCGImageSourceCreateThumbnailFromImageAlways: true,
        kCGImageSourceThumbnailMaxPixelSize: 3000,
        kCGImageSourceCreateThumbnailWithTransform: true
    ] as CFDictionary)
}

let targets = images.map { Array(0..<min(100, CGImageSourceGetCount($0))).map { $0+1 } } ?? pages
if let source = images, CGImageSourceGetCount(source) > 100 { exit(2) }
for n in targets {
    autoreleasepool {
        var lines: [String] = []
        if let cg = pageImage(n) {
            let request = VNRecognizeTextRequest()
            request.recognitionLevel = .accurate
            request.recognitionLanguages = ["zh-Hans", "en-US", "zh-Hant"]
            request.usesLanguageCorrection = false
            let handler = VNImageRequestHandler(cgImage: cg, options: [:])
            if (try? handler.perform([request])) != nil {
                lines = request.results?.compactMap { $0.topCandidates(1).first?.string } ?? []
            }
        }
        if let json = try? JSONEncoder().encode([String(n): lines.joined(separator: "\n")]) {
            FileHandle.standardOutput.write(json + Data([10]))
        }
    }
}

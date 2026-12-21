// Decode public PN0300 quick-start PDF QR labels locally without opening their targets.
import AppKit
import PDFKit
import Vision

guard CommandLine.arguments.count == 3 else {
    fatalError("Usage: swift pn0300-guide-qr.swift guide-v1.0.pdf guide-v1.1.pdf")
}
let expected = "https://www.plaud.ai/pages/plaud-note-pro-ui"
for path in CommandLine.arguments.dropFirst() {
    let url = URL(fileURLWithPath: path)
    guard let pdf = PDFDocument(url: url), pdf.pageCount == 2 else {
        fatalError("Expected a readable two-page PN0300 guide")
    }
    for pageIndex in 0..<pdf.pageCount {
        guard let page = pdf.page(at: pageIndex) else { fatalError("Cannot read page") }
        let bounds = page.bounds(for: .mediaBox)
        var rect = CGRect(origin: .zero, size: NSSize(width: bounds.width * 4, height: bounds.height * 4))
        let thumbnail = page.thumbnail(of: rect.size, for: .mediaBox)
        guard let image = thumbnail.cgImage(forProposedRect: &rect, context: nil, hints: nil) else {
            fatalError("Cannot rasterize page")
        }
        let request = VNDetectBarcodesRequest()
        request.symbologies = [.qr]
        try VNImageRequestHandler(cgImage: image, options: [:]).perform([request])
        let codes = Set(request.results?.compactMap(\.payloadStringValue) ?? [])
        guard codes.contains(expected) else { fatalError("Expected display-status QR code was not detected") }
        print("PASS \(url.lastPathComponent), page \(pageIndex + 1): \(expected)")
    }
}

// reverse-reel: on-device text + face + person boxes using Apple's Vision framework.
// Usage: vision_layout <image> [<image> ...]   (or: vision_layout --list file_with_paths.txt)
// Prints one JSON object: {"frames": {path: {"w":..,"h":..,"text":[...],"faces":[...],"people":[...]}}}
// Boxes are normalised to the frame, origin TOP-LEFT: x, y, w, h in 0..1.
import Foundation
import Vision
import AppKit

func topLeft(_ r: CGRect) -> [String: Double] {
    return ["x": Double(r.origin.x), "y": Double(1 - r.origin.y - r.size.height),
            "w": Double(r.size.width), "h": Double(r.size.height)]
}

var paths = Array(CommandLine.arguments.dropFirst())
if paths.first == "--list", paths.count > 1,
   let s = try? String(contentsOfFile: paths[1], encoding: .utf8) {
    paths = s.split(separator: "\n").map(String.init).filter { !$0.isEmpty }
}

var out: [String: Any] = [:]
for p in paths {
    guard let img = NSImage(contentsOfFile: p),
          let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
        out[p] = ["error": "unreadable"]; continue
    }
    let textReq = VNRecognizeTextRequest()
    textReq.recognitionLevel = .accurate
    textReq.usesLanguageCorrection = false
    textReq.minimumTextHeight = 0.012
    let faceReq = VNDetectFaceRectanglesRequest()
    let humanReq = VNDetectHumanRectanglesRequest()
    let handler = VNImageRequestHandler(cgImage: cg, options: [:])
    try? handler.perform([textReq, faceReq, humanReq])

    var texts: [[String: Any]] = []
    for o in textReq.results ?? [] {
        guard let c = o.topCandidates(1).first else { continue }
        var d: [String: Any] = topLeft(o.boundingBox)
        d["text"] = c.string
        d["conf"] = Double(c.confidence)
        texts.append(d)
    }
    var faces: [[String: Any]] = []
    for f in faceReq.results ?? [] {
        var d: [String: Any] = topLeft(f.boundingBox)
        d["conf"] = Double(f.confidence)
        faces.append(d)
    }
    var people: [[String: Any]] = []
    for h in humanReq.results ?? [] {
        var d: [String: Any] = topLeft(h.boundingBox)
        d["conf"] = Double(h.confidence)
        people.append(d)
    }
    out[p] = ["w": cg.width, "h": cg.height, "text": texts, "faces": faces, "people": people]
}
let data = try! JSONSerialization.data(withJSONObject: ["frames": out], options: [])
FileHandle.standardOutput.write(data)

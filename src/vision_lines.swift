import Foundation
import Vision
import ImageIO
import CoreGraphics

struct RawBox {
    let ymin: Double
    let xmin: Double
    let ymax: Double
    let xmax: Double
    let text: String
    let confidence: Float
}

struct ClusteredLine: Codable {
    let line_index: Int
    let ymin: Int
    let xmin: Int
    let ymax: Int
    let xmax: Int
    let y_px_top: Int
    let y_px_bot: Int
    let text: String
    let confidence: Double
}

struct ImageVisionResult: Codable {
    let path: String
    let width: Int
    let height: Int
    let raw_observation_count: Int
    let line_count: Int
    let lines: [ClusteredLine]
    let error: String?
}

func recognizeImage(at path: String) -> ImageVisionResult {
    let url = URL(fileURLWithPath: path)
    guard let src = CGImageSourceCreateWithURL(url as CFURL, nil),
          let cgImage = CGImageSourceCreateImageAtIndex(src, 0, nil) else {
        return ImageVisionResult(
            path: path, width: 0, height: 0,
            raw_observation_count: 0, line_count: 0, lines: [],
            error: "Failed to load image"
        )
    }

    let width = cgImage.width
    let height = cgImage.height

    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = false
    request.recognitionLanguages = ["en-US", "fr-FR"]
    request.minimumTextHeight = 0.004

    let handler = VNImageRequestHandler(cgImage: cgImage, options: [:])
    do {
        try handler.perform([request])
    } catch {
        return ImageVisionResult(
            path: path, width: width, height: height,
            raw_observation_count: 0, line_count: 0, lines: [],
            error: error.localizedDescription
        )
    }

    guard let observations = request.results else {
        return ImageVisionResult(
            path: path, width: width, height: height,
            raw_observation_count: 0, line_count: 0, lines: [],
            error: nil
        )
    }

    var rawBoxes: [RawBox] = []
    rawBoxes.reserveCapacity(observations.count)
    for obs in observations {
        guard let candidate = obs.topCandidates(1).first else { continue }
        let bb = obs.boundingBox
        // Vision uses bottom-left origin; convert to top-left normalized [0, 1]
        let ymin = max(0.0, min(1.0, 1.0 - (bb.origin.y + bb.size.height)))
        let ymax = max(0.0, min(1.0, 1.0 - bb.origin.y))
        let xmin = max(0.0, min(1.0, bb.origin.x))
        let xmax = max(0.0, min(1.0, bb.origin.x + bb.size.width))
        rawBoxes.append(RawBox(
            ymin: ymin, xmin: xmin, ymax: ymax, xmax: xmax,
            text: candidate.string, confidence: candidate.confidence
        ))
    }

    // Sort top-to-bottom by vertical midpoint, then left-to-right
    rawBoxes.sort { a, b in
        let ay = (a.ymin + a.ymax) * 0.5
        let by = (b.ymin + b.ymax) * 0.5
        if abs(ay - by) < 0.003 {
            return a.xmin < b.xmin
        }
        return ay < by
    }

    // Compute median box height for row clustering
    let heights = rawBoxes.map { $0.ymax - $0.ymin }.sorted()
    let medianH: Double = heights.isEmpty ? 0.02 : heights[heights.count / 2]
    let mergeThreshold = max(0.005, medianH * 0.55)

    // Cluster boxes that lie on the same printed text row
    var clusters: [[RawBox]] = []
    for box in rawBoxes {
        let midY = (box.ymin + box.ymax) * 0.5
        if let lastIdx = clusters.indices.last {
            let lastCluster = clusters[lastIdx]
            let clusterMidY = lastCluster.map { ($0.ymin + $0.ymax) * 0.5 }.reduce(0, +) / Double(lastCluster.count)
            if abs(midY - clusterMidY) <= mergeThreshold {
                clusters[lastIdx].append(box)
                continue
            }
        }
        clusters.append([box])
    }

    var lines: [ClusteredLine] = []
    lines.reserveCapacity(clusters.count)
    for (idx, cluster) in clusters.enumerated() {
        let sorted = cluster.sorted { $0.xmin < $1.xmin }
        let ymin = sorted.map { $0.ymin }.min() ?? 0.0
        let ymax = sorted.map { $0.ymax }.max() ?? 0.0
        let xmin = sorted.map { $0.xmin }.min() ?? 0.0
        let xmax = sorted.map { $0.xmax }.max() ?? 0.0
        let joinedText = sorted.map { $0.text }.joined(separator: " ")
        let avgConf = sorted.map { Double($0.confidence) }.reduce(0, +) / Double(sorted.count)
        lines.append(ClusteredLine(
            line_index: idx + 1,
            ymin: Int(round(ymin * 1000.0)),
            xmin: Int(round(xmin * 1000.0)),
            ymax: Int(round(ymax * 1000.0)),
            xmax: Int(round(xmax * 1000.0)),
            y_px_top: Int(round(ymin * Double(height))),
            y_px_bot: Int(round(ymax * Double(height))),
            text: joinedText,
            confidence: (avgConf * 1000.0).rounded() / 1000.0
        ))
    }

    return ImageVisionResult(
        path: path,
        width: width,
        height: height,
        raw_observation_count: rawBoxes.count,
        line_count: lines.count,
        lines: lines,
        error: nil
    )
}

let args = Array(CommandLine.arguments.dropFirst())
if args.isEmpty {
    fputs("Usage: vision_lines <image1> [image2 ...]\n", stderr)
    exit(1)
}

var results: [String: ImageVisionResult] = [:]
for arg in args {
    let key = URL(fileURLWithPath: arg).lastPathComponent
    results[key] = recognizeImage(at: arg)
}

let encoder = JSONEncoder()
encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
if let data = try? encoder.encode(results),
   let str = String(data: data, encoding: .utf8) {
    print(str)
} else {
    fputs("Failed to encode JSON\n", stderr)
    exit(1)
}

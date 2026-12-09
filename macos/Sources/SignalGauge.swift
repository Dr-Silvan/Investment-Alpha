import SwiftUI

/// One indicator's reading: -1 = 매도 쪽, 0 = 중립, +1 = 매수 쪽.
struct GaugeVote: Identifiable {
    let id = UUID()
    let name: String
    let detail: String
    let side: Int
}

/// 10단계 매도–매수 눈금자. 각 지표의 매수·매도·중립 개수로 위치를 정한다.
/// 화면 요약용 표시이며 검증된 매매 신호가 아니다(edge_lab 검증 대상 아님).
struct SignalGauge: View {
    let votes: [GaugeVote]

    static let scale: [Color] = [
        0x874C40, 0x9A5E4C, 0xAD735A, 0xBF8E6E, 0xC9AA84,
        0xB3AE86, 0x8FA27A, 0x6B8B67, 0x4F7455, 0x365D44,
    ].map { Color(hex: $0) }

    private var buy: Int { votes.filter { $0.side > 0 }.count }
    private var sell: Int { votes.filter { $0.side < 0 }.count }
    private var neutral: Int { votes.filter { $0.side == 0 }.count }
    /// -1(모두 매도) … +1(모두 매수)
    private var score: Double { votes.isEmpty ? 0 : Double(buy - sell) / Double(votes.count) }
    /// 0 … 9
    var step: Int { min(9, max(0, Int(((score + 1) / 2 * 10).rounded(.down)))) }

    private var verdict: String {
        switch step {
        case 0...1: return "강한 매도"
        case 2...3: return "매도"
        case 4...5: return "중립"
        case 6...7: return "매수"
        default: return "강한 매수"
        }
    }
    private var tone: Color { step <= 3 ? Desk.red : step >= 6 ? Desk.green : Desk.yellow }
    private var lean: String {
        if buy == sell { return "매수·매도 지표가 균형" }
        return buy > sell ? "매수 쪽으로 기울어짐 · 매수 \(buy - sell)개 우세" : "매도 쪽으로 기울어짐 · 매도 \(sell - buy)개 우세"
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            if votes.isEmpty {
                Text("판단할 지표 자료가 없습니다").font(.title3).foregroundStyle(Desk.yellow)
            } else {
                HStack(alignment: .firstTextBaseline) {
                    Text(verdict).font(.system(size: 30, weight: .bold, design: .serif)).foregroundStyle(tone)
                    Spacer()
                    Text("\(step + 1) / 10 단계").font(.system(size: 15, weight: .semibold, design: .monospaced)).foregroundStyle(Desk.ink)
                }
                ruler
                tally
                Divider()
                LazyVGrid(columns: [GridItem(.flexible(), spacing: 12), GridItem(.flexible(), spacing: 12)], alignment: .leading, spacing: 10) {
                    ForEach(votes) { row($0) }
                }
            }
        }
        .padding(18).background(Desk.ink.opacity(0.055)).cornerRadius(12)
    }

    private var ruler: some View {
        VStack(spacing: 6) {
            GeometryReader { g in
                let gap: CGFloat = 4
                let width = (g.size.width - gap * 9) / 10
                let center = CGFloat(step) * (width + gap) + width / 2
                VStack(spacing: 4) {
                    DownTriangle().fill(Desk.ink).frame(width: 18, height: 13)
                        .position(x: center, y: 6.5)
                        .frame(height: 13)
                    HStack(spacing: gap) {
                        ForEach(0..<10, id: \.self) { i in
                            RoundedRectangle(cornerRadius: 4)
                                .fill(Self.scale[i].opacity(i == step ? 1 : 0.38))
                                .overlay(RoundedRectangle(cornerRadius: 4).stroke(Desk.ink, lineWidth: i == step ? 2 : 0))
                                .frame(height: 22)
                        }
                    }
                }
                .animation(.easeOut(duration: 0.35), value: step)
            }
            .frame(height: 39)
            HStack {
                Text("매도").foregroundStyle(Desk.red)
                Spacer()
                Text("중립").foregroundStyle(Desk.yellow)
                Spacer()
                Text("매수").foregroundStyle(Desk.green)
            }
            .font(.system(size: 14, weight: .semibold))
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("종합 판단 \(verdict), 10단계 중 \(step + 1)단계")
    }

    private var tally: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 0) {
                count("매도", sell, Desk.red)
                count("중립", neutral, Desk.yellow)
                count("매수", buy, Desk.green)
            }
            GeometryReader { g in
                let total = CGFloat(max(votes.count, 1))
                HStack(spacing: 2) {
                    if sell > 0 { Rectangle().fill(Desk.red).frame(width: g.size.width * CGFloat(sell) / total) }
                    if neutral > 0 { Rectangle().fill(Desk.line).frame(width: g.size.width * CGFloat(neutral) / total) }
                    if buy > 0 { Rectangle().fill(Desk.green) }
                }
            }
            .frame(height: 8).clipShape(Capsule())
            Text(lean).font(.system(size: 15, weight: .semibold)).foregroundStyle(tone)
        }
        .padding(14).background(Desk.sheet.opacity(0.7)).cornerRadius(10)
    }

    private func count(_ title: String, _ value: Int, _ color: Color) -> some View {
        VStack(spacing: 4) {
            Text(title).font(.system(size: 14, weight: .medium)).foregroundStyle(Desk.ink)
            Text("\(value)").font(.system(size: 24, weight: .bold, design: .monospaced)).foregroundStyle(color)
        }
        .frame(maxWidth: .infinity)
    }

    private func row(_ v: GaugeVote) -> some View {
        let color = v.side > 0 ? Desk.green : v.side < 0 ? Desk.red : Desk.yellow
        return HStack(spacing: 10) {
            VStack(alignment: .leading, spacing: 3) {
                Text(v.name).font(.system(size: 14, weight: .semibold))
                Text(v.detail).font(.system(size: 13)).lineLimit(1)
            }
            Spacer(minLength: 6)
            Text(v.side > 0 ? "매수" : v.side < 0 ? "매도" : "중립")
                .font(.system(size: 13, weight: .bold)).foregroundStyle(color)
                .padding(.horizontal, 10).padding(.vertical, 5)
                .background(color.opacity(0.14)).clipShape(Capsule())
        }
        .foregroundStyle(Desk.ink)
        .padding(.horizontal, 12).padding(.vertical, 9)
        .background(Desk.sheet.opacity(0.55)).cornerRadius(8)
    }
}

struct DownTriangle: Shape {
    func path(in r: CGRect) -> Path {
        var p = Path()
        p.move(to: CGPoint(x: r.minX, y: r.minY))
        p.addLine(to: CGPoint(x: r.maxX, y: r.minY))
        p.addLine(to: CGPoint(x: r.midX, y: r.maxY))
        p.closeSubpath()
        return p
    }
}

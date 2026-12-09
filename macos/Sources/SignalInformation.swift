import SwiftUI
import AppKit

// One presentation owner for the whole button row: adjacent buttons remain reachable.
// applicationDefined avoids the modal mouse handling of SwiftUI's default popover.
// It also lets us provide a short bridge between the trigger and interactive content.
struct SignalInfoAnchor: NSViewRepresentable {
    @ObservedObject var presentation: SignalInfoPresentation
    var preferredEdge: NSRectEdge = .maxX
    let content: AnyView
    func makeCoordinator() -> Coordinator { Coordinator(presentation) }
    func makeNSView(context: Context) -> NSView { NSView() }
    func updateNSView(_ view: NSView, context: Context) {
        context.coordinator.update(view, content: content, edge: preferredEdge)
    }
    static func dismantleNSView(_ view: NSView, coordinator: Coordinator) { coordinator.dispose() }
    final class Coordinator: NSObject, NSPopoverDelegate {
        static weak var active: Coordinator?
        let presentation: SignalInfoPresentation
        let popover = NSPopover()
        let host = NSHostingController(rootView: AnyView(EmptyView()))
        weak var anchor: NSView?
        var monitor: Any?
        var hasContent = false
        init(_ presentation: SignalInfoPresentation) {
            self.presentation = presentation
            super.init()
            popover.behavior = .applicationDefined
            popover.animates = false
            popover.contentViewController = host
            popover.delegate = self
        }
        func update(_ view: NSView, content: AnyView, edge: NSRectEdge) {
            anchor = view
            guard presentation.target != nil else {
                popover.close(); removeMonitor(); releaseContent(); return
            }
            let available = max(240, (view.window?.screen?.visibleFrame.height ?? 800) - 90)
            if presentation.availableHeight != available {
                DispatchQueue.main.async { self.presentation.availableHeight = available }
            }
            hasContent = true
            host.rootView = content
            popover.contentSize = host.view.fittingSize
            guard !popover.isShown, view.window != nil else { return }
            if let other = Self.active, other !== self {
                other.popover.close()
                DispatchQueue.main.async { other.presentation.close() }
            }
            Self.active = self
            // Both panels start beside the right edge of the company button.
            // AppKit flips to the left and moves vertically to stay on screen.
            popover.show(relativeTo: view.bounds, of: view, preferredEdge: edge)
            monitor = NSEvent.addLocalMonitorForEvents(matching: [.leftMouseDown, .rightMouseDown, .keyDown, .scrollWheel]) { [weak self] event in
                guard let self else { return event }
                let inContent = event.window === self.host.view.window
                let inAnchor = event.window === self.anchor?.window && (self.anchor.map {
                    $0.bounds.contains($0.convert(event.locationInWindow, from: nil))
                } ?? false)
                if (event.type == .keyDown && event.keyCode == 53) || (!inContent && !inAnchor && event.type != .keyDown) {
                    self.presentation.close()
                    self.popover.close()
                }
                return event
            }
        }
        func removeMonitor() { if let monitor { NSEvent.removeMonitor(monitor); self.monitor = nil } }
        func releaseContent() {
            guard hasContent else { return }
            host.rootView = AnyView(EmptyView())
            hasContent = false
        }
        func popoverDidClose(_ notification: Notification) { removeMonitor(); releaseContent() }
        func dispose() { popover.close(); removeMonitor() }
        deinit { removeMonitor() }
    }
}

struct SignalInformationButtons: View {
    let symbol: String
    var session = ""
    var label: String? = nil
    var strategy: String? = nil
    var summary: PerformanceSummary? = nil
    var company: CompanyItem? = nil
    var openPerformance: () -> Void = {}
    @StateObject private var presentation = SignalInfoPresentation()
    @State private var contentHeight:CGFloat = 640
    func configure() {
        if let summary {
            PerformanceSelection.shared.configure(summary, symbol: symbol, session: session,
                kind: label == "매수 후보" ? "매수" : "의심", strategy: strategy)
        }
    }
    var body: some View {
        HStack(spacing: 10) {
            if let label {
                Button { presentation.click(.performance) } label: {
                    HStack(spacing:10) {
                        Text(symbol).font(.system(size:23,weight:.bold,design:.monospaced))
                        Text(label).font(.system(size:12,weight:.semibold)).padding(6).background(Desk.ink.opacity(0.06))
                    }
                }.buttonStyle(.plain)
                .accessibilityLabel(symbol + " " + label + " 전략 성과")
                .onHover { presentation.hover(.performance, inside:$0) }
            }
            Button { presentation.click(.company) } label: {
                Label("기업 정보",systemImage:"info.circle").font(.system(size:12,weight:.medium))
                    .padding(6).background(Desk.green.opacity(0.08),in:RoundedRectangle(cornerRadius:5))
            }.buttonStyle(.plain).foregroundStyle(Desk.green)
                .accessibilityLabel(symbol + " 기업 정보 상세 보기")
                .onHover { presentation.hover(.company, inside:$0) }
        }
        .background(SignalInfoAnchor(presentation:presentation,content:AnyView(popup)))
        .onChange(of:presentation.target) { _, target in
            if target == .performance { configure() }
        }
        .onDisappear { presentation.close() }
    }
    var popup: some View {
        VStack(alignment:.leading,spacing:0) {
            HStack {
                Text(presentation.target == .company ? "기업 정보 · 최신 검토 자료" : "전략 성과").font(.caption).foregroundStyle(Desk.muted)
                Spacer()
                Button { presentation.close() } label: { Image(systemName:"xmark") }.buttonStyle(.plain).accessibilityLabel("닫기")
            }.padding(12)
            ScrollView {
                VStack(alignment:.leading,spacing:0) {
                if presentation.target == .company {
                    CompanySignalContent(symbol:symbol,company:company,detailed:presentation.pinned)
                    if !presentation.pinned {
                        Button("기업 정보 자세히 보기 ↗") { presentation.click(.company) }.padding(.bottom,16)
                    }
                } else if let summary {
                    PerformancePanel(summary:summary,symbol:symbol,compact:true,open:{presentation.close();openPerformance()})
                } else { Text("전략 성과 자료가 아직 없습니다.").padding(24) }
                }.frame(maxWidth:.infinity,alignment:.leading)
                    .fixedSize(horizontal:false,vertical:true)
                    .background(GeometryReader { proxy in Color.clear.preference(key:SignalInfoHeight.self,value:proxy.size.height) })
            }.frame(height:min(contentHeight,presentation.availableHeight))
                .onPreferenceChange(SignalInfoHeight.self) { height in
                    if height > 0 && abs(contentHeight-height)>1 { contentHeight=height }
                }
        }.frame(width:presentation.target == .company ? 440:510)
            .background(Desk.sheet).foregroundStyle(Desk.ink)
            .onHover { if $0 { presentation.enterContent() } else { presentation.leave() } }
    }
}

struct CompanySignalContent: View {
    let symbol:String
    let company:CompanyItem?
    let detailed:Bool
    @ViewBuilder func section(_ title:String,_ value:String?) -> some View {
        if let value, !value.isEmpty {
            VStack(alignment:.leading,spacing:5) { Text(title).font(.headline);Text(value).font(.body).lineSpacing(3) }
        }
    }
    var body:some View {
        VStack(alignment:.leading,spacing:15) {
            Text(symbol + " · " + (company?.profile.company_name ?? "기업 정보 미등록")).font(.title3.bold())
            if let c=company {
                Text("검토일 \(c.profile.reviewed_on ?? "미등록") · 신호 발생 당시 자료와는 별개입니다.").font(.caption).foregroundStyle(Desk.muted)
                if !c.badges.isEmpty {Text(c.badges.joined(separator:"\n")).font(.callout).foregroundStyle(c.imminent ? Desk.red:Desk.yellow)}
                section("무엇으로 돈을 버는가",c.profile.business_summary)
                section("성장 동력",detailed ? c.profile.growth_drivers?.joined(separator:"\n") : c.profile.growth_drivers?.first)
                section("주요 위험",detailed ? c.profile.risk_factors?.joined(separator:"\n") : c.profile.risk_factors?.first)
                section("다음 실적 발표",(c.earnings.next_date ?? "미확인") + " · " + (c.earnings.status == "confirmed" ? "회사 확정":"예상/미확인") + " (미국 현지 날짜)")
                if detailed {
                    section("검토 관점",c.profile.investment_thesis)
                    section("경제 환경과의 연결",c.profile.macro_drivers?.joined(separator:"\n"))
                    section("경쟁력과 한계",c.profile.economic_moat)
                    section("다음 점검 질문",c.profile.review_questions?.joined(separator:"\n"))
                    section("최근 검토 내용",c.profile.change_summary)
                    section("내 메모",c.note)
                    Text("재무 검토 \(c.profile.financial_reviewed_on ?? "미등록") · 반영 실적 \(c.profile.last_earnings_reviewed_on ?? "미등록")").font(.caption)
                    section("일정 확인",(c.earnings.checked_on ?? "미확인") + " · " + (c.earnings.source ?? "출처 미등록"))
                    ForEach(Array((c.profile.sources ?? []).enumerated()),id:\.offset) { _,source in
                        if let raw=source.url,let url=URL(string:raw),["https","http"].contains(url.scheme ?? "") {Link(source.title,destination:url).font(.caption)}
                    }
                }
                if c.profile.verification != "reviewed" {Text("기업 설명이 아직 검증되지 않았습니다. IV에서 검토 JSON을 불러오세요.").font(.caption).foregroundStyle(Desk.muted)}
            } else {
                Text("이 종목의 기업 정보가 아직 등록되지 않았습니다. IV · 기업 정보에서 이 종목이 포함된 검토 JSON을 불러오세요.")
            }
        }.padding(20).frame(maxWidth:.infinity,alignment:.leading).textSelection(.enabled)
    }
}

private struct SignalInfoHeight:PreferenceKey {
    static var defaultValue:CGFloat = 0
    static func reduce(value:inout CGFloat,nextValue:()->CGFloat) { value=max(value,nextValue()) }
}

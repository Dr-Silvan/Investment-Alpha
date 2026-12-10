import SwiftUI
import AppKit
import WebKit

extension Notification.Name {
    /// Posted by the analysis page's '진입 결정' button; object = JSON text for the Trade planner prefill.
    static let planTrade=Notification.Name("PulseDesk.planTrade")
}

@MainActor final class LedgerHost:ObservableObject {
    @Published var url:URL?
    /// Trade planner prefill (JSON) waiting to be handed to the ledger page.
    @Published var prefill:String?
    @Published var error=""
    private var process:Process?
    private var timer:Timer?
    private var ready:URL?
    func start() {
        guard process==nil else{return}
        let base=FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/PulseDesk")
        let receipt=base.appendingPathComponent("ledger-\(UUID().uuidString).json")
        let p=Process();p.executableURL=base.appendingPathComponent("investment/.venv/bin/python")
        p.arguments=["-B",base.appendingPathComponent("investment/mac_host.py").path,receipt.path,String(ProcessInfo.processInfo.processIdentifier)]
        p.standardOutput=FileHandle.nullDevice;p.standardError=FileHandle.nullDevice
        do {try p.run();process=p;ready=receipt} catch {self.error="투자 장부를 시작하지 못했습니다. \(error.localizedDescription)";return}
        var attempts=0
        timer=Timer.scheduledTimer(withTimeInterval:0.3,repeats:true){[weak self] t in
            Task {@MainActor in
                guard let self else {t.invalidate();return};attempts+=1
                if let bytes=try? Data(contentsOf:receipt),let value=try? JSONDecoder().decode([String:String].self,from:bytes),let text=value["url"],let url=URL(string:text) {
                    self.url=url;t.invalidate();try? FileManager.default.removeItem(at:receipt)
                } else if !p.isRunning || attempts>100 {
                    self.error="투자 장부 연결에 실패했습니다. 저장된 기록은 유지됩니다.";t.invalidate()
                }
            }
        }
    }
}

struct LedgerWeb:NSViewRepresentable {
    let url:URL
    var prefill:String?=nil
    func makeCoordinator()->Coordinator {Coordinator()}
    func makeNSView(context:Context)->WKWebView {
        let config=WKWebViewConfiguration();config.websiteDataStore = .nonPersistent()
        let view=WKWebView(frame:.zero,configuration:config)
        view.navigationDelegate=context.coordinator;view.uiDelegate=context.coordinator
        view.load(URLRequest(url:url));return view
    }
    func updateNSView(_ view:WKWebView,context:Context) {
        guard let prefill,prefill != context.coordinator.sent else {return}
        context.coordinator.sent=prefill;context.coordinator.pending=prefill
        if !view.isLoading {context.coordinator.deliver(view)}
    }
    final class Coordinator:NSObject,WKNavigationDelegate,WKUIDelegate {
        var sent:String?;var pending:String?
        /// Hand the prefill to the page: kept in window.__pulsePending until the planner module is installed.
        func deliver(_ view:WKWebView) {
            guard let json=pending else {return}
            pending=nil
            view.evaluateJavaScript("window.__pulsePending=\(json);if(window.PulseDeskPlan)window.PulseDeskPlan(window.__pulsePending);",completionHandler:nil)
        }
        func webView(_ webView:WKWebView,didFinish navigation:WKNavigation!) {deliver(webView)}
        func webView(_ webView:WKWebView,decidePolicyFor action:WKNavigationAction,decisionHandler:@escaping(WKNavigationActionPolicy)->Void) {
            guard let url=action.request.url else{decisionHandler(.cancel);return}
            if url.host=="127.0.0.1" {decisionHandler(.allow)}
            else {if action.navigationType == .linkActivated && ["https","http"].contains(url.scheme ?? ""){NSWorkspace.shared.open(url)};decisionHandler(.cancel)}
        }
        func webView(_ webView:WKWebView,runJavaScriptConfirmPanelWithMessage message:String,initiatedByFrame frame:WKFrameInfo,completionHandler:@escaping(Bool)->Void) {
            let alert=NSAlert();alert.messageText="투자 장부";alert.informativeText=message;alert.addButton(withTitle:"확인");alert.addButton(withTitle:"취소");completionHandler(alert.runModal() == .alertFirstButtonReturn)
        }
        func webView(_ webView:WKWebView,runJavaScriptAlertPanelWithMessage message:String,initiatedByFrame frame:WKFrameInfo,completionHandler:@escaping()->Void) {
            let alert=NSAlert();alert.messageText="투자 장부";alert.informativeText=message;alert.runModal();completionHandler()
        }
        func webView(_ webView:WKWebView,runJavaScriptTextInputPanelWithPrompt prompt:String,defaultText:String?,initiatedByFrame frame:WKFrameInfo,completionHandler:@escaping(String?)->Void) {
            let alert=NSAlert()
            alert.messageText=prompt
            let input=NSTextField(string:defaultText ?? "")
            input.frame=NSRect(x:0,y:0,width:300,height:24)
            alert.accessoryView=input
            alert.addButton(withTitle:"저장")
            alert.addButton(withTitle:"취소")
            completionHandler(alert.runModal() == .alertFirstButtonReturn ? input.stringValue:nil)
        }
    }
}

struct InvestmentLedger:View {
    @ObservedObject var host:LedgerHost
    var body:some View {
        VStack(spacing:0){
            HStack {Text("II / INVESTMENT LEDGER   투자 장부").font(.system(size:13,weight:.semibold,design:.serif));Spacer();Text("계획 · 보유 · 복기  /  실제 주문 기능 없음").font(.system(size:11)).foregroundStyle(Desk.muted)}.padding(14).background(Desk.sheet)
            if let url=host.url {LedgerWeb(url:url,prefill:host.prefill)}
            else {VStack(spacing:16){if host.error.isEmpty {ProgressView();Text("투자 장부를 펼치는 중…")} else {Text(host.error).foregroundStyle(Desk.red)}}.frame(maxWidth:.infinity,maxHeight:.infinity).background(Desk.paper)}
        }.clipShape(RoundedRectangle(cornerRadius:8)).padding(.horizontal,22).padding(.bottom,18).onAppear{host.start()}
    }
}

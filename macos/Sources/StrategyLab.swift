import SwiftUI
import AppKit

struct LabStatus: Decodable {
    var status:String
    var progress:Double?
    var completed:Int?
    var total:Int?
    var message:String?
    var eta_seconds:Double?
    var active_seconds:Double?
}
@MainActor final class StrategyLabModel:ObservableObject {
    @Published var state=LabStatus(status:"idle")
    @Published var error=""
    @Published var busy=false
    let package:URL
    let output:URL
    let python:String
    init() {
        let env=ProcessInfo.processInfo.environment
        package=env["PULSE_LAB_PACKAGE"].map{URL(fileURLWithPath:$0)} ?? Bundle.main.resourceURL!.appendingPathComponent("StatModelLabV2")
        output=env["PULSE_LAB_OUTPUT"].map{URL(fileURLWithPath:$0)} ?? FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/PulseDesk/research/stat-model-v2")
        python=env["PULSE_LAB_PYTHON"] ?? FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/PulseDesk/engine/.venv/bin/python").path
    }
    func command(_ action:String) {
        guard !busy else{return};busy=true
        let script=package.appendingPathComponent("lab.py").path, target=output.path, executable=python
        Task {
            let result=await Task.detached(priority:.utility) { () -> (Data,String) in
                let process=Process(),pipe=Pipe();process.executableURL=URL(fileURLWithPath:executable)
                process.arguments=["-B",script,action,"--output",target];process.standardOutput=pipe;process.standardError=pipe
                do {try process.run();let data=pipe.fileHandleForReading.readDataToEndOfFile();process.waitUntilExit();return (data,process.terminationStatus==0 ? "":String(data:data,encoding:.utf8) ?? "실행 오류")}
                catch{return (Data(),error.localizedDescription)}
            }.value
            busy=false
            if !result.1.isEmpty {error=result.1;return}
            error=""
            if action=="status",let s=try? JSONDecoder().decode(LabStatus.self,from:result.0){state=s}
            else if action=="pause"{state.status="pausing";state.message="현재 종목 저장 후 일시정지합니다."}
            else if action=="start"{state.status="running";state.message="실행 준비 중"}
        }
    }
    var running:Bool {state.status=="running" || state.status=="pausing"}
    var label:String {
        switch state.status {
        case "running":return "연구 실행 중"
        case "pausing":return "저장 후 일시정지"
        case "paused":return "일시정지됨"
        case "interrupted":return "중단됨 · 이어서 실행 가능"
        case "completed":return "보고서 완성"
        case "error":return "확인 필요 · 완료 기록 보존됨"
        default:return "실행 준비"
        }
    }
    var eta:String {
        guard running,let n=state.eta_seconds,n.isFinite else{return running ? "예상 시간 계산 중":"—"}
        return n<60 ? "약 1분 이내":n<3600 ? "약 \(Int(ceil(n/60)))분":"약 \(Int(ceil(n/3600)))시간"
    }
}
struct StrategyLabView:View {
    @StateObject private var model=StrategyLabModel()
    private let timer=Timer.publish(every:2,on:.main,in:.common).autoconnect()
    private let candidates=[("2","분리된 확률 모델","상승 기회 · 하락 위험"),("10","당시 정보","전략 · 시장 · 가격 · 변동성 · 거래량 · RSI"),("6","시간순 검증","2021~2026 · 결과 기간 겹침 제거"),("±5%","예측 대상","두 사건은 동시에 발생할 수 있음"),("128","개발 종목","관심23 · 예약65 학습 제외"),("↗","비교 기준","기존 모델 · 위험 · 변동성 유사 대조")]


    var body:some View {
        ScrollView {
            VStack(alignment:.leading,spacing:22) {
                HStack {
                    VStack(alignment:.leading,spacing:6){Text("III / STRATEGY LAB").font(.system(size:12,design:.monospaced)).tracking(2);Text("기회·위험 모델 연구 · Version 2").font(.system(size:28,design:.serif))}
                    Spacer();Image(systemName:"chart.xyaxis.line").font(.system(size:32)).foregroundStyle(Desk.green)
                }
                Text("+5% 상승 기회와 −5% 하락 위험을 각각 예측하고 기존 모델과 비교합니다. 과거 학습 → 다음 연도 검증 · 실제 알림 미반영").foregroundStyle(Desk.muted)
                VStack(alignment:.leading,spacing:14) {
                    HStack{Text(model.label).font(.headline);Spacer();Text(String(format:"%.1f%%",model.state.progress ?? 0)).font(.system(size:25,weight:.semibold,design:.monospaced))}
                    ProgressView(value:min(100,max(0,model.state.progress ?? 0)),total:100).tint(Desk.green)
                    HStack{Text("진행 단계 \(model.state.completed ?? 0) / \((model.state.total ?? 0)>0 ? model.state.total! : 134)");Spacer();Text("예상 남은 시간  \(model.eta)")}.font(.system(size:13,design:.monospaced))
                    Text(model.state.message ?? "첫 실행을 시작하세요. 완료된 종목은 자동 저장됩니다.").font(.system(size:13))
                    HStack(spacing:14) {
                        Button(model.state.status=="idle" ? "기회·위험 모델 학습·검증 실행":"이어서 실행") {model.command("start")}.buttonStyle(.borderedProminent).disabled(model.running || model.busy || model.state.status=="completed")
                        Button("일시정지") {model.command("pause")}.disabled(!model.running || model.state.status=="pausing" || model.busy)
                        Spacer()
                        Button("보고서 열기") {NSWorkspace.shared.open(model.output.appendingPathComponent("REPORT.md"))}.disabled(model.state.status != "completed")
                        Button("보고서 폴더") {NSWorkspace.shared.open(model.output)}
                    }
                }.padding(22).background(Desk.sheet).overlay(RoundedRectangle(cornerRadius:10).stroke(Desk.line)).clipShape(RoundedRectangle(cornerRadius:10))
                if !model.error.isEmpty {Text(model.error).foregroundStyle(Desk.red).textSelection(.enabled)}
                StageReportControls()
                LazyVGrid(columns:[GridItem(.flexible()),GridItem(.flexible())],spacing:12) {
                    ForEach(candidates,id:\.0) {item in
                        HStack(alignment:.top,spacing:14){Text(item.0).font(.system(size:17,weight:.bold,design:.monospaced)).foregroundStyle(Desk.green).frame(width:34)
                        VStack(alignment:.leading,spacing:5){Text(item.1).font(.headline)
                        Text(item.2).font(.system(size:12)).foregroundStyle(Desk.muted)}
                        Spacer()}.padding(16).frame(maxWidth:.infinity,alignment:.leading).background(Desk.sheet.opacity(0.6)).cornerRadius(8)
                    }
                }
                DisclosureGroup("실험 기준 · 저장과 해석") {
                    VStack(alignment:.leading,spacing:10) {
                        Text("봉인된 v1 모델의 동일 입력을 사용합니다. 새 신호를 만들거나 운영 알림을 변경하지 않습니다.")
                        Text("Discount/Swing20일 · Laser21일 +5% 및 −5% 도달 여부. 미체결·미완료·도달 순서 불확실 사례는 학습 제외.")
                        Text("학습 기간에만 표준화와 선별 기준을 정하고 다음 연도를 평가합니다. 미래 결과가 학습 기간을 침범하는 거래는 제거합니다.")
                        Text("개발 과거 자료는 이미 검토된 자료이므로 독립적인 미래 검증이 아닙니다. 보고서 확률은 운영 예측으로 사용하지 않습니다.")
                        Text("완료 종목/연도별 저장·재개 지원. 일시정지는 현재 단계 완료 후 적용합니다. 128개 자료 준비 + 6개 연도 검증으로 진행률을 표시합니다.")
                        Text("두 확률·손익·하락 위험·연도·전략·시장별 비교를 저장합니다. 하락 확률 중앙값 이하는 절대적으로 안전하다는 뜻이 아닙니다.")
                        Button("이전 통계 모델 v1 보고서") { NSWorkspace.shared.open(FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/PulseDesk/research/stat-model-v1/REPORT.md")) }
                        Button("이전 예약 검증 보고서") { NSWorkspace.shared.open(FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/PulseDesk/research/validation-v1/REPORT.md")) }
                        Text(model.output.path).font(.system(size:11,design:.monospaced)).textSelection(.enabled)
                    }.font(.system(size:13)).padding(.top,10)
                }
            }.padding(30).frame(maxWidth:1100).frame(maxWidth:.infinity)
        }.background(Desk.parchment).foregroundStyle(Desk.ink).cornerRadius(12).padding(.horizontal,22).padding(.bottom,18)
        .onAppear{model.command("status")}.onReceive(timer){_ in model.command("status")}
    }
}

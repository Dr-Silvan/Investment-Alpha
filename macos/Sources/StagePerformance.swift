import SwiftUI
import AppKit

private struct StageSample:Decodable {
    let stage:Int;let config_hash:String;let policy:String;let record:PerformanceRecord
    enum CodingKeys:String,CodingKey {case stage,config_hash,policy}
    init(from decoder:Decoder)throws {
        let c=try decoder.container(keyedBy:CodingKeys.self)
        stage=try c.decode(Int.self,forKey:.stage);config_hash=try c.decode(String.self,forKey:.config_hash);policy=try c.decode(String.self,forKey:.policy)
        record=try PerformanceRecord(from:decoder)
    }
}
private struct StageRuleset:Decodable {let id:String}
private struct StageReport:Decodable {
    let ruleset:StageRuleset
    let version:String;let generated:String;let note:String;let coverage:String;let records:[StageSample];let errors:[String:String]
}
@MainActor final class StageReportJob:ObservableObject {
    static let shared=StageReportJob()
    @Published var running=false
    @Published var message=""
    static var output:URL {FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/PulseDesk/research/stage-performance")}
    func start() {
        guard !running else{return};running=true;message="Stage별 과거 사례 계산 중…"
        let runtime=FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/PulseDesk/engine")
        guard let script=Bundle.main.url(forResource:"stage_report",withExtension:"py") else {running=false;message="보고서 실행 파일이 없습니다.";return}
        let output=Self.output
        Task {
            let result=await Task.detached(priority:.utility) { ()->String in
                let p=Process(),pipe=Pipe();p.executableURL=runtime.appendingPathComponent(".venv/bin/python")
                p.arguments=["-B",script.path,runtime.path,output.path];p.standardOutput=pipe;p.standardError=pipe
                do {try p.run();let data=pipe.fileHandleForReading.readDataToEndOfFile();p.waitUntilExit();return (p.terminationStatus==0 ? "":"작성 실패 · ")+(String(data:data,encoding:.utf8) ?? "결과 없음")}
                catch{return error.localizedDescription}
            }.value
            message=result;running=false
        }
    }
}
struct StageReportControls:View {
    @ObservedObject private var job=StageReportJob.shared
    var body:some View {
        VStack(alignment:.leading,spacing:10) {
            Text("현재 Stage별 전략 성과").font(.headline)
            Text("원본 감지 기록과 같은 전략·Stage의 과거 사례를 계산합니다. 작성할 때마다 현재 Stage 규칙으로 다시 계산하며 이전 보고서는 보존합니다.").font(.callout)
            HStack {
                Button(job.running ? "보고서 작성 중…":"보고서 작성") {job.start()}.disabled(job.running)
                Button("Stage 보고서 열기") {NSWorkspace.shared.open(StageReportJob.output.appendingPathComponent("REPORT.md"))}.disabled(!FileManager.default.fileExists(atPath:StageReportJob.output.appendingPathComponent("REPORT.md").path))
                if job.running {ProgressView().controlSize(.small)}
            }
            if !job.message.isEmpty {Text(job.message).font(.caption).textSelection(.enabled)}
        }.padding(18).frame(maxWidth:.infinity,alignment:.leading).background(Desk.sheet).cornerRadius(10)
    }
}
struct StageInformationButtons:View {
    let symbol:String;let session:String;let strategy:String;let stage:Int;let configHash:String;let ruleset:String;let company:CompanyItem?
    @StateObject private var presentation=SignalInfoPresentation()
    var body:some View {
        HStack(spacing:8) {
            Button {presentation.click(.company)} label:{Label("기업 정보",systemImage:"info.circle")}
                .onHover{presentation.hover(.company,inside:$0)}
            Button {presentation.click(.performance)} label:{Label("전략 성과",systemImage:"chart.bar")}
                .onHover{presentation.hover(.performance,inside:$0)}
        }.font(.system(size:12,weight:.medium)).buttonStyle(.borderless).foregroundStyle(Desk.green)
            .background(SignalInfoAnchor(presentation:presentation,preferredEdge:.minY,content:AnyView(popup)))
            .onDisappear{presentation.close()}
    }
    var popup:some View {
        VStack(alignment:.leading,spacing:0) {
            HStack {Text(presentation.target == .company ? "기업 정보":"전략 성과 · Stage \(stage)").font(.headline);Spacer();Button {presentation.close()} label:{Image(systemName:"xmark")}.buttonStyle(.plain).accessibilityLabel("닫기")}.padding(14)
            ScrollView {
                if presentation.target == .company {CompanySignalContent(symbol:symbol,company:company,detailed:presentation.pinned)}
                else {StagePerformancePanel(symbol:symbol,session:session,strategy:strategy,stage:stage,configHash:configHash,ruleset:ruleset)}
            }.frame(maxHeight:min(650,presentation.availableHeight-50)).fixedSize(horizontal:false,vertical:true)
        }.frame(width:510).background(Desk.sheet).foregroundStyle(Desk.ink)
            .onHover{if $0 {presentation.enterContent()} else {presentation.leave()}}
    }
}
private struct StagePerformancePanel:View {
    let symbol:String;let session:String;let strategy:String;let stage:Int;let configHash:String;let ruleset:String
    @State private var report:StageReport?
    @State private var error=""
    @State private var days=10
    @ObservedObject private var job=StageReportJob.shared
    var rows:[PerformanceRecord] {
        (report?.records ?? []).filter{$0.stage==stage && $0.config_hash==configHash && $0.record.strategy==strategy && $0.record.days==days && $0.record.session<session}.map{sample in
            let r=sample.record
            // Never expose an outcome unavailable on the displayed analysis date.
            if let exit=r.exitDate,exit<=session {return r}
            return PerformanceRecord(id:r.id,ticker:r.ticker,session:r.session,strategy:r.strategy,layer:r.layer,kind:r.kind,cohort:r.cohort,
                rule:r.rule,days:r.days,status:"pending",features:r.features,returnValue:nil,maxGain:nil,maxLoss:nil,excess:nil,provenance:r.provenance,
                entryDate:r.entryDate,entryPrice:r.entryPrice,exitDate:nil,entryMethod:r.entryMethod,reason:r.reason,episodeEnd:r.episodeEnd)
        }
    }
    var body:some View {
        let summary=PerformanceSummary(asof:session,activated:"",note:"",records:rows)
        let cards=PerformancePanel(summary:summary,symbol:symbol,compact:true)
        VStack(alignment:.leading,spacing:14) {
            Text("\(strategy) · 현재 Stage \(stage)").font(.title3.bold())
            Text("\(session)까지 결과가 확인된 동일 전략·동일 Stage 사례").font(.caption).foregroundStyle(Desk.muted)
            Picker("평가 기간",selection:$days) {ForEach([2,10,20,21],id:\.self){Text("\($0)거래일").tag($0)}}.pickerStyle(.segmented)
            cards.comparisonCard("이 종목 · \(symbol)",PerformanceStats(rows:rows.filter{$0.ticker==symbol}))
            cards.comparisonCard("전체 종목 · \(Set(rows.map(\.ticker)).count)종목",PerformanceStats(rows:rows))
            Text("평가 대기 \(rows.filter{$0.status != "complete"}.count)건 · 다른 Stage 성과는 포함하지 않습니다.").font(.caption)
            if let report {
                Text(report.note).font(.caption).foregroundStyle(Desk.muted)
                DisclosureGroup("집계 범위") {Text(report.coverage+"\n작성: "+report.generated+" · 제외/오류 \(report.errors.count)종목").font(.caption)}
            } else {Text(error.isEmpty ? "성과 보고서를 읽는 중…":error).font(.callout).foregroundStyle(Desk.yellow)}
            Text("III · 전략 연구의 ‘보고서 작성’으로 갱신합니다.").font(.caption)
        }.padding(16).task(id:job.running) {
            guard !job.running else{return}
            let url=StageReportJob.output.appendingPathComponent("stage-performance.json")
            let data=await Task.detached(priority:.utility){try? Data(contentsOf:url)}.value
            if let data,let loaded=try? JSONDecoder().decode(StageReport.self,from:data),loaded.version=="stage-performance-v1" {
                if loaded.ruleset.id==ruleset {report=loaded;error=""}
                else {report=nil;error="Stage 규칙이 변경되었습니다. 현재 규칙으로 보고서를 다시 작성해 주세요."}
            }
            else {report=nil;error="Stage별 성과 보고서가 아직 없습니다. III에서 보고서를 작성해 주세요."}
        }
    }
}

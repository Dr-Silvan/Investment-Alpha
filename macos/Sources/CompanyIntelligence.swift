import SwiftUI
import AppKit
import UniformTypeIdentifiers

struct CompanySource:Codable,Equatable {let title:String;let url:String?}
struct CompanyProfile:Codable,Equatable {
    let ticker:String;let company_id:String;let company_name:String;let business_summary:String
    let sector:String?;let industry:String?;let economic_moat:String?;let investment_thesis:String?
    let growth_drivers:[String]?;let risk_factors:[String]?;let macro_drivers:[String]?;let review_questions:[String]?;let investment_tags:[String]?
    let reviewed_on:String?;let financial_reviewed_on:String?;let last_earnings_reviewed_on:String?;let verification:String?;let change_summary:String?;let sources:[CompanySource]?
}
struct CompanyEvent:Codable,Equatable {let next_date:String?;let last_reported_on:String?;let status:String?;let checked_on:String?;let source:String?;let source_url:String?;let error:String?}
struct CompanyMembership:Codable,Equatable {let action:String;let occurred_utc:String}
struct CompanyVersion:Codable,Equatable {let imported_at:String;let profile:CompanyProfile}
struct CompanyItem:Codable,Equatable,Identifiable {
    var id:String{ticker};let ticker:String;let profile:CompanyProfile;let active:Bool;let earnings:CompanyEvent;let note:String;let history:[CompanyMembership];let versions:[CompanyVersion];let membership:String;let badges:[String];let needs_review:Bool;let new_earnings:Bool;let imminent:Bool
}
struct ScreeningRound:Codable,Equatable,Identifiable {let id:String;let screened_on:String;let created_at:String;let criteria:String;let members:String;let changes:String}
struct ScreeningWorkflow:Codable,Equatable {let status:String?;let message:String?;let progress:Double?;let results:[String:String]?}
struct CompanyOverview:Codable,Equatable {let workflow:ScreeningWorkflow?;let companies:[CompanyItem];let rounds:[ScreeningRound];let summary:String;let needs_screening:Bool;let review_count:Int;let unknown_calendar:Int;let policy:String}

struct CompanyQuickInfo:View {
    let company:CompanyItem
    @State private var expanded=false
    var body:some View {
        Button {expanded.toggle()} label:{Label(company.imminent ? "실적 발표 임박" : company.needs_review ? "기업 정보 · 갱신 필요":"기업 정보",systemImage:company.imminent ? "calendar.badge.exclamationmark":"info.circle").font(.system(size:11)).foregroundStyle(company.imminent ? Desk.red:Desk.parchment)}
        .buttonStyle(.plain).help(company.profile.business_summary+"\n"+company.badges.joined(separator:" · "))
        .popover(isPresented:$expanded){VStack(alignment:.leading,spacing:10){Text(company.ticker+" · "+company.profile.company_name).font(.headline)
        Text(company.profile.business_summary)
        Text(company.profile.investment_thesis ?? "기업 설명 등록 필요")
        Text(company.badges.joined(separator:"\n")).foregroundStyle(Desk.yellow)
        Text("상세 내용과 메모는 IV · 기업 정보에서 확인하세요.").font(.caption)}.padding(20).frame(width:350).background(Desk.sheet).foregroundStyle(Desk.ink)}
    }
}

struct CompanyWorkspace:View {
    @ObservedObject var model:DeskModel
    @State private var selection:String?
    @State private var showArchived=false
    @State private var showScreening=false
    @State private var listText=""
    @State private var criteria="Quality GARP"
    @State private var screenedOn=Date()
    @State private var screeningDigest=""
    @State private var importPath=""
    @State private var importDigest=""
    @State private var note=""
    var overview:CompanyOverview?{model.data?.companyIntelligence}
    var analyzing:Bool{overview?.workflow?.status == "running" || overview?.workflow?.status == "starting"}
    var rows:[CompanyItem]{(overview?.companies ?? []).filter{showArchived || $0.active}}
    var selected:CompanyItem?{rows.first{$0.ticker==selection}}
    func json(_ data:[String:Any])->String{String(data:(try? JSONSerialization.data(withJSONObject:data)) ?? Data(),encoding:.utf8) ?? "{}"}
    func dateString()->String{let f=DateFormatter();f.dateFormat="yyyy-MM-dd";return f.string(from:screenedOn)}
    var screeningArgs:[String:Any]{["tickers":listText,"criteria":criteria,"screened_on":dateString(),"digest":screeningDigest,"company_path":importDigest.isEmpty ? "":importPath,"company_digest":importDigest]}
    func pickImport(){let panel=NSOpenPanel();panel.allowedContentTypes=[.json];panel.canChooseDirectories=false;if panel.runModal() == .OK,let url=panel.url {importPath=url.path;importDigest="";model.command(["company-preview",json(["path":url.path])]){importDigest=model.resultDigest}}}
    func export(){let panel=NSSavePanel();panel.allowedContentTypes=[.json];panel.nameFieldStringValue="기업검토요청-\(dateString()).json";if panel.runModal() == .OK,let url=panel.url {model.command(["company-export",json(["path":url.path])])}}
    var body:some View {
        VStack(alignment:.leading,spacing:12){
            HStack{Text("기업 정보 · 스크리닝 관리").font(.title2.bold());Spacer();Button("새 스크리닝 목록으로 교체"){screeningDigest="";listText=rows.filter{$0.active}.map{$0.ticker}.joined(separator:", ");showScreening=true};Button("기업 JSON 불러오기"){pickImport()};Button("검토 요청 내보내기"){export()}}
            HStack{Text(overview?.summary ?? "기업 정보를 읽는 중…").font(.headline);Spacer();Button(analyzing ? "분석 진행 중" : "현재 목록 분석 / 이어서"){model.command(["screening-analyze"])}.disabled(analyzing);Button("실적 일정 확인"){model.command(["company-calendar"])} }
            Text("기업 검토 필요 \(overview?.review_count ?? 0)종목 · 실적 일정 미확인 \(overview?.unknown_calendar ?? 0)종목").font(.caption)
            if let w=overview?.workflow,let message=w.message {VStack(alignment:.leading,spacing:5){Text(message).font(.headline)
            ProgressView(value:w.progress ?? 0)
            Text("단계별 진행률 · 현재 신호 → 과거 성과 → 실적 일정 · 중단 시 완료 단계와 수집 자료를 재사용합니다.").font(.caption)
            if let results=w.results {DisclosureGroup("완료 내역"){ForEach(results.keys.sorted(),id:\.self){key in Text(results[key] ?? "").font(.caption)}}}}.padding(12).background(Desk.paper)}
            Text(overview?.policy ?? "").font(.caption).foregroundStyle(Desk.muted)
            if !importDigest.isEmpty {HStack{Text("불러오기 미리보기를 확인한 뒤 반영하세요.");Button("기업 정보 반영"){model.command(["company-import",json(["path":importPath,"digest":importDigest])]){importDigest=""}};Button("취소"){importDigest=""}}}
            if model.busy {ProgressView("작업 중 · 완료까지 앱을 열어두세요.").controlSize(.small)}
            if !model.notice.isEmpty || !model.error.isEmpty {ScrollView{Text(model.error.isEmpty ? model.notice:model.error).font(.caption).textSelection(.enabled).frame(maxWidth:.infinity,alignment:.leading)}.frame(maxHeight:90).padding(10).background(Desk.paper)}
            HStack(alignment:.top,spacing:16){
                VStack(alignment:.leading){Toggle("보관 기업도 표시",isOn:$showArchived)
                ScrollView{LazyVStack(alignment:.leading,spacing:7){ForEach(rows){c in Button{selection=c.ticker
                note=c.note} label:{VStack(alignment:.leading,spacing:4){Text(c.ticker+" · "+c.membership).font(.headline)
                Text(c.profile.company_name).font(.caption)
                Text(c.imminent ? "실적 발표 임박":c.needs_review ? "데이터 갱신 필요":"기업 검토 반영됨")
                    .font(.caption)
                    .foregroundStyle(c.imminent ? Desk.red:Desk.muted)}
                    .padding(10)
                    .frame(maxWidth:.infinity,alignment:.leading)
                    .background(selection==c.ticker ? Desk.paper:Desk.sheet)}
                    .buttonStyle(.plain)}}}}
                    .frame(width:220)
                ScrollView{if let c=selected {detail(c)} else {Text("기업을 선택하면 사업 구조, 위험 요인과 검토 이력을 확인할 수 있습니다.").padding(40)}}.frame(maxWidth:.infinity)
            }
        }.padding(22).background(Desk.sheet).foregroundStyle(Desk.ink).padding(.horizontal,22).padding(.bottom,18)
        .disabled(model.busy)
        .sheet(isPresented:$showScreening){screeningSheet}
    }
    func detail(_ c:CompanyItem)->some View {
        VStack(alignment:.leading,spacing:16){
            Text(c.ticker+" — "+c.profile.company_name).font(.title2.bold())
            Text(c.badges.joined(separator:"\n")).foregroundStyle(c.imminent ? Desk.red:Desk.yellow)
            Text(c.profile.verification=="reviewed" ? "출처 검토 자료":"사용자 문서 기반 또는 미등록 · 최신 실적 미검증").font(.caption)
            section("무엇으로 돈을 버는가",c.profile.business_summary)
            section("왜 관심을 갖는가",c.profile.investment_thesis)
            section("경쟁력과 한계",c.profile.economic_moat)
            section("주가와 실적에 영향을 주는 구조",c.profile.macro_drivers?.joined(separator:"\n"))
            section("성장에 필요한 조건",c.profile.growth_drivers?.joined(separator:"\n"))
            section("생각을 바꿔야 할 위험",c.profile.risk_factors?.joined(separator:"\n"))
            section("다음 실적에서 확인할 질문",c.profile.review_questions?.joined(separator:"\n"))
            section("투자 분류",c.profile.investment_tags?.joined(separator:" · "))
            section("이번 변경 사항",c.profile.change_summary)
            Divider()
            Text("검토일: \(c.profile.reviewed_on ?? "미등록") · 재무 검토: \(c.profile.financial_reviewed_on ?? "미등록")\n반영한 실적 공개일: \(c.profile.last_earnings_reviewed_on ?? "미등록")").font(.caption)
            Text("다음 실적: \(c.earnings.next_date ?? "미확인") · \(c.earnings.status=="confirmed" ? "확정":"예상/미확인")\n일정 확인일: \(c.earnings.checked_on ?? "미확인")\n\(c.earnings.source ?? "출처 미등록")").font(.caption)
            if let url=c.earnings.source_url,let link=URL(string:url),["https","http"].contains(link.scheme ?? "") {Link("실적 일정 출처",destination:link)}
            DisclosureGroup("자료 출처"){ForEach(Array((c.profile.sources ?? []).enumerated()),id:\.offset){_,source in if let raw=source.url,let url=URL(string:raw),["https","http"].contains(url.scheme ?? ""){Link(source.title,destination:url)}else{Text(source.title)}}}
            Text("내 메모").font(.headline);TextEditor(text:$note).frame(height:95).border(Desk.line);Button("메모 저장"){model.command(["company-note",json(["ticker":c.ticker,"note":note])])}
            DisclosureGroup("편입·제외·재편입 이력"){ForEach(Array(c.history.enumerated()),id:\.offset){_,h in Text(h.occurred_utc.prefix(10)+" · "+(["added":"신규 편입","imported":"기존 목록에서 확인","removed":"감시 제외 · 사유 미확인","restored":"재편입"][h.action] ?? h.action)).font(.caption)}}
            DisclosureGroup("기업 검토 이전 버전"){ForEach(Array(c.versions.enumerated()),id:\.offset){_,v in VStack(alignment:.leading){Text(v.imported_at.prefix(10)+" · "+(v.profile.reviewed_on ?? "검토일 미등록")).font(.caption.bold())
            Text(v.profile.change_summary ?? v.profile.investment_thesis ?? v.profile.business_summary).font(.caption)}}}
            DisclosureGroup("스크리닝 회차 기록"){ForEach(overview?.rounds ?? []){r in Text(r.screened_on+" · "+r.criteria+"\n"+r.changes).font(.caption)}}
        }.frame(maxWidth:.infinity,alignment:.leading).padding(12).textSelection(.enabled)
    }
    @ViewBuilder func section(_ title:String,_ text:String?)->some View{if let text=text,!text.isEmpty{VStack(alignment:.leading,spacing:6){Text(title).font(.headline);Text(text).font(.body).lineSpacing(4)}}}
    var screeningSheet:some View {
        VStack(alignment:.leading,spacing:14){Text("새 스크리닝 목록으로 교체").font(.title2.bold())
        Text("기존 목록을 먼저 삭제하지 마세요. 유지·신규·재편입·제외를 비교한 뒤 반영합니다.")
        HStack{TextField("스크리너 명칭",text:$criteria)
        DatePicker("선별일",selection:$screenedOn,displayedComponents:.date)}
        HStack{Button("기업 JSON 함께 선택 (선택 사항)"){pickImport()}
        Text(importDigest.isEmpty ? "기존 기업 정보 유지" : "기업 JSON 선택됨").font(.caption)}
        TextEditor(text:$listText).font(.system(.body,design:.monospaced)).frame(height:120).border(Desk.line)
        Text("티커를 쉼표·공백·줄바꿈으로 구분하세요. 새 종목의 가격 자료 검증에 실패하면 목록 전체를 유지합니다.").font(.caption)
        ScrollView{Text(model.error.isEmpty ? model.notice:model.error).textSelection(.enabled).frame(maxWidth:.infinity,alignment:.leading)}.frame(height:150)
        if model.busy{ProgressView("가격 자료 검증 중…")}
        HStack{Button("닫기"){showScreening=false}
        Spacer()
        Button("변경 내용 미리보기"){model.command(["screening-preview",json(screeningArgs)]){screeningDigest=model.resultDigest}}
        Button("목록 적용 및 분석"){model.command(["screening-apply",json(screeningArgs)]){screeningDigest=""
        importDigest=""
        showScreening=false}}.disabled(screeningDigest.isEmpty || analyzing)}}.padding(25).frame(width:690).disabled(model.busy).background(Desk.sheet)
        .onChange(of:listText){_,_ in screeningDigest=""}.onChange(of:criteria){_,_ in screeningDigest=""}.onChange(of:screenedOn){_,_ in screeningDigest=""}
    }
}

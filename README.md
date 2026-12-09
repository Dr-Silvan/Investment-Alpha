# Pulse Desk · 주식 관측소 / Investment Alpha

Pulse Desk는 **기존 투자 전략이 감지한 신호를 출발점으로, 가격 근거·반전 진행·위험을 설명하는 개인용 투자 의사결정 지원 도구**입니다. macOS의 시장 관측 화면과 투자 장부를 연결합니다. 이 저장소에는 기존 Windows Investment Alpha 장부도 함께 보존되어 있습니다.

현재 Mac 업데이트: **1.2.0-beta**, macOS 14 이상 / Apple Silicon. [릴리스](https://github.com/Dr-Silvan/Investment-Alpha/releases/tag/v1.2.0-beta) · [Mac 설치 및 빌드](macos/README.md) · [기존 Windows 장부 안내](docs/INVESTMENT_ALPHA_LEGACY.md) · [라이선스와 지표 출처](macos/THIRD_PARTY.md).

이번 배포는 호환되는 **기존 PulseDesk 엔진·장부 런타임이 설치된 Mac의 업데이트**입니다. GitHub의 예전 0.10.0 설치본을 포함한 모든 과거 버전에서의 직접 업데이트나 신규 설치를 보장하지 않습니다. 설치 도구가 운영 전략 파일의 지문을 검사하고 불일치하면 변경 전에 중단합니다. Windows 바이너리는 이번 릴리스에 포함되지 않습니다.

## 전체 목표와 설계 원칙

앱의 목표는 신호를 많이 만드는 것이 아니라, 사용자가 기존 전략의 신호를 받고 **왜 감지되었는지, 지금 무엇을 확인해야 하는지, 어느 가격에서 가설이 틀리는지**를 읽기 쉽게 이해하도록 돕는 것입니다.

1. 기존 전략이 분석 대상과 핵심 가격대를 결정합니다.
2. 심층 분석은 원본 감지 이벤트와 가격대를 입력으로 받는 별도 분석 계층입니다.
3. 분석 결과가 기존 신호와 달라도 원본 신호를 고치거나 발송을 막지 않습니다.
4. Stage는 반전 확인 절차의 진행 수준입니다. 상승 확률이나 투자 매력도 점수가 아닙니다.
5. 연구 규칙은 계산 결과와 근거를 제공하되 미검증 상태를 표시합니다.
6. 미래에 확정되는 정보를 과거에 알고 있었던 것처럼 사용하지 않습니다.
7. 개인 기록은 앱 코드와 분리하며 릴리스에 포함하지 않습니다.

```mermaid
flowchart TD
  A[저장 OHLCV] --> B[기존 전략 엔진]
  B --> C[원본 감지 이벤트 · 원본 가격 레벨]
  C --> D[읽기 전용 Adapter]
  D --> E[전략별 Location · Stage · Confluence]
  E --> F[구조적 계획 후보 · 위험 설명]
  F --> G[한 신호씩 읽는 분석 문서]
  E --> H[규칙별 Stage 성과 보고서]
  B --> I[기존 신호 · 알림 흐름]
```

## 화면과 현재 기능

### I · 시장 관측

- 실제 의심·매수 후보 감지 기록을 날짜별로 표시합니다. 감시 목록 전체를 Stage 관찰 대상으로 자동 편입하지 않습니다.
- `분석 문서 · 연구`를 켜면 한 감지 이벤트씩 이전/다음으로 읽습니다. 날짜·종목 필터를 따르며 같은 날 여러 전략이 감지된 경우 원본 전략을 선택할 수 있습니다.
- 감지 문서는 선택한 **감지 거래일 기준**으로 가격 자료를 잘라 재현합니다. 과거 신호 화면을 오늘의 최신 상태로 오인하지 않도록 기준일을 표시합니다.
- 종목명 옆 `기업 정보`와 `전략 성과`에 커서를 올리면 아래 방향 말풍선이 열립니다. 클릭하면 고정하고 닫기/Escape로 닫습니다. 버튼과 말풍선 사이 이동에는 짧은 유예를 둡니다. 화면 공간에 따라 macOS가 위치를 조정할 수 있습니다.
- `기업 정보`는 최신 검토 자료이며 신호 발생 당시 기업 정보와는 구분됩니다.
- `전략 성과`는 화면의 **선택 전략 + 현재 Stage + 분석 규칙 지문**에 일치하는 사례만 사용합니다. 최고 도달 Stage나 다른 전략의 전체 성과로 대체하지 않습니다.
- 성과는 **이 종목 / 전체 종목** 세로 카드로 성공률, 평균 수익률, 평균 최대 하락·상승, 완료 표본 수를 표시합니다. 완료 표본 0건은 `—`, 30건 미만은 탐색용 안내를 표시합니다.
- 기존 신호 카드·차트·일반 전략 성과 화면은 분석 문서를 끄면 계속 사용할 수 있습니다.

### 기존 전략 및 신호

| 전략 | 원본 역할 | 주요 파일 |
|---|---|---|
| Dynamic Swing Anchored VWAP | 기존 앵커·AVWAP 계산과 의심/회복/매수 조건 | [`engine.py`](macos/engine/engine.py), [`signals.py`](macos/engine/signals.py) |
| 50·200일 Premium/Discount | 원본 경계와 접근·접촉 감지 | [`discount_signals.py`](macos/engine/discount_signals.py) |
| Laser | 기존 EMA·RSI·Stochastic·MACD 조건 | [`laser_signals.py`](macos/engine/laser_signals.py) |
| Harmonics | 기존 패턴·극점·독립 신호 | [`harmonics.py`](macos/engine/harmonics.py), [`harmonic_signals.py`](macos/engine/harmonic_signals.py) |
| 스캔·통지 | 저장·중복 방지·전송 정책 | [`scan_watchlist.py`](macos/engine/scan_watchlist.py), [`notify_signals.py`](macos/engine/notify_signals.py), [`notification_policy.py`](macos/engine/notification_policy.py) |

정확한 조건은 위 운영 소스가 원본입니다. 이번 분석 계층은 기존 CMF21과 Discount의 ATR200을 교체하지 않습니다. 신규 거리·군집·완충폭에는 ATR14를 별도로 사용합니다. 이번 업데이트 설치기는 운영 엔진 파일을 덮어쓰지 않습니다.

### 전략에 연결된 심층 분석

- **Primary / Secondary:** 원본 AVWAP·Discount/Premium 등은 원본 값을 그대로 보존합니다. EMA21/SMA200·일반 확정 Swing은 보조 근거입니다. 현재가보다 위/아래라는 이유만으로 지지·저항 확정을 선언하지 않습니다.
- **Confluence:** 감지 원인인 Primary Level 주변의 가격 근거를 ATR14 거리로 비교합니다. 기준 원본 값, 인접 레벨, 폭, 출처를 유지하며 동일 가격의 중복 근거를 합칩니다.
- **Location Lifecycle:** 원본 이벤트에 연결된 회차를 관찰하며 접촉 이후 반등해도 즉시 종료하지 않습니다. 현재 연구 설정은 10거래일이며 구조 무효화가 우선합니다. 원본 신호의 무효화와 분석 회차 무효화는 별개입니다.
- **Stage:** 전략별 조건, 현재/최고 단계, 체류 기간, 근거, 상승·후퇴·무효화 이력을 관리합니다. Stage 0의 의미는 기존 전략의 출발 근거이며, 감지 당시 이미 충족된 후속 조건이 있으면 더 높은 단계로 표시될 수 있습니다.
- **Confirmed Swing:** 일반 HH/HL/LH/LL에 발생일·확정일을 분리합니다. 기존 AVWAP 앵커와 하모닉스 극점을 대체하지 않습니다. 분석에는 해당 시점 이전에 확정된 일반 Swing만 사용합니다.
- **지표 변화:** RSI·CMF·Stochastic·MACD의 현재값과 3/5거래일 변화·기울기를 보존합니다. 결측은 미충족과 구분합니다.
- **매매 계획 후보:** 원본 핵심 가격대와 확정 구조에서 손절·목표 후보를 만들고 ATR14 완충폭, 가격 출처, 손익비, 최대 진입가를 표시합니다. 필요한 손익비를 맞추려고 목표가를 역산하지 않습니다.
- **최대 진입가:** `(Target + RequiredRR × Stop) / (1 + RequiredRR)`. 손익비 충족은 기존 매수 신호를 새로 만드는 조건이 아닙니다.
- **차트:** 실제 가격 차이에 비례하는 세로 축을 사용하고 관측 가격과 조건부 시나리오를 구분합니다. 점선은 가격·시간·확률 예측이 아닙니다.

### II · 투자 장부

기존 Swing/Day 계획, 보유, 일지, 수익 분석을 유지합니다. Mac 화면은 로컬 장부 런타임을 연결하며 개인 데이터는 앱 번들 밖에 보관합니다. 이번 패키지는 장부 코드·DB를 교체하지 않습니다. 저장소 루트의 Python/Web 파일은 기존 장부 소스입니다.

Portfolio Heat의 현재 평가액 기준 계산과 손절 미등록 위험 분리는 분석 모듈의 계산 기반으로 제공됩니다. **장부 전체와 자동 연결된 새 포트폴리오 위험 화면은 이번 버전에서 완료된 기능이 아닙니다.**

### III · 전략 연구

기존 기회·위험 모델 연구 화면을 제공합니다. (이전 버전의 ‘Stage별 전략 성과 보고서’는 Stage v2로 교체되며 삭제했습니다.)

### 분석 문서의 Stage (v2)

분석 문서의 ‘반전 확인 진행 상황’은 `edge_lab` Stage v2 규칙으로 계산합니다(0 환경 · 1 신호 · 2 자리·손익비 · 3 반응 봉 · 4 진입 · 5 손절 또는 20거래일 관리). 규칙과 검증 결과는 [`macos/engine/edge_lab/README.md`](macos/engine/edge_lab/README.md)를 보세요. S&P 500 개발 구간과 S&P 400 최종 판정에서 검증을 통과한 전략은 없으므로 연구용 표시입니다.

**전략 성과** 말풍선은 단계 선택 상자(기본값: 현재 단계)와 두 카드를 보여 줍니다.

- S&P 500 · 10년: 앱에 함께 들어 있는 `Resources/stage_v2_sp500.json` (`python -m edge_lab.stage_stats HISTORY --market SPY.json --out ...`로 생성).
- 이 종목: 분석 기준일까지 저장된 일봉으로 그 자리에서 계산합니다.

각 단계의 성과는 그 단계에 도달한 시점부터 잽니다(0은 모든 거래일 기준선, 1·2는 신호 다음 날 시가, 3은 반응 봉 다음 날 시가, 4는 실제 진입가, 5는 관리 규칙 청산). 성공률은 편도 0.1% 비용 차감 후 수익이 0보다 큰 비율입니다. 반복 신호가 겹쳐 있어 기술 통계이며 검증이 아닙니다.

### IV · 기업 정보

사업 설명, 성장 동력, 위험, 실적 일정, 검토 질문·출처·검토일, 메모와 스크리닝 목록 관리 기능을 제공합니다. 목록 교체와 JSON 가져오기에는 미리보기 절차가 있습니다. 최신 기업 정보는 역사적 신호의 당시 자료와 혼합하지 않습니다.

## 구현 파일 지도

| 기능 | 파일 |
|---|---|
| 앱 진입·관측 연대기·감지 이벤트 필터 | [`macos/Sources/MarketDesk.swift`](macos/Sources/MarketDesk.swift) |
| 한 신호씩 읽는 문서·Stage v2·차트·계획 | [`DecisionDocument.swift`](macos/Sources/DecisionDocument.swift) |
| Stage v2 단계별 성과 말풍선 | [`StagePerformance.swift`](macos/Sources/StagePerformance.swift) |
| 기업 설명·공용 말풍선 위치/내용 | [`SignalInformation.swift`](macos/Sources/SignalInformation.swift) |
| 호버 지연·고정·닫기 상태 | [`SignalInfoPresentation.swift`](macos/Sources/SignalInfoPresentation.swift) |
| 기존 성과 계산·비교 카드 | [`PerformanceData.swift`](macos/Sources/PerformanceData.swift), [`PerformanceViews.swift`](macos/Sources/PerformanceViews.swift) |
| 기존 차트·기업 정보·연구 화면 | [`ChartFolio.swift`](macos/Sources/ChartFolio.swift), [`CompanyIntelligence.swift`](macos/Sources/CompanyIntelligence.swift), [`StrategyLab.swift`](macos/Sources/StrategyLab.swift) |
| 양피지·잉크·목재 시각 요소 | [`DeskMaterials.swift`](macos/Sources/DeskMaterials.swift) |
| 장부 연결 | [`InvestmentLedger.swift`](macos/Sources/InvestmentLedger.swift), 기존 `server.py` / `web/` |
| 원본 자료를 읽어 문서 JSON 생성 | [`macos/Resources/decision_data.py`](macos/Resources/decision_data.py) |
| Stage v2 실시간 단계·문서 변환·단계별 성과 | [`live.py`](macos/engine/edge_lab/live.py), [`stage_stats.py`](macos/engine/edge_lab/stage_stats.py) |
| 원본 출력/이벤트 Adapter·기준점 군집 | [`adapter.py`](macos/engine/decision_support/adapter.py) |
| 과거 재현과 전략별 문서 조립 | [`analyzer.py`](macos/engine/decision_support/analyzer.py) |
| 관찰 회차·Stage 전이·가격 후보 | [`overlay.py`](macos/engine/decision_support/overlay.py) |
| 연구 설정·변화량·확정 Swing·손익비 | [`core.py`](macos/engine/decision_support/core.py) |
| 이벤트 선택·다른 이벤트 대체 방지 | [`selection.py`](macos/engine/decision_support/selection.py) |
| Stage별 표본·가상 성과 | [`performance.py`](macos/engine/decision_support/performance.py) |
| 코드/설정 변경 자동 식별 | [`ruleset.py`](macos/engine/decision_support/ruleset.py) |
| 독립 연구 저장소·위험 계산 | [`store.py`](macos/engine/decision_support/store.py), [`risk.py`](macos/engine/decision_support/risk.py) |
| 재현 실행·테스트 | [`cli.py`](macos/engine/decision_support/cli.py), [`tests/`](macos/engine/tests) |
| 소스 빌드·설치 검증·백업/복구 | [`build_app.py`](macos/build_app.py), [`update.py`](macos/update.py) |

`Resources/StatModelLabV2`가 앱에서 쓰는 유일한 연구 도구입니다. 이전 연구 도구(StrategyLab, SwingLab, OpportunityLab, StatModelLabV1, ValidationLabV1)는 앱에서 쓰이지 않아 삭제했으며 git 기록에 남아 있습니다. 개인/고정 연구 가격 데이터는 GitHub와 배포 파일에 포함하지 않습니다. 업데이트할 때 삭제된 도구의 데이터는 `~/Library/Application Support/PulseDesk/research/lab-data/`로 옮겨 보존합니다.

## 검증과 제한

- 기존 설치 엔진과 개발본의 핵심 전략·통지 파일 9개가 동일함을 확인했습니다.
- 동일 저장 입력 76종목에서 기존 AVWAP/Swing/Discount 전체 시계열과 Laser/Harmonics 최신 결과를 비교해 동일성을 확인했습니다. Laser/Harmonics의 모든 과거 접두 시점 검증까지 완료했다는 의미는 아닙니다.
- MSFT/EOG/ADSK/DECK의 원본 이벤트와 핵심 레벨 연결, 군집의 원본값 보존, 구조적 후보 출처를 점검했습니다.
- 이번 Stage 모집 테스트는 정확한 단계 구분, 동일 회차 중복 방지, 다음 시가·비용 계산, 미완료 null 처리를 검증합니다.
- Mac에서 보고서 버튼으로 46종목·2,968개 기간별 평가 행을 생성하고 오류 0건을 확인했습니다. 행 수는 독립 거래 수가 아닙니다. 각 관측을 여러 평가 기간으로 계산합니다.
- 기존 전체 테스트에는 기준 설치본에서도 재현되는 실패가 있습니다(시장 브리핑 테스트와 오래된 필드 기대값 등). 모든 테스트가 통과한 안정판으로 표현하지 않으며 베타로 배포합니다.
- 연구 임계값·가중치의 투자 유효성, 표본 외 성과, 공급자 수정주가의 완전한 일치, 모든 종목의 이벤트 역사는 검증 완료 상태가 아닙니다.
- 자동 전략 코드 생성, Stage 성과를 이용한 운영 신호 자동 수정, 자동 주문은 구현하지 않습니다.

## 개발 및 테스트

```bash
python3 macos/build_app.py
PYTHONPATH=macos/engine python3 -m unittest discover -s macos/engine/tests -p 'test_stage_performance.py'
PYTHONPATH=macos/engine python3 -m unittest discover -s macos/engine/tests -p 'test_*overlay*.py'
```

빌드에는 Xcode Command Line Tools가 필요합니다. 실행은 기존 PulseDesk Python 런타임을 사용합니다. 의존성은 [`macos/engine/requirements-lock.txt`](macos/engine/requirements-lock.txt)를 참고하세요. 운영 데이터와 설정을 샘플로 덮어쓰지 마세요.

## 데이터와 배포

운영 신호/가격 자료: `~/Library/Application Support/PulseDesk/engine/data/`. 장부 데이터와 연구 결과도 앱 외부의 PulseDesk 지원 폴더에 저장됩니다. API 키·Telegram 인증정보는 릴리스에 포함하지 않습니다. 업데이트는 앱과 DB 보관본을 만들고 앱 교체 실패 시 이전 앱으로 되돌립니다. 기존 엔진·스케줄러·원장은 수정하지 않습니다.

앱은 개인용 ad-hoc 서명이며 Apple Developer ID 서명·공증은 없습니다. 설치 도구는 macOS 보안 설정을 우회하거나 변경하지 않습니다.

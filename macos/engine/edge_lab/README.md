# Edge Lab

질문 하나에 답합니다: **전략의 매수 후보 날에 산 것이, 같은 종목을 같은 기간 아무 날에나 산 것보다 비용을 빼고도 나은가?**

연구 전용입니다. `historical_replay.py` 결과 폴더만 읽고, 운영 신호·알림·주문은 바꾸지 않습니다.

## 실행

```bash
cd macos/engine
python historical_replay.py --history tests/fixtures/primary_baseline_v1/history \
  --watchlist WATCHLIST.json --output /tmp/replay --asof 2026-10-21
python -m edge_lab --replay /tmp/replay                          # 1단계: edge.md, edge.json
python -m edge_lab --replay /tmp/replay --harmonics --validate   # 2단계: validation.md, validation.json
```

옵션: `--horizons 2 10 20`, `--cost-bps 10`(편도), `--sims 2000`, `--seed 0`, `--keep-overlaps`, `--harmonics`(Harmonics 매수 후보 추가), `--validate`, `--holdout-start YYYY-MM-DD`, `--reserved T1,T2,...`, `--ledger 경로`.

## 방법

- **진입·청산**: 모든 전략과 기준선이 같은 규칙. 신호일 다음 거래일 시가에 사서 보유일 뒤 종가에 팝니다. 편도 비용을 양쪽에 적용합니다. 보유 기간이 끝나지 않은 신호는 제외합니다.
- **중복 보유 제거**(기본): 같은 종목·같은 전략에서 앞 신호의 보유 기간이 끝나기 전에 나온 신호는 버립니다.
- **기준선**: 같은 종목, 같은 재생 기간의 모든 날짜에 대한 같은 규칙의 수익. `초과`는 각 신호 수익에서 그 종목의 평균을 뺀 값이라, "좋은 종목을 들고 있었던 효과"가 빠진 순수 타이밍 효과입니다.
- **신뢰구간**: 보유일 길이만큼의 시간 블록으로 신호를 묶어 블록째 다시 뽑는 부트스트랩입니다. 같은 시기에 몰린 신호를 독립 표본처럼 세지 않습니다(`독립 구간` 열).
- **p / q**: 같은 종목 구성으로 무작위 날짜를 2,000번 뽑았을 때 평균이 전략 이상인 비율, 그리고 전략×보유일 전체에 대한 Benjamini-Hochberg 보정값.
- **판정**: 독립 구간 30 미만이면 `표본 부족`. 신뢰구간 하한 > 0 이고 q < 0.05 이면 `표본 내 우위 후보`. 상한 < 0 이면 `무작위보다 나쁨`. 나머지는 `우위 근거 없음`.

## 2단계: 처음 보는 데이터에서도 유지되는가 (`--validate`)

종목을 기호 해시로 개발 절반과 예약 절반으로 고정 분할하고, 기간을 개발 구간과 봉인 구간(기본: 마지막 40%)으로 나눕니다. 각 칸은 그 칸의 종목·기간으로 다시 만든 기준선 대비 초과수익입니다.

| 칸 | 종목 | 기간 |
|---|---|---|
| 개발 | 개발 종목 | 봉인 전 |
| 봉인 기간 | 개발 종목 | 봉인 구간 |
| 예약 종목 | 예약 종목 | 봉인 전 |
| 둘 다 처음 | 예약 종목 | 봉인 구간 |

`양(+)인 해`는 전체 종목으로 연도별 표를 만들었을 때 초과수익이 양수인 해의 수입니다.

판정(결과를 본 뒤 바꾸면 새 연구로 취급):

- `검증 통과`: 개발 칸이 1단계 기준의 `표본 내 우위 후보`이고, 나머지 세 칸 모두 독립 구간 10 이상, 초과수익이 양수이면서 개발 칸의 절반 이상, 양수인 해가 60% 이상.
- `약해짐`: 세 칸 모두 양수지만 위 조건 일부 미달.
- `검증 실패`: 세 칸 중 하나라도 0 이하.
- `방향 일관 · 표본 부족`: 개발 칸 표본이 작아 검정은 못 하지만, 네 칸 모두 양수이고 양수인 해가 60% 이상.
- `개발 표본 부족`, `검증 표본 부족`, `개발 구간 우위 없음`.

**봉인 장부**: `--validate`를 실행할 때마다 규칙 해시와 봉인 구간을 `~/.pulsedesk/edge_holdout_ledger.jsonl`에 남깁니다. 같은 봉인 구간을 다른 규칙 버전이 이미 봤다면 보고서에 경고가 붙습니다. 규칙을 고쳐가며 같은 봉인 구간을 반복해서 보면 봉인 구간도 개발 데이터가 되기 때문입니다.

**Harmonics**: `historical_replay.py`가 만들지 않으므로 `--harmonics`가 실시간 스캔과 같은 규칙(`harmonics.timeline` + `harmonic_signals.evaluate`, 200봉 준비)으로 다시 만들고, 잘라낸 이력과 같은 결과인지 표본 검사합니다.

## 종목 확대 (`edge_lab.universe`)

```bash
python -m edge_lab.universe --tickers sp500.csv --history /tmp/sp500 --asof 2026-12-08
python historical_replay.py --history /tmp/sp500 --watchlist /tmp/sp500/watchlist.json \
  --output /tmp/replay-sp500 --asof 2026-12-08
python -m edge_lab --replay /tmp/replay-sp500 --harmonics --validate
```

티커 목록(한 줄에 하나, 또는 `Symbol` 열이 있는 CSV)의 일봉을 받아 저장하고, 깨끗하게 받은 종목만 `watchlist.json`에, 제외한 종목과 이유는 `download_log.json`에 남깁니다. 이미 받은 종목은 건너뛰므로 중간에 끊겨도 다시 실행하면 이어집니다. Yahoo 공개 차트(앱과 같은 출처)를 쓰므로 해당 호스트로 나가는 네트워크가 필요합니다.

## 한계

- 저장소의 23종목처럼 작은 종목군에서는 칸마다 독립 구간이 10~50개라 대부분 `표본 부족`이 나옵니다. 판정력을 높이려면 종목 수를 늘려야 합니다.
- 현재 관심종목이나 현재 S&P 500 구성종목으로 재생하면 생존편향이 남습니다(상장폐지·편출 종목 없음).
- 배당 제외. 시장 국면별 기준선과 SPY 대비 초과수익은 아직 없습니다.

## Stage 연구 (`python -m edge_lab.stage_study`)

매수 후보를 새 Stage 체계(0 환경 → 1 신호 → 2 자리 → 3 반응 → 4 진입 → 5 관리)로 통과시켜 실제 거래처럼 관리하고, 같은 종목 무작위 날짜에 같은 가격 지도·같은 청산 규칙을 적용한 거래와 비교합니다. 설계 문서: Stage 전략 설계안(2026-12-09).

```bash
python -m edge_lab.universe --tickers spy.txt --history /tmp/spy --asof YYYY-MM-DD   # SPY (Stage 0 시장 환경)
python -m edge_lab.stage_study --replay /tmp/replay --market /tmp/spy/SPY.json        # 기본: 개발 종목 · 봉인 전 기간
```

- `price_map.py`: Volume Profile(피벗 20/20, 25칸, 가치영역 68%, dgtrd "Volume Profile, Pivot Anchored" 이식), 피보나치 되돌림·확장, EMA21/50/89, 스윙 3/3, 전략 가격. 서로 다른 근거 2개 이상이 0.5×ATR 안에 모인 곳만 구간(최대 폭 1.5×ATR). 피벗은 확정일(피벗 + 오른쪽 봉 수)부터만 씁니다.
- `stages.py`: 단계 규칙과 청산. stage-v2(현재): 초기 손절 또는 20거래일 보유 후 종가 청산. stage-v1(`exit_mode='targets'`): 손절 우선, T1 절반 익절 후 본전, T2 또는 EMA21 이탈, 시간 손절 20/40일. 모든 숫자는 `RULES`에 고정.
- 보조 점수: 모멘텀·자금 흐름·추세 강도·패턴·다이버전스 5개 계열 중 "좋음"인 수. 단계를 막지 않고 표시·비교만 합니다.
- 결과: `stages.md`(깔때기, 진입 거래 성적, 기다린 값어치, 조건 빼보기, 점수·계열·환경 등급별), `stages.json`, `episodes.jsonl`.
- 판정(진입 거래): 독립 구간 10 미만이면 표본 부족, 95% 구간 하한 > 0 이고 양(+)인 해 60% 이상이면 검증 통과.
- 조건 빼보기와 계열별 표는 탐색용입니다. 최종 판정은 규칙을 확정한 뒤 처음 보는 종목군으로 한 번만 합니다.

## App view (stage-v2 in the analysis document)

- `live.py`: `stage_view(bars, market_path, with_stats)` runs every buy candidate of the last
  ~35 sessions through `run_episode(..., live=True)` and keeps, per strategy, the most advanced
  live episode (`watching` / `holding`) or else the latest finished one. `app_document()` turns it
  into the app's stage/plan JSON. `Resources/decision_data.py` calls it for every strategy document.
- `stage_stats.py`: per-stage outcome rates (stage 0 baseline … stage 5 managed result) for
  2/10/20-session holds. The bundled S&P 500 table is `macos/Resources/stage_v2_sp500.json`
  (499 tickers, 2016-12-09 ~ 2026-12-08).

## 새 계획 규칙으로 다시 계산 (`python -m edge_lab.rescore`, 2026-12-10, 연구용)

사용자와 말로 먼저 합의한 규칙만 구현했다. 앱 화면, stage-v2 통계, 기준 엔진 파일은 건드리지 않는다.

- `levels.py`: 근거 엔진. 여러 구간·3가지 스윙 크기의 피보나치, 직전 고점·저점, 저항→지지, 매물대, 차트 패턴, 전략별 가격을 0.5 ATR 두께 이내 구간으로 묶고 근거 수(강도)를 센다.
- `patterns.py`: 차트 패턴(채널·삼각형·쐐기). 근거로만 쓰고, 합쳐 5번 이상 닿아야 인정한다.
- `plans.py`: 손절(아래 3 ATR 안, 근거 2개 이상)·목표(위 6 ATR 안, 첫 강한 구간까지) 짝 고르기(손익비 1.5 이상), 진입(장개시 시장가 / 최고 진입가 지정가 1·3일), 종가 손절 → 다음 날 시가 매도, 청산 A(1차 목표 전부)·B(뚫으면 보유)·C(절반).
- `candidates.py`: 새 후보 4개(POC 재지지, 상대강도 눌림, 52주 신고가 첫 눌림, 실적 갭 AVWAP).
- 옵션: `--confirm 2`(손절 이틀 확인), `--no-patterns`(패턴 근거 제외 비교), `--only 전략…`.
- S&P 500은 이미 본 데이터다. 여기서 고른 규칙은 S&P 600에서 한 번만 확인한다.

## III · 전략 연구 (2026-12-10)

- `operating.py`: 전략별 운영 규칙(토글). 앱의 '이 전략에 적용'이 `engine/data/strategy_rules.json`에 기록하고,
  live Stage(`stages.run_episode_v3`, live=True)는 신호일에 유효한 규칙을 씁니다. 통계·검증은 늘 기본값.
- `trade_book.py`: 토글을 모두 끈 과거 거래 + 조건 값 + 36개 계획 조합(손절 창 × 진입 × 청산 × 손절 켬/끔).
  앱 번들 `Resources/trade_book_sp500.json`, `trade_book_sp600.json`.
  `python -m edge_lab.trade_book HISTORY --market SPY.json --universe "S&P 500" --out ../Resources/trade_book_sp500.json`
- `forward.py`: 매일 추적(tracker)마다 감시 종목의 Stage 3 이상 회차를 `engine/data/forward_log.json`에 기록(실전 성적표).

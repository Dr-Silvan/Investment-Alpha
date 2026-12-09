# Pulse Desk 1.2.0-beta · macOS

[기능·설계 목표·구현 파일 전체 설명](../README.md)

## 설치 대상

macOS 14 이상, Apple Silicon, 기존 PulseDesk 운영 엔진 및 투자 장부 런타임이 필요합니다. `BASELINE.json`과 운영 전략 9개 파일의 해시가 같아야 설치됩니다. 다른 버전 또는 신규 Mac의 초기 설치 패키지가 아닙니다. Windows는 이번 업데이트 대상이 아닙니다.

## 업데이트

1. 주식 관측소와 분석 검토 앱을 ⌘Q로 종료합니다. 보고서를 작성 중이라면 완료까지 기다립니다.
2. 릴리스의 `PulseDesk-1.2.0-beta-macOS-arm64-update.zip`을 풉니다.
3. `업데이트.command`를 실행합니다. 체크섬·앱 서명·운영 전략 호환성을 검사합니다.
4. 앱과 DB 백업 후 앱만 교체합니다. 기존 전략 엔진, 투자 장부, 알림 설정과 예약 작업은 변경하지 않습니다.
5. 응용프로그램의 주식 관측소를 엽니다. I의 `분석 문서 · 연구`를 켜고 III의 `보고서 작성`으로 현재 규칙의 Stage 성과를 계산합니다.

개인 데이터·인증정보·시장 캐시는 배포하지 않습니다. 기존 앱에 포함되었던 연구 자료 폴더는 업데이트 시 로컬로 보존하며 합친 앱을 다시 ad-hoc 서명합니다. Apple 공증은 없습니다.

검사만 실행: `python3 update.py --check`.
백업: `~/Library/Application Support/PulseDesk/update-backups/<시각>/`.
실패 시 설치 도구가 기존 앱으로 복구합니다. 완료 후 수동 복구가 필요하면 앱을 종료하고 해당 백업의 `app`을 `/Applications/주식 관측소.app`으로 복사합니다. 이번 업데이트는 DB를 변경하지 않아 DB 복원은 필요하지 않습니다.

## 소스 빌드

`python3 macos/build_app.py`를 저장소 루트에서 실행합니다. Xcode Command Line Tools가 필요합니다. 생성 앱은 `macos/build/주식 관측소.app`입니다. 운영 엔진을 새로 설치하거나 설정하지 않습니다.

## Stage 규칙 변경

`engine/decision_support/overlay.py`, `core.py` 등 분석 소스를 수정하고 앱을 다시 빌드합니다. III에서 `보고서 작성`을 다시 누르면 현재 코드·설정으로 전체 표본을 재현합니다. 내용 기반 규칙 ID가 달라지므로 이전 보고서가 최신 성과로 표시되지 않습니다. 이전 JSON은 규칙 ID별 archive에 남습니다. 현재 설정은 코드의 `Config`이며 아직 사용자 설정 편집 화면은 없습니다.

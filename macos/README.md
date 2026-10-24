# 주식 관측소 0.10.0-beta — Mac 통합판

기존 Mac 통합 설치본용 업데이트입니다. Windows 실행 파일이 아닙니다.
macOS 14 이상, Apple Silicon, 기존 PulseDesk 운영 엔진과 투자 장부 Python 런타임이 필요합니다.
다른 Mac의 신규 설치와 Intel Mac은 이번 패키지에서 지원·검증하지 않았습니다.

## 변경
- 시장 관측과 Swing/Day 투자 장부를 한 앱의 두 페이지로 통합
- 양피지·잉크 디자인, 선택 항목/DAY 배너/링크/설정 카드의 대비 개선
- 개인 원장과 앱 코드를 분리하고 iCloud Drive에 검증된 기록 보관본 저장
- macOS Keychain 및 비공개 로컬 연결 적용
- AVWAP/Discount 의심·매수, Laser 매수 중심의 알림 정책

## 업데이트
1. 주식 관측소를 ⌘Q로 종료합니다.
2. `PulseDesk-0.10.0-beta-macOS-arm64-update.zip`을 압축 해제합니다.
3. `업데이트.command`를 실행합니다. 기존 설치 여부·패키지 해시·앱 서명을 확인하고 기록과 앱을 백업한 뒤 코드를 교체합니다.
4. 응용프로그램의 주식 관측소를 엽니다.

이 패키지는 ad-hoc 서명된 개인용 베타이며 Apple 공증/Developer ID 서명은 없습니다. macOS 보안 정책에 의해 실행이 차단될 수 있습니다. 업데이트 도구는 보안 설정을 변경하지 않습니다.
기존 DB·API 키·감시 목록·예약 작업은 교체하지 않고 실제 알림도 발송하지 않습니다.

기록 위치: `~/Library/Application Support/PulseDesk/`.
iCloud 보관본: `~/Library/Mobile Documents/com~apple~CloudDocs/주식 관측소/기록 보관/`.
iCloud 원격 업로드는 macOS가 담당하며 여러 기기에서 동시에 원장을 편집하는 기능은 아닙니다.
Windows 개인 기록은 자동 포함되지 않습니다.

## 검증
기존 엔진 244개, 투자 장부 26개(Windows 전용 1개 제외), Mac 연결 2개 테스트 통과.
실제 설치 앱에서 두 페이지, 계획 화면, DAY 화면, 재실행과 iCloud 보관본 무결성을 확인했습니다.
업데이트 패키지는 동일한 코드로 구성하며 별도 검사 모드로 체크섬·서명을 검증합니다.

## 소스
`Sources/`는 SwiftUI/WebKit 화면, `Resources/`는 차트와 출처 표시, `engine/`은 Python 계산 코드입니다.
상위 저장소는 투자 장부 소스입니다. 배포에는 개인 DB·시장 캐시·토큰·스캔 도서·가상환경을 포함하지 않습니다.
파생 지표 코드의 라이선스는 `THIRD_PARTY.md`를 참조하세요.

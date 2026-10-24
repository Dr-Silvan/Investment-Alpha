#!/bin/zsh
cd -- "${0:A:h}" || exit 1
python_path="$HOME/Library/Application Support/PulseDesk/engine/.venv/bin/python"
if [[ ! -x "$python_path" ]]; then
  print '기존 주식 관측소 운영 엔진을 찾을 수 없습니다. 이 패키지는 기존 설치본 업데이트용입니다.'
else
  "$python_path" -B update.py
fi
read '?Enter 키를 누르면 닫힙니다. '

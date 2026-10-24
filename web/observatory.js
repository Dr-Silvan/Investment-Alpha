const note=document.createElement('div');note.id='cloud-note';note.textContent='iCloud 기록 보관 상태 확인 중…';document.querySelector('main').prepend(note);
async function cloudStatus(){try{const r=await fetch('/api/cloud-status');const d=await r.json();note.textContent=d.status==='saved'?'☁ iCloud 기록 보관 · 앱 업데이트와 별도로 유지됩니다. (기기 간 동시 편집은 지원하지 않습니다.)':d.message||'iCloud 저장 준비 중';}catch{note.textContent='iCloud 연결 확인 대기 · 이 맥의 기록은 유지됩니다.'}}
cloudStatus();setInterval(cloudStatus,10000);

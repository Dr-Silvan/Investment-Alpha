// Prefill the Trade planner from the Pulse Desk analysis page ('진입 결정' button) and add a share-count field.
// The app calls window.PulseDeskPlan({ticker,entry,stop,target,strategy,stage,session,nonce}). Nothing is saved
// automatically: the person checks the values and presses the save button themselves.
export function install({state,viewOverrides,switchView,toast,money}){
  const base=viewOverrides.planner;
  viewOverrides.planner=()=>{base();addQuantity();addNetRR()};

  // Net R:R = (reward − sell costs at target) / (risk + sell costs at stop). Display only; entry rules are unchanged.
  function addNetRR(){
    const form=document.querySelector('#tradeForm'),rr=document.querySelector('#pRR');if(!form||!rr||document.querySelector('#pNetRR'))return;
    rr.closest('.result-row').insertAdjacentHTML('afterend','<div class="result-row"><span>Net R/R (수수료·세금 반영)</span><strong id="pNetRR">—</strong></div>');
    let timer=null,seq=0;
    const refresh=async()=>{
      const e=+form.elements.entry.value,s=+form.elements.stop.value,t=+form.elements.target.value,out=document.querySelector('#pNetRR');if(!out)return;
      const typed=Math.floor(+form.elements.quantity?.value||0),risk=(+form.elements.accountValue.value||0)*(+form.elements.riskPct.value||0)/100;
      const q=typed>0?typed:(e>s?Math.floor(risk/(e-s)):0),mine=++seq;
      if(!(q>0&&t>e&&e>s&&s>0)){out.textContent='—';return}
      try{const r=await fetch('/api/costs/preview',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({quantity:q,entry:e,stop:s,target:t})}).then(x=>x.json());
        if(mine!==seq||!r.rr||r.rr.netRR==null){if(mine===seq)out.textContent='—';return}
        out.textContent=`1 : ${r.rr.netRR.toFixed(2)}`;out.title=`${q}주 기준 · 목표가 매도 비용 $${money(r.rr.costAtTarget)} · 손절가 매도 비용 $${money(r.rr.costAtStop)}`}
      catch{out.textContent='—'}
    };
    form.addEventListener('input',()=>{clearTimeout(timer);timer=setTimeout(refresh,250)});refresh();
  }

  function addQuantity(){
    const form=document.querySelector('#tradeForm');if(!form||form.elements.quantity)return;
    const row=form.elements.target.closest('.row');
    row.insertAdjacentHTML('afterend',`<div class="row"><label>매수 수량 (주)<input name="quantity" type="number" min="1" step="1" placeholder="비우면 허용 수량으로 자동 계산"></label><div class="validation" id="qtyPreview" style="align-self:end">수량을 넣으면 손절 시 손실과 매수 금액을 보여 줍니다.</div></div>`);
    const show=()=>{
      const q=Math.floor(+form.elements.quantity.value),e=+form.elements.entry.value,s=+form.elements.stop.value,box=form.querySelector('#qtyPreview');
      if(!(q>0&&e>s&&s>0)){box.className='validation';box.textContent='수량을 넣으면 손절 시 손실과 매수 금액을 보여 줍니다.';return}
      const risk=(e-s)*q,cost=e*q,total=state.data?.metrics?.currentAssets||+form.elements.accountValue.value||0;
      box.className='validation'+(total&&risk/total*100>(+form.elements.riskPct.value||100)?' warn':'');
      box.textContent=`손절 시 손실 $${money(risk)}${total?` (계좌의 ${(risk/total*100).toFixed(2)}%)`:''} · 매수 금액 $${money(cost)}`;
    };
    form.addEventListener('input',show);show();
  }

  function setValue(form,name,value){if(form.elements[name]&&value!==undefined&&value!==null&&value!=='')form.elements[name].value=value}

  function apply(p){
    if(!p)return;
    if(!state.data){setTimeout(()=>apply(p),200);return}
    window.__pulsePending=null;
    switchView('planner');
    const form=document.querySelector('#tradeForm');if(!form)return;
    const fix=x=>typeof x==='number'?x.toFixed(2):x;
    setValue(form,'ticker',p.ticker);
    setValue(form,'entry',fix(p.entry));setValue(form,'stop',fix(p.stop));setValue(form,'target',fix(p.target));
    const stage=p.stage!=null?` · Stage ${p.stage}`:'',when=p.session?` · ${p.session}`:'';
    setValue(form,'thesis',`${p.strategy||''}${stage}${when} 분석 계획에서 가져옴`.trim());
    setValue(form,'notes','진입가는 분석 화면의 가정 진입가(예상값)입니다. 실제 체결가에 맞춰 고치세요.');
    // Tick a strategy chip whose label matches the strategy name; otherwise the name stays in the thesis.
    const name=(p.strategy||'').toLowerCase().replace(/\s+/g,'');
    let matched=false;
    if(name)form.querySelectorAll('input[name="evidence"]').forEach(input=>{
      const label=input.value.toLowerCase().replace(/\s+/g,'');
      if(label&&(label===name||name.startsWith(label)||label.startsWith(name))){input.checked=true;matched=true}
    });
    form.dispatchEvent(new Event('input',{bubbles:true}));
    form.elements.entry.focus();form.elements.entry.select();
    toast(matched?'분석 계획을 불러왔어요. 값을 확인한 뒤 저장하세요.':'분석 계획을 불러왔어요. 전략 칩은 직접 골라 주세요.');
  }
  window.PulseDeskPlan=apply;
  if(window.__pulsePending)apply(window.__pulsePending);
}

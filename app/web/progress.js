"use strict";

function stageElapsed(link, now) {
  if (!link?.stage || !Number.isSafeInteger(link.stage_since) || !Number.isSafeInteger(now)) return "";
  const s=now-link.stage_since;
  if(s<1) return "";
  return " · "+(s>=60 ? Math.floor(s/60)+"m "+s%60 : s)+"s";
}

// Always scope percentages to one radio record. A wallet transfer can use
// several records and several calls whose number is unknown in advance.
function showTransfer(box, data, submitting=false) {
  const stages = {
    register:"Registering Ark outputs", deliver:"Delivering payment", mailbox:"Checking mailbox",
    cosign:"Requesting Ark signature", chain:"Checking the chain", ark:"Contacting Ark",
    lightning:"Processing Lightning", renew:"Renewing Ark outputs"
  };
  const links=["a","b"].map(side=>data?.[side]?.transport)
    .map(t=>t && Math.abs(data.now-t.at)<12 ? t : null);
  const waiting=links.some(t=>t && t.status!=="hybrid");
  const reports=["a","b"].filter(k=>Math.abs(data?.now-data?.[k]?.as_of)<16);
  const recovering=["a","b"].some(k=>data?.[k]?.payments?.some(p=>p.state==="recovering")
    && (reports.includes(k) || links[k==="a"?0:1]?.stage));
  const confirming=reports.length===2 && reports.some(k=>data[k].payments?.some(p=>
    (p.state==="sent" || p.state==="submitted") && data.now-p.updated<900 &&
    data[k==="a"?"b":"a"].payments?.some(q=>q.id===p.id && q.kind===p.kind &&
      q.sats===p.sats && q.expires===p.expires && q.role==="receive" && q.state!=="received")));
  const current=links.map((t,i)=>({i,f:t?.flight})).filter(({f})=>f &&
    [f.acked,f.total,f.retries].every(Number.isSafeInteger) &&
    f.total>=1 && f.total<=1024 && f.acked>=0 && f.acked<=f.total && f.retries>=0 &&
    (f.acked<f.total || Math.abs(data.now-f.at)<5))
    .sort((a,b)=>Number(a.f.acked===a.f.total)-Number(b.f.acked===b.f.total) || b.f.at-a.f.at)[0];
  const active=links.find(t=>t?.stage);
  const stage=active?.stage;
  const operation=Object.hasOwn(stages, stage) ? stages[stage] : "";
  box.hidden=!data || !(current || waiting || operation || recovering || submitting || confirming);
  if (box.hidden) return;
  if (!box.firstElementChild) {
    box.classList.add("air");
    box.innerHTML='<div class="phase"><b role="status"></b><strong></strong></div>'+
      '<progress aria-label="Radio packets acknowledged in this block"></progress><small></small>';
  }
  const bar=box.querySelector("progress");
  const phase=waiting ? "Pairing radios" : recovering ? "Recovering payment" :
    operation || (current ? "Radio transfer" : confirming ? "Checking wallet receipts" : "Waiting for station");
  box.querySelector("b").textContent=phase+(phase===operation?stageElapsed(active,data.now):"");
  let detail=waiting ? "Establishing a secure link…" : "Waiting for a response…";
  let percent="";
  if (current) {
    const {acked,total,retries}=current.f;
    bar.max=total;
    bar.value=acked;
    percent=Math.round(100*acked/total)+"%";
    detail=(current.i===0?"A → B":"B → A")+" · "+acked+"/"+total+
      " packets acknowledged in this block"+(retries?" · "+retries+(retries===1?" retry":" retries"):"");
  } else {
    bar.removeAttribute("value");
  }
  box.querySelector("strong").textContent=percent;
  box.querySelector("small").textContent=detail;
}

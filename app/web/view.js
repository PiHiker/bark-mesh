"use strict";
const byId = id => document.getElementById(id);
const esc = s => String(s).replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;")
  .replaceAll('"', "&quot;").replaceAll("'", "&#39;");
const icon = name => `<svg aria-hidden="true"><use href="#${name}"/></svg>`;
const num = n => Number.isFinite(n) ? n.toLocaleString("en-US") : "—";
const time = at => new Date(at * 1000).toLocaleTimeString([], {hour12:false});
const stamp = at => new Date(at * 1000).toLocaleString();
const keys = ["a","b"];
const kinds = {send:"Direct send", gift:"Gift drop", request:"Request"};
const states = {offered:"Offered",available:"For pickup",requested:"Requested",review:"For review",
  waiting:"Waiting",claiming:"Claiming",uncertain:"Check wallet",submitted:"Submitted",sent:"Sent",
  received:"Received",failed:"Failed",abandoned:"Tracking cleared",expired:"Expired",sending:"Sending",recovering:"Recovering"};
let data, mode = "payments", expanded = null, offline = false;
const fresh = station => walletReport(station, data.now, offline).fresh;

function station(side, network) {
  const s = data[side];
  const report=walletReport(s,data.now,offline);
  const alive=report.fresh;
  const rx = s?.events.find(event => event.direction === "rx");
  const name = s ? "Station "+side.toUpperCase() : "No report";
  const sum = state => s?.payments.filter(p=>p.state===state).reduce((n,p)=>n+p.sats,0);
  const relay = s?.transport;
  const role = network[side];
  const renewal=s?.renewal;
  const renewed=renewal?.state==="renewed" && Number.isSafeInteger(renewal.new_expiry);
  const renewalText=renewalSchedule(renewal) || (renewed?"Renewed · expires at block "+renewal.new_expiry:
    renewal?.reason==="transaction-too-large"?"Funding transaction too large · review renewal":
    renewal?.state==="expired"?"Replacements expired · check wallet":
    renewal?.state==="review"?"Review renewal":renewal?.state==="pending"?"Awaiting renewal":
    renewal?.state==="rejected"?"Renewal rejected":renewal?.state==="abandoned"?"Renewal tracking cleared":
    ["checking","submitting"].includes(renewal?.state)?"Checking submission":
    renewal?.state==="changed"?"Outputs changed · check schedule":
    renewal?.auto_enabled?"Automatic renewal enabled":"No renewal tracked");
  const signal = rx ? `${num(rx.rssi)} dBm · ${num(rx.snr)} dB SNR` : "No recent packets";
  const external=s?.external?.[0];
  const states={sent:"Sent",received:"Received",waiting:"Awaiting credit",sending:"Sending",
    submitted:"Checking debit",failed:"Failed",abandoned:"Tracking cleared",uncertain:"Check history"};
  const outside=external?"External Ark · "+(states[external.state]||"Check history")+
    (external.sats?" "+num(external.sats)+" sats":""):"";
  byId(side).innerHTML = `<div class="station"><b class="${side}">${side.toUpperCase()}</b>${role}
    <span class="dot ${alive ? "ok":""}" title="${alive?"Current report":"Stale report"}"></span></div>
    <h2>${esc(name)}</h2><div class="amount">${num(s?.balance)} <small>sats</small></div>
    ${s?.pending_round>0?`<div class="detail">${num(s.pending_round)} sats in a round</div>`:""}
    <div class="detail reportAge ${alive?"current":"delayed"}">${esc(report.label)}</div>
    <div class="detail" title="Payments between the paired stations">Peer · Sent ${num(sum("sent"))} · Received ${num(sum("received"))}</div>
    ${outside?`<div class="detail">${esc(outside)}</div>`:""}
    ${s?.pending_debits>0?`<div class="detail">Pending debits · ${num(s.pending_debits)} · Do not resend</div>`:""}
    <div class="detail">${esc(renewalText)}</div>
    <div class="detail" title="Last received packet">${icon("signal")} ${signal}</div>
    <div class="detail">${relay ? num(relay.tx_packets)+" TX · "+num(relay.rx_packets)+" RX · "+num(relay.retries)+(relay.retries===1?" retry":" retries") :
      (s?.paired ? "Peer paired" : "Waiting for peer")}</div>`;
}

function payments() {
  const groups = new Map();
  for (const side of keys) {
    for (const p of data[side]?.payments || []) {
      if (!/^[a-f0-9]{8}$/.test(p.id) || !Object.hasOwn(kinds,p.kind)) continue;
      const from = p.role === "pay" ? side : (side === "a" ? "b" : "a");
      const key = [p.id,p.kind,p.sats,p.expires,from].join("-");
      const row = groups.get(key) || {id:p.id,kind:p.kind,from,to:from==="a"?"b":"a",
        sats:p.sats,expires:p.expires,updated:0};
      row[side] = p;
      row.updated = Math.max(row.updated,p.updated);
      groups.set(key,row);
    }
  }
  return [...groups.values()].sort((a,b) => b.updated-a.updated).map(p => {
    const payer = p[p.from]?.state, receiver = p[p.to]?.state;
    p.done = payer === "sent" && receiver === "received";
    p.status = p.done ? "Verified" : [payer,receiver].includes("recovering") ? states.recovering : states[[payer,receiver].find(s =>
      ["uncertain","failed","abandoned","sent","received","submitted","sending","expired"].includes(s)) ||
      (p.kind==="request" ? payer||receiver : receiver||payer)] || "Pending";
    return p;
  });
}

function externalTransfer(p) {
  const incoming=p.role==="receive";
  const route=externalRoute(data,p.side,incoming).map(hop=>hop==="A" || hop==="B" ?
    `<b class="${hop.toLowerCase()}">${hop}</b>` : `<span>${hop}</span>`).join(" → ");
  const done=p.state===(incoming?"received":"sent");
  const label=done?(incoming?"Received":"Debit verified"):
    p.state==="waiting"?"Awaiting credit":states[p.state] || "Check history";
  return `<div class="row external">
    <span class="type"><i class="${incoming?"request":"send"}">${icon(incoming?"request":"send")}</i>External Ark</span>
    <span class="route" title="Current station route">${route}</span>
    <span class="value">${num(p.sats)} <small>sats</small></span>
    <span class="pill ${done?"ok":""}">${done?icon("check"):""}${esc(label)}</span>
    <span class="time" title="${stamp(p.updated)}">${time(p.updated)}</span></div>`;
}

function transfer(p) {
  if (p.kind==="external") return externalTransfer(p);
  const badge = side => `<b class="${side}">${side.toUpperCase()}</b>`;
  const open = expanded === p.id;
  const detail = side => {
    const record = p[side];
    const movement = record?.movement == null ? "" : ` · Bark movement #${num(record.movement)}`;
    return `Station ${side.toUpperCase()} &nbsp; ${states[record?.state] || "Awaiting report"}${movement}`;
  };
  const extra = p.done ? "Both Bark histories verified"+verificationTime(p[p.from],p[p.to],data.preview)+"." :
    p.status===states.recovering ? "Checking the original payment automatically. Do not send again." :
    (p.kind==="request"?"Request deadline ":"Offer deadline ") + stamp(p.expires) +
      ". Check both wallet histories before retrying.";
  return `<button class="row" data-ref="${p.id}" aria-expanded="${open}">
    <span class="type"><i class="${p.kind}">${icon(p.kind)}</i>${kinds[p.kind]}</span>
    <span class="route">${badge(p.from)} → ${badge(p.to)}</span>
    <span class="value">${num(p.sats)} <small>sats</small></span>
    <span class="pill ${p.done?"ok":""}">${p.done?icon("check"):""}${p.status}</span>
    <span class="time" title="${stamp(p.updated)}">${time(p.updated)}</span>
    <span class="chev">${icon("open")}</span></button>
    ${open?`<div class="explain">Reference ${p.id} · ${stamp(p.updated)}<br>
    ${detail(p.from)}<br>${detail(p.to)}<br>${extra}</div>`:""}`;
}

function packet(p) {
  return `<div class="row log"><span>${time(p.at)}</span><span>${p.side.toUpperCase()} · ${esc(p.direction.toUpperCase())}</span>
    <span>${esc(p.event)}${p.ref ? " · "+esc(p.ref):""}</span><span>${p.bytes ? num(p.bytes)+" B":"—"}</span>
    <span>${p.rssi==null?"—":num(p.rssi)+" dBm"}</span><span>${p.snr==null?"—":num(p.snr)+" dB"}</span></div>`;
}

function entries(rows) {
  const radio = mode === "radio";
  const selected = radio ? byId("station").value : byId("filter").value;
  byId("station").hidden = !radio;
  byId("filter").hidden = radio;
  byId("payments").setAttribute("aria-pressed",!radio);
  byId("radio").setAttribute("aria-pressed",radio);
  const headings = radio ? ["Time","Station","Event","Payload","RSSI","SNR"] :
    ["Type","Route","Amount","Status","Updated",""];
  const filtered = radio ? radioLog(data,selected).map(packet) :
    rows.filter(p=>!selected || p.kind === selected).map(transfer);
  const out = byId("entries");
  const html = `<div class="row head ${radio?"log":""}">${headings.map(h=>"<span>"+h+"</span>").join("")}</div>` +
    (filtered.join("") || '<div class="empty">No matching activity yet</div>');
  if (html !== out.lastView) {
    const focus = document.activeElement?.dataset.ref;
    out.innerHTML = html;
    out.lastView = html;
    if (focus) out.querySelector(`[data-ref="${focus}"]`)?.focus({preventScroll:true});
  }
}

function render() {
  if (!data) return;
  showTransfer(byId("transfer"), offline ? null : data);
  const network=networkState(data,!offline);
  showNetwork(network,byId("pair"),data);
  keys.forEach(side=>station(side,network));
  const alive = keys.every(k=>fresh(data[k]));
  const funded = keys.every(k=>Number.isFinite(data[k]?.balance));
  byId("live").className = alive ? "ok":"";
  byId("live").textContent = alive ? "Live":"Stale";
  const hybrid=network.hybrid;
  const waiting=keys.filter(k=>!Number.isFinite(data[k]?.balance));
  const starting=waiting.length===1 && walletStarting(data[waiting[0]],data.now);
  if (offline) byId("live").textContent="Offline";
  else if(starting) byId("live").textContent="Starting";
  else if (hybrid && !alive) byId("live").textContent="Updating";
  byId("warning").hidden = alive && funded;
  byId("warning").textContent = offline ? "Can't reach the dashboard. Retrying automatically." :
    starting ? (hybrid ? "Radio connected. Waiting for the wallet’s first balance." :
      "Waiting for the secure radio link before starting the wallet.") :
    hybrid && !alive ? "Radio active. Balances marked “Last report” can change while the wallet updates. Wait for both receipts before retrying." :
    !alive ? "A station report is missing or stale. Values may be out of date." :
    "A wallet is unavailable. Check its station before sending.";
  const rows = payments();
  const events = keys.flatMap(side=>(data[side]?.events||[]).map(e=>({...e,side}))).sort((a,b)=>b.at-a.at);
  const stats = [
    ["Combined spendable",alive && funded ? data.a.balance+data.b.balance : null,"sats"],
    ["Verified peer transfers",rows.filter(p=>p.done).length,""],
    ["Ready for pickup",rows.filter(p=>p[p.to]?.state === "available" && p.expires > data.now).length,""],
    ["Recent packets received",events.filter(e=>e.direction === "rx").length,""]
  ];
  byId("summary").innerHTML = stats.map(([label,value,unit])=>
    `<div class="metric">${label}<b>${num(value)} <small>${unit}</small></b></div>`).join("");
  const external=keys.flatMap(side=>(data[side]?.external||[]).map(p=>({...p,side,kind:"external"})));
  entries([...rows,...external].sort((a,b)=>b.updated-a.updated));
  byId("updated").textContent = "Updated " + time(data.now);
}

async function refresh() {
  const button = byId("refreshNow");
  if (button.disabled) return;
  button.disabled = true;
  try {
    const response = await fetch("/api/status",{headers:previewHeaders(),signal:AbortSignal.timeout(6000)});
    if (!response.ok) throw Error();
    data = await response.json();
    offline = false;
  } catch {
    offline = true;
    if (!data) {
      byId("live").textContent = "Offline";
      byId("warning").hidden = false;
      byId("warning").textContent = "Can't reach the dashboard. Retrying automatically.";
    }
  } finally {
    button.disabled = false;
  }
  render();
}
for (const tab of ["radio","payments"]) byId(tab).onclick = () => { mode = tab; render(); };
byId("filter").onchange = byId("station").onchange = render;
byId("refreshNow").onclick = refresh;
byId("entries").onclick = e => {
  const id = e.target.closest("[data-ref]")?.dataset.ref;
  if (id) { expanded = id === expanded ? null : id; render(); }
};
refresh();
setInterval(refresh,3000);

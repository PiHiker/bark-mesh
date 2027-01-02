"use strict";

// Both station journals use the same host clock. Keep older records and
// simulations without usable timestamps out of real timing measurements.
function verificationSeconds(payer, receiver, preview) {
  if (preview || payer?.state!=="sent" || receiver?.state!=="received") return null;
  const start=payer.started;
  if (![start,payer.updated,receiver.updated].every(Number.isSafeInteger) ||
      start<=0 || Math.min(payer.updated,receiver.updated)<start) return null;
  return Math.max(payer.updated,receiver.updated)-start;
}

// A matching amount or a balance change cannot identify the invoice on screen.
function watchedInvoiceStatus(review, receipt, preview) {
  if (typeof review?.tag!=="string" || !/^[a-f0-9]{32}$/.test(review.tag) ||
      receipt?.tag!==review.tag || !Number.isSafeInteger(review.sats) ||
      review.sats<1 || review.sats>100) return "";
  const path=receipt.path==="mailbox"?"mailbox":receipt.path==="wallet"?"full sync":null;
  const timing=!preview && path && Number.isSafeInteger(receipt.ms) && receipt.ms>=0 ?
    " Alert to confirmation · "+(receipt.ms<100?"under 0.1":(receipt.ms/1000).toFixed(1))+" s via "+path+"." : "";
  return (preview?"Simulated ":"")+review.sats+"-sat invoice settled."+timing;
}

function verificationTime(payer, receiver, preview) {
  const seconds=verificationSeconds(payer,receiver,preview);
  if (seconds===null) return "";
  return seconds ? " in "+seconds+" s" : " in under 1 s";
}

function externalRoute(data, side, incoming) {
  const peer=side==="a"?"b":"a";
  const path=[side.toUpperCase()];
  if (data[side]?.transport?.role==="offline" && data[peer]?.transport?.role==="gateway")
    path.push(peer.toUpperCase());
  if (data.egress==="tor") path.push("Tor");
  path.push("Ark");
  return incoming ? path.reverse() : path;
}

function radioLog(data, selected="") {
  const rows=[];
  for (const side of ["a","b"]) {
    if (selected && side!==selected) continue;
    let previous;
    for (const event of data[side]?.events || []) {
      const local=event.direction==="lab" && ["Balance failed (Barkd wallet/ark-info HTTP 404)",
        "Balance failed (ConnectionRefusedError)"].includes(event.event);
      if (local && previous && previous.oldest-event.at>=0 && previous.oldest-event.at<=15) {
        previous.oldest=event.at;
        previous.event="Local wallet not ready · "+(++previous.count)+" checks";
        continue;
      }
      const row={...event,side};
      rows.push(row);
      previous=local?Object.assign(row,{count:1,oldest:event.at}):null;
    }
  }
  return rows.sort((a,b)=>b.at-a.at).slice(0,25);
}

function relayOnly(station) {
  return station?.relay_only===true && station.transport?.role==="gateway" && station.balance===null;
}

function walletStarting(station, now) {
  if (station?.transport?.role!=="offline" || Number.isFinite(station.balance)) return false;
  // Newest events come first. A persistent error overrides any startup grace.
  for (const {event,at} of station.events || []) {
    if (event==="Local wallet ready" || event?.startsWith("Balance failed")) return false;
    if (event==="Waiting for local wallet startup" || event==="Station started")
      return now>=at && now-at<(event==="Station started"?420:120);
  }
  return false;
}

function walletReport(station, now, offline) {
  if (!Number.isFinite(station?.as_of)) return {fresh:false,label:"Waiting for report"};
  const age=now-station.as_of;
  const last="Last report · ";
  if (offline || !Number.isFinite(age) || age < 0)
    return {fresh:false,label:offline?"Last report · offline":"Check station clock"};
  const delay=age<60?age+"s":Math.floor(age/60)+"m "+(age%60)+"s";
  return {fresh:age<16,label:(age<16?"Report · ":last)+delay+" ago"};
}

// Roles describe the configured route. Only fresh radio reports can light up
// the mesh. An Internet icon by itself is never a reachability test.
function networkState(data, online) {
  const sides = ["a", "b"];
  const stations = sides.map(k=>data[k]);
  const links = stations.map(s=>s?.transport);
  const roles = links.map(t=>t?.role);
  const direct = stations.every(s=>s?.profile==="direct" && s.transport?.role==="direct");
  const gateway = roles.includes("offline") && roles.includes("gateway");
  const recent = at=>online && Number.isFinite(at) && Math.abs(data.now-at)<12;
  const hybrid = (gateway || direct) && links.every(t=>recent(t.at) && t.status==="hybrid");
  const pairing = links.some(t=>recent(t?.at) && t.status==="pairing");
  const connected = hybrid;
  const mode = !online ? "Dashboard offline" : hybrid ? "Hybrid TLS 1.3" :
    pairing ? "Pairing radios…" : "Check secure link";
  const uplink = data.egress==="direct" ? "Mesh + Internet" : "Mesh + Tor";
  const labels = roles.map(role=>direct || role==="gateway" ? uplink :
    role==="offline" ? "Mesh only" : "Route unknown");
  const route = direct ? "direct" : !gateway ? "unknown" : roles[1]==="gateway" ? "right" : "left";
  const transfer = links.findIndex(t=>t?.flight && t.flight.acked<t.flight.total);
  const flow = !hybrid || transfer<0 ? "" : transfer===0 ? "forward" : "reverse";
  const walletMode=direct?"Mesh mode":gateway?"Gateway mode":"Route unknown";
  return {a: labels[0], b: labels[1], route, connected, hybrid, mode, flow, walletMode};
}

const symbols = {
  radio: '<path d="m8 21 4-10 4 10m-6-4h4M7 5a6 6 0 0 0 0 8M17 5a6 6 0 0 1 0 8M4 2a10 10 0 0 0 0 14M20 2a10 10 0 0 1 0 14"/><circle cx="12" cy="9" r="1.5" fill="currentColor"/>',
  router: '<rect x="2" y="13" width="20" height="7" rx="2"/><path d="M4 13V6m16 7V6M6 16.5h.1m3 0h.1m5 0H17M8 5q4-3 8 0M10 8q2-1.5 4 0m-2 2.4h.1"/>',
  globe: '<circle cx="12" cy="12" r="10"/><ellipse cx="12" cy="12" rx="4.5" ry="10"/><path d="M2 12h20M4.5 5.5q7.5 3 15 0M4.5 18.5q7.5-3 15 0"/>',
  lock: '<rect x="5" y="10" width="14" height="11" rx="3"/><path d="M8 10V7a4 4 0 1 1 8 0v3m-4 5v1"/>'
};

function networkIcon(name) {
  return `<svg viewBox="0 0 24 24" aria-hidden="true">${symbols[name]}</svg>`;
}

function previewHeaders() {
  return sessionStorage.getItem("bm-preview")==="mainnet" ? {"X-Preview-Network":"mainnet"} : {};
}

function detailsDialog(id, title) {
  const panel=document.createElement("dialog");
  panel.className="details";
  panel.id=id;
  panel.setAttribute("aria-label",title);
  panel.innerHTML='<button type="button" aria-label="Close">×</button><h2>'+title+'</h2><div></div>';
  panel.querySelector("button").onclick=()=>panel.close();
  document.body.append(panel);
  return panel;
}

function mailboxHealth(link) {
  const valid=n=>Number.isSafeInteger(n) && n>=0;
  const lines=[];
  const timing=link?.mailbox_timing, cache=link?.prefetch, proof=link?.mailbox_compression;
  if (timing && valid(timing.wakeups) && valid(timing.credited_wakes)) {
    const elapsed=valid(timing.last_credit_ms)?
      " · Last wake to verified credit "+(timing.last_credit_ms/1000).toFixed(3)+" s":"";
    if (valid(timing.last_dispatch_us))
      lines.push("Last wake to station loop · "+(timing.last_dispatch_us/1000).toFixed(3)+" ms");
    lines.push("Wakeups "+timing.wakeups+" · With new credit "+timing.credited_wakes+elapsed);
  }
  if (cache && valid(cache.hits) && valid(cache.attempts) && cache.attempts>0)
    lines.push("Tor prefetch · "+cache.hits+" hits / "+cache.attempts+" attempts");
  if (valid(proof?.raw_bytes) && valid(proof.encoded_bytes) && proof.raw_bytes>0) {
    const codecs=["raw","deflate","lzma2","delta","compact","range_32","range_64","range_deflate",
      "combined_32","combined_64","combined_deflate"];
    const label=k=>k.replaceAll("_"," ");
    if (codecs.includes(proof.last)) {
      lines.push("Last mailbox reply · "+label(proof.last)+" · "+proof.raw_bytes+" → "+proof.encoded_bytes+" B");
      const counts=codecs.filter(k=>valid(proof.methods?.[k])).map(k=>label(k)+" × "+proof.methods[k]);
      if (counts.length) lines.push("This session · "+counts.join(" · "));
    }
  }
  return lines.length?"\n"+lines.join("\n"):"";
}

function stationHealth(side, link) {
  if (!Number.isSafeInteger(link?.retries) || !Number.isSafeInteger(link?.reconnects)) return "";
  const group=Number.isInteger(link.ack_window)&&link.ack_window>=2&&link.ack_window<=16?
    " · up to "+link.ack_window+" packets per ACK":"";
  const retries=link.retries===1?"1 retry":link.retries+" retries";
  const reconnects=link.reconnects===1?"1 reconnect":link.reconnects+" reconnects";
  const counts=[link.tx_packets,link.rx_packets,link.tx_bytes,link.rx_bytes];
  const volume=counts.every(n=>Number.isSafeInteger(n) && n>=0)?
    " · "+link.tx_packets+" TX / "+link.rx_packets+" RX · "+
    ((link.tx_bytes+link.rx_bytes)/1024).toFixed(1)+" KiB":"";
  const signal=Number.isFinite(link.rssi) && Number.isFinite(link.snr)?
    " · "+link.rssi+" dBm · SNR "+link.snr+" dB":"";
  const mismatch=Number.isSafeInteger(link.oversized_frames) && link.oversized_frames>0?
    " · "+link.oversized_frames+" oversized · check frame sizes on both stations":"";
  const protocol=[2,3].includes(link.protocol)?" · BarkMesh v"+link.protocol:"";
  const combined=link.piggyback===true && Number.isSafeInteger(link.bundled_acks) && link.bundled_acks>=0?
    " · "+link.bundled_acks+(link.bundled_acks===1?" combined ACK":" combined ACKs"):"";
  const busy=link.peer_busy===true?" · peer catching up":"";
  return side.toUpperCase()+volume+signal+" · "+retries+" · "+reconnects+group+protocol+combined+mismatch+busy+mailboxHealth(link);
}

function showNetwork(state, status, data) {
  const find=id=>document.getElementById(id);
  const map=find("network");
  const {route,connected,mode,flow,walletMode}=state;
  const main=data.network==="mainnet", chain=main?"Mainnet":"Signet";
  const tor=data.egress==="tor";
  const uplink=tor?"Tor proxy":"Direct Internet";
  const picker=find("chain");
  picker.disabled=false;
  picker.value=data.network;
  document.body.dataset.chain=data.network;
  find("routeNote").textContent=(data.preview?"Simulation · ":main?"Real bitcoin · ":"Test funds · ")+
      chain+" · "+(tor?"Tor only":"Direct Internet");
  picker.onchange=()=>{
    const selected=picker.value;
    if(data.preview) {
      sessionStorage.setItem("bm-preview",selected);
      location.reload();
      return;
    }
    picker.value=data.network;
    const panel=find("changeNetwork") || detailsDialog("changeNetwork","Change network");
    const profile=route==="direct"?"direct":"gateway";
    panel.querySelector("div").innerHTML=`<p>${chain} is still active. ${selected==="mainnet"?"Mainnet uses real bitcoin.":"Signet uses test funds."}
      Finish all payments and renewals first. On the host, stop the stack and select the separate wallet directories.</p>
      <pre>./bm compose down\n./bm network ${selected} ${profile}</pre>
      <p>Follow the setup guide for the selected wallets before starting both stations. The browser cannot restart services.</p>`;
    panel.showModal();
  };
  const node=(symbol,title,desc,accent="")=>`<span class="hop ${accent}"><i>${networkIcon(symbol)}</i>
    <strong>${title}</strong><small>${desc}</small></span>`;
  const one=route==="left"?"B":"A", two=one==="A"?"B":"A";
  const dual=route==="direct", unknown=route==="unknown";
  let graphic=node("radio","Station "+one,dual?"Own route":unknown?"Unknown":"Mesh only","rf")+
    node(dual?"radio":"router","Station "+two,dual?"Own route":unknown?"Unknown":"Gateway","second");
  if(!unknown) graphic+=node("lock",tor?"Tor proxy":"Direct",tor?"Remote DNS":"Internet","proxy")+
    node("globe",chain,"Ark + chain","services");
  const explanation=unknown?"Waiting for both station reports.":(dual?
    "Each wallet contacts Ark independently. Chat and payment notices cross the encrypted radio link.":
    "Station "+one+" signs locally. Station "+two+" relays requests and replies over the encrypted radio link.")+
    (tor?" The proxy resolves names through Tor with no direct fallback.":" Tor is disabled.")+
    " Both upstream services use TLS.";
  const summary=walletMode+". Station A, "+state.a+". Station B, "+state.b+". "+mode+".";
  map.dataset.mesh=connected?"up":"down";
  map.dataset.flow=route==="left" && flow?(flow==="forward"?"reverse":"forward"):flow;
  map.dataset.route=route;
  map.setAttribute("aria-label",summary+" Expand route");
  if (map.dataset.graphic!==graphic+walletMode) {
    map.dataset.graphic=graphic+walletMode;
    map.innerHTML='<span class="routeSummary">'+networkIcon("radio")+' '+walletMode+' ↗</span>'+
      '<strong class="walletMode">'+walletMode+' <span aria-hidden="true">↗</span></strong>'+
      '<span class="routeStack">'+graphic+'</span>';
    const panel=find("expandedRoute") || detailsDialog("expandedRoute","Payment route");
    panel.querySelector("h2").textContent=walletMode;
    panel.querySelector("div").innerHTML='<div class="routeStack">'+graphic+'</div>'+
      '<p>'+explanation+'</p><p id="linkHealth"></p><p>Both directions carry data. A radio acknowledgement does not confirm payment or Tor connectivity.</p>';
    map.onclick=()=>panel.showModal();
  }
  find("expandedRoute").dataset.mesh=map.dataset.mesh;
  find("expandedRoute").dataset.flow=map.dataset.flow;
  find("linkHealth").textContent=connected?["a","b"].map(k=>stationHealth(k,data[k].transport))
    .filter(Boolean).join("\n"):"";
  status.classList.toggle("ok", connected);
  if (status.textContent!==mode) status.innerHTML=(connected?networkIcon("lock"):"")+mode;
}

function renewalSchedule(info) {
  if (info?.state==="partial") {
    const {count,uncovered,expiry}=info;
    if (![count,uncovered,expiry].every(Number.isSafeInteger) ||
        uncovered<=0 || uncovered>=count || expiry<=0) return "Check partial renewal";
    return "Partial · "+(count-uncovered)+" of "+count+" scheduled · earliest expiry "+expiry;
  }
  if (info?.state!=="scheduled") return "";
  const height=info.scheduled_height;
  if (!Number.isSafeInteger(height) || !Number.isSafeInteger(info.expiry) ||
      height<=0 || height>=info.expiry) return "Check renewal schedule";
  return "Scheduled at block "+height+" · expires at "+info.expiry;
}

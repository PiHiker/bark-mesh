"use strict";
const $ = id => document.getElementById(id);
const other = side => side === "a" ? "b" : "a";
const esc = text => String(text).replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;");
const sats = n => (Number.isFinite(n) ? n.toLocaleString("en-US") : "—")+(n===1?" sat":" sats");
const clock = t => new Date(t*1000).toLocaleTimeString([], {hour:"2-digit",minute:"2-digit"});
const deadline = (record,what="Review") => Number.isSafeInteger(record?.expires) ?
  " "+what+" expires "+new Date(record.expires*1000).toLocaleString()+"." : "";
const label = k => "Station "+k.toUpperCase();
const currency = () => data?.network==="mainnet"?"Mainnet":"Signet";
const drafts = {a:"",b:""};
const icons = {send:"Direct send",gift:"Gift",request:"Request"};
const nonce = () => Array.from(crypto.getRandomValues(new Uint8Array(16)),n=>n.toString(16).padStart(2,"0")).join("");
let data, side="a", mode, pending, busy=false, online=false, lastView="", version=0, notice="", until=0;
let nextAction=0, reviewEnd=0, reportTime=0;

function reviewExpired(record) {
  return !!record && (!Number.isSafeInteger(record.expires) ||
    record.expires<=data.now+(performance.now()-reportTime)/1000);
}

function updateWait() {
  const wait=Math.max(0,Math.ceil((nextAction-performance.now())/1000));
  $("renew").disabled=busy || wait>0;
  if ($("btcDialog").open) {
    for(const b of $("btcDialog").querySelectorAll("[data-btc]")) b.disabled=busy || wait>0;
    const expired=reviewExpired(btcReview);
    if(expired) $("btcPay").disabled=true;
    $("btcPay").textContent=expired?"Review expired · review again":"Send Signet sats";
  }
  if ($("bolt").open) {
    for(const id of ["lnSend","lnReceive","lnCheck"]) $(id).disabled=busy;
    const delayed=wait>0 && lnMode!=="copy" && lnMode!=="settled";
    $("lnStatus").disabled=busy || delayed || lnMode!=="sync";
    $("lnSubmit").disabled=busy || delayed || (!$("lnConsent").hidden && !$("lnConfirm").checked);
    const expired=reviewExpired(lnReview);
    if(expired) $("lnSubmit").disabled=true;
    if(expired && lnMode==="copy") {
      if($("lnText").value) {
        receiveQR($("lnText"),false);
        $("lnText").value="";
        $("lnText").hidden=true;
        $("lnHelp").textContent="If payment started, choose Check to verify settlement before requesting another invoice.";
        $("lnResult").textContent="";
      }
      $("lnSubmit").textContent="Invoice expired";
    } else {
      $("lnSubmit").textContent=expired?"Review expired · close and review again":delayed?"Wait "+wait+"s":$("lnSubmit").dataset.label;
    }
  }
  if($("outside").open) {
    updateInbox(wait);
    for(const name of ["arkCheck","arkReceive","arkSubmit"])
      $(name).disabled=busy || (wait>0 && !(name==="arkSubmit" && arkMode==="receive"));
    if(!$("arkConsent").hidden && !$("arkConfirm").checked) $("arkSubmit").disabled=true;
    const expired=reviewExpired(review);
    if(expired) $("arkSubmit").disabled=true;
    $("arkSubmit").textContent=expired?"Review expired · close and review again":wait && arkMode!=="receive"?"Wait "+wait+"s":$("arkSubmit").dataset.label;
  }
  const dialog=$("dialog");
  if(!dialog.open || mode==="pair" || mode==="status") return;
  const remaining=Math.max(0,Math.floor((reviewEnd-performance.now())/1000));
  const timed=!$("reviewTime").hidden;
  if(timed) {
    $("reviewTime").textContent=remaining?
      (mode==="renew"?"Approval":"Request")+" expires in "+Math.floor(remaining/60)+":"+String(remaining%60).padStart(2,"0"):
      mode==="renew"?"Approval expired. Close and review again.":"Request expired.";
  }
  const button=$("submit");
  button.disabled=busy || wait>0 || (timed && !remaining);
  button.textContent=wait?"Wait "+wait+"s":button.dataset.label;
}

function tell(message) {
  notice=message;
  until=Date.now()+5000;
  $("note").textContent=message;
}
function switchTo(k) {
  if (busy || !data) return;
  drafts[side]=$("body").value;
  side=k;
  $("body").value=drafts[k];
  lastView="";
  until=0;
  render();
}
function line(mine,at,html,detail,sender) {
  const who = sender || (mine ? "You" : label(other(side)));
  return `<div class="line ${mine?"mine":""}"><div class="bubble">${html}</div><small>${esc(who)} · ${clock(at)} · ${esc(detail)}</small></div>`;
}
function requestCard(p,match) {
  const mine=p.role==="receive", payer=mine?match:p, receiver=mine?p:match;
  const expired=p.expires<=data.now || payer?.state==="expired" || receiver?.state==="expired";
  const waiting=["requested","expired"].includes(receiver?.state);
  const otherName=label(other(side));
  let status=mine?"Waiting for "+otherName:"Needs approval";
  let op="", button="", deadline="";
  if (receiver?.state==="received") status="Received · checking payment";
  else if ([payer?.state,receiver?.state].includes("recovering")) status="Checking receipt…";
  else if (payer?.state==="sent") status="Paid · waiting for receipt";
  else if (payer?.state==="uncertain") status="Check Monitor before retrying";
  else if (["submitted","sending"].includes(payer?.state)) status="Payment in progress";
  else if (expired) status="Request expired";
  else {
    deadline=`<span class="deadline">Approve by ${clock(p.expires)}</span>`;
    if(p.sats>100) status="Review in terminal";
    else if(!mine && p.state==="review") {
      op="approve"; button="Review & pay";
    } else if(mine && payer?.state==="review") {
      op="switch"; button="Switch to "+otherName+" →";
    } else if(mine && !payer && data.now-p.updated>=15) {
      op="resend-request"; button="Resend request";
    }
  }
  if(mine && waiting && p.sats<=100 && (payer?.state==="sent" || expired)) {
    op="check-receipt"; button="Check receipt";
  }
  if(data.b?.relay_only && !(side==="a" && op==="check-receipt")) return {status,action:""};
  const action=op?`<button data-id="${p.id}" data-op="${op}">${esc(button)}</button>`:"";
  return {status,action:deadline+action};
}
function payment(p,peer) {
  if (!Object.hasOwn(icons,p.kind) || !/^[a-f0-9]{8}([a-f0-9]{24})?$/.test(p.id)) return "";
  const me = p.role==="pay";
  const mine = p.kind==="request" ? !me : me;
  const match=peer.payments.find(x=>x.id===p.id && x.sats===p.sats && x.kind===p.kind &&
    x.expires===p.expires && x.role!==p.role);
  const verified = (me ? p : match)?.state==="sent" && (me ? match : p)?.state==="received";
  const names={offered:"On the way",available:"Ready for pickup",review:"Needs approval",
    requested:"Awaiting approval",claiming:"Picking up",waiting:"Waiting for payment",
    submitted:"Checking receipt",sending:"Sending",received:"Received",sent:"Sent",
    recovering:"Checking original payment…",uncertain:"Check Monitor",expired:"Expired"};
  let status = verified ? "✓ Verified" : names[p.state] || "Pending";
  if (verified) status+=verificationTime(me?p:match,me?match:p,data.preview);
  if (match?.state==="recovering") status=names.recovering;
  let action="";
  if ((me?p:match)?.state==="abandoned") {
    status="Tracking cleared · do not resend";
  } else if ((me?p:match)?.state==="failed") {
    status=me?"Payment failed · ask for a fresh address":"Payment failed · use a fresh address";
  } else if (!verified && p.kind==="request") {
    ({status,action}=requestCard(p,match));
  } else if (!data.b?.relay_only && !verified && p.expires>data.now && p.sats<=100) {
    if (p.state==="available") {
      action=`<button data-id="${p.id}" data-op="pickup">Pick up gift</button>`;
    } else if (match?.state==="available" && mine) {
      status = "Ready for pickup";
      action=`<button data-op="switch">Switch to ${esc(label(other(side)))} →</button>`;
    }
  }
  const desc = verified ? (me ? "Sent":"Received")+(p.kind==="gift"?" gift":p.kind==="request"?" · Request":"") : icons[p.kind];
  const card=`<div class="pay"><i class="${p.kind}"><svg><use href="#i-${p.kind}"/></svg></i><b>${sats(p.sats)}</b><span>${desc}</span>${action}</div>`;
  return line(mine,p.updated,card,status);
}
function walletTools() {
  const relay=data.b?.relay_only===true;
  const noWallet=relay && side==="b";
  for(const id of ["send","request","gift"]) $(id).hidden=relay;
  $("renew").hidden=noWallet;
  $("ark").hidden=noWallet || !["signet","mainnet"].includes(data.network);
  if(relay) return noWallet ? "Chat with Station A. This gateway has no wallet." :
    "Chat with the gateway or use Ark to send and receive.";
  return "Send a message, request a payment or drop a gift.";
}
function render() {
  if (!data) return;
  const empty=walletTools();
  $("btc").hidden=data.network!=="signet" || !data[side]?.onchain_enabled || relayOnly(data[side]);
  showTransfer($("btcProgress"),busy && $("btcDialog").open && online?data:null,busy);
  $("ln").hidden=!data[side]?.lightning_enabled || relayOnly(data[side]);
  if (online && data.unlocked && $("bolt").open && lnMode==="copy" &&
      side===lnSide && data.network===lnNetwork) {
    const result=watchedInvoiceStatus(lnReview,data[side]?.lightning_receipt,data.preview);
    if(result) {
      lnMode="settled";
      lnReview=null;
      receiveQR($("lnText"),false);
      $("lnText").value="";
      $("lnText").hidden=true;
      $("lnHelp").textContent="Bark confirmed this invoice.";
      $("lnResult").textContent=result;
      $("lnSubmit").dataset.label="Done";
    }
  }
  const autoCheck=!!data[side]?.lightning_auto?.checking;
  $("ln").textContent=autoCheck?"Checking Lightning…":"Lightning";
  showTransfer($("lnProgress"),(busy || autoCheck) && $("bolt").open && online?data:null,busy || autoCheck);
  showTransfer($("arkProgress"), busy && $("outside").open && online?data:null,busy);
  const submitting=busy && $("dialog").open && mode!=="pair";
  showTransfer($("transfer"), online && !submitting ? data : null);
  showTransfer($("pendingTransfer"), online && submitting ? data : null, submitting);
  const network=networkState(data,online);
  showNetwork(network,$("link"),data);
  $("chain").disabled=busy;
  updateWait();
  const renewal=data[side].renewal?.state;
  $("renew").textContent=renewal==="expired"?"Check expiry":renewal==="renewed"?"Renewed ✓":
    renewal==="partial"?"Partial renewal":renewal==="scheduled"?"Scheduled":
    ["pending","submitting","checking","review"].includes(renewal)?"Check renewal":"Renew funds";
  $("renew").title=renewalSchedule(data[side].renewal) ||
    (data[side].renewal?.auto_enabled?"Automatic Signet renewal enabled":"Review renewal");
  const hybrid=network.hybrid;
  let ready=network.connected, updating=false;
  for (const k of ["a","b"]) {
    const s=data[k];
    $(k).setAttribute("aria-pressed",k===side);
    $(k).querySelector("span").textContent=label(k);
    $(k).querySelector("em").textContent=network[k];
    const good=online && s.as_of && Math.abs(s.as_of-data.now)<16;
    if (relayOnly(s)) {
      $(k).querySelector("small").textContent="Relay only";
      if (!good && hybrid) updating=true;
      if (!good || !s.paired) ready=false;
      continue;
    }
    if (!good && hybrid) updating=true;
    $(k).querySelector("small").textContent=good?sats(s.balance):
      Number.isFinite(s.balance)?"Last "+sats(s.balance):hybrid?"Updating…":"Stale";
    if (s.pending_round>0) $(k).querySelector("small").textContent+=" · "+sats(s.pending_round)+" in a round";
    if (!good || !s.paired) ready=false;
  }
  $("lock").textContent=data.unlocked?"Lock":"Unlock";
  $("body").placeholder="Message "+label(other(side));
  const own=data[side], peer=data[other(side)];
  const items=own.payments.map(p=>({at:p.updated,html:payment(p,peer)}));
  for(const x of own.onchain||[]) {
    const state={submitted:"Submitted · awaiting confirmation",confirmed:"Confirmed",sending:"Submitting",
      pending:"Pending in Bark · do not resend",settled:"Ark settled · mining unverified",
      abandoned:"Tracking cleared · do not resend",failed:"Failed · no Ark debit"}[x.state]||"Check Bark · do not resend";
    items.push({at:x.updated,html:line(true,x.updated,"Bitcoin · "+sats(x.sats),state,x.source==="ark"?"From Ark":"On-chain")});
  }
  for(const x of own.lightning||[]) {
    const state={abandoned:"Tracking cleared · do not resend",paid:"Paid",failed:"Failed · funds recovered",settled:"Settled",sending:"Submitting",pending:"Settlement pending",
      "revocable-htlcs":"Payment failed · recovery pending","revocation-stuck":"Recovery stuck · check Bark now",
      uncertain:"Check Bark · do not resend",waiting:"Awaiting settlement"}[x.state]||"Check status";
    items.push({at:x.updated,html:line(x.role==="pay",x.updated,"Lightning · "+sats(x.sats),state,"BOLT11")});
  }
  for(const x of own.external||[]) {
    const text=x.gateway_fee?"1 sat · Gateway fee":x.sats?sats(x.sats)+" · External Ark":"Awaiting an Ark payment";
    const status={sent:"Debit verified",received:"Credit verified",waiting:"Awaiting credit",
      submitted:"Check history",uncertain:"Uncertain · do not resend",failed:"Failed",sending:"Sending"}[x.state];
    items.push({at:x.updated,html:line(x.role==="pay",x.updated,text,
      x.state==="abandoned"?"Tracking cleared":status||"Check history",x.role==="receive"?"External Ark":null)});
  }
  for (const m of own.messages||[]) {
    const mine=m.direction==="tx";
    const delivered=peer.messages?.some(n=>n.direction==="rx" && n.id===m.id && n.body===m.body);
    items.push({at:m.at,html:line(mine,m.at,esc(m.body),mine?(delivered?"Delivered":"Sent to radio"):"Received")});
  }
  const html=items.sort((a,b)=>a.at-b.at).map(v=>v.html).join("") || `<div class="empty">${empty}</div>`;
  const thread=$("thread");
  if (html!==lastView) {
    const bottom=thread.scrollHeight-thread.scrollTop-thread.clientHeight<70 || !lastView;
    thread.innerHTML=html;
    lastView=html;
    if (bottom) thread.scrollTop=thread.scrollHeight;
  }
  $("note").textContent=!online?"Reconnecting…":updating && $("transfer").hidden?"Radio link active. Waiting for wallet updates…":
    busy?"Sending to station…":Date.now()<until?notice:
    own.pending_debits>0?"Payment unresolved. Check activity before sending again.":
    !data.unlocked?"Unlock to chat and use "+currency()+" payments.":!ready?"Check the stations in Monitor.":"";
}
async function refresh() {
  const n=++version;
  try {
    const r=await fetch("/api/demo",{headers:previewHeaders(),signal:AbortSignal.timeout(6000)});
    if(!r.ok) throw Error();
    const next=await r.json();
    if(n!==version) return;
    if (data?.unlocked && (!next.unlocked || data.network!==next.network)) {
      drafts.a=drafts.b=$("body").value="";
      $("dialog").close();
      $("outside").close();
      $("bolt").close();
      $("btcDialog").close();
    }
    data=next; reportTime=performance.now(); online=true;
  } catch {
    if(n!==version) return;
    online=false;
    if (!data) $("link").textContent="Offline";
  }
  render();
}
async function post(path,body) {
  let result;
  try {
    const r=await fetch("/api/"+path,{method:"POST",headers:{"Content-Type":"application/json",...previewHeaders()},
      body:JSON.stringify(body),signal:AbortSignal.timeout(data?.large_rpc && path==="action"?2150000:620000)});
    result=await r.json();
    if(!r.ok && !result.error) throw Error();
  } catch {
    throw Error("No reply. Check wallet history. Do not resend.");
  }
  if (result.error) throw Error(result.error);
  if(path==="action") nextAction=performance.now()+2000;
  return result.result;
}
function openDialog(action, payment=null) {
  if (!online || !data || busy) return;
  mode=data.unlocked?action:"pair";
  pending=payment;
  const pair=mode==="pair", peer=label(other(side));
  const amount=["gift","send","request"].includes(mode);
  const titles={pair:"Unlock dashboard",send:"Send to "+peer,request:"Request from "+peer,gift:"Gift to "+peer,
    renew:"Renew "+label(side)+" funds",status:"Renewal · "+label(side),
    "check-receipt":"Check receipt", "resend-request":"Resend request?",
    pickup:"Pick up gift",approve:"Pay "+sats(payment?.sats)+" to "+peer+"?"};
  const hints={pair:"Enter the one-use code from ./bm demo or the preview terminal. This browser controls both stations for one hour.",
    renew:renewalDetails(payment),
    status:renewalDetails(payment),
    send:"Pay from "+label(side)+" over Ark. Choose 1–100 Signet sats.",
    request:"Request 1–100 Signet sats over the mesh. "+peer+" has 15 minutes to approve."+
      (data[side].transport?.role==="offline"?" Keep your radio connected to collect the payment.":""),
    "check-receipt":"Check the Bark mailbox for the original "+sats(payment?.sats)+" payment. This cannot send funds.",
    "resend-request":"Send the same "+sats(payment?.sats)+" request again with its original deadline.",
    gift:"The other station has 15 minutes to pick it up. Choose 1–100 Signet sats.",
    pickup:"Receive "+sats(payment?.sats)+" from "+peer+".",
    approve:"Pay once from "+label(side)+" on Signet using Ark."+
      (data[side].transport?.role==="gateway"?" "+peer+" can collect when its radio reconnects.":"")};
  $("title").textContent=titles[mode];
  $("hint").textContent=hints[mode].replaceAll("Signet",currency());
  $("reviewTime").hidden=!["renew","approve","resend-request"].includes(mode);
  if(!$("reviewTime").hidden) reviewEnd=reportTime+Math.max(0,payment.expires-data.now)*1000;
  $("consent").hidden=data.network!=="mainnet" || !["send","gift","approve","renew","resend-request"].includes(mode);
  $("understand").required=!$("consent").hidden;
  $("understand").checked=false;
  $("consent").lastChild.textContent=data.preview?" Confirm simulated Mainnet action.":" I confirm this Mainnet action uses real bitcoin.";
  $("error").textContent="";
  $("entry").hidden=!(pair||amount);
  $("entry").value="";
  $("entry").maxLength=pair?8:3;
  $("entry").placeholder=pair?"8-digit code":currency()+" sats";
  $("entry").required=pair||amount;
  $("quick").hidden=!amount;
  $("submit").textContent={pair:"Unlock",send:"Send sats",gift:"Drop gift",request:"Send request",
    "check-receipt":"Check receipt","resend-request":"Resend request",
    renew:"Delegate renewal",status:"Close",
    approve:"Pay "+sats(payment?.sats),pickup:"Pick up"}[mode];
  $("dialog").showModal();
  $("submit").dataset.label=$("submit").textContent;
  $("submit").disabled=false;
  updateWait();
  (pair||amount ? $("entry"):$("submit")).focus();
}
async function submit(action,value) {
  if(busy) return;
  busy=true;
  $("submit").disabled=true;
  render();
  try {
    if(action==="pair") await post("pair",{code:value});
    else if(action==="lock") await post("lock",{});
    else {
      const result=await post("action",{side,action,value,nonce:nonce(),network:data.network,
        confirm:!$("consent").hidden && $("understand").checked?"MAINNET":null});
      if(action==="renew" || action==="check-receipt") {
        $("dialog").close();
        await refresh();
        tell(action==="renew"?renewalDetails(result):result.received?
          "Bark verified the receipt.":"No matching receipt yet. Check again later.");
        return;
      }
    }
    if(action==="chat") {
      $("body").value=drafts[side]="";
      $("body").focus();
    }
    $("dialog").close();
    until=0;
    $("thread").scrollTop=$("thread").scrollHeight;
    await refresh();
    if(action==="pair") tell("Unlocked for one hour. Tap a station to switch sides.");
  } catch (err) {
    if($("dialog").open) $("error").textContent=err.message;
    else tell(err.message);
  } finally {
    busy=false;
    $("submit").disabled=false;
    render();
  }
}
function renewalDetails(info) {
  if(!info) return "";
  if(info.state==="partial") return renewalSchedule(info)+
    ". Small outputs still need coverage. Check the wallet before the earliest expiry. No automatic resubmission.";
  if(info.state==="scheduled") return renewalSchedule(info)+
    ". Keep the gateway available and reconnect before expiry to verify the replacements."+
    (info.auto_enabled?"":" New schedules are off. The existing request is still tracked.");
  if(info.state==="renewed") return "Verified in Bark. Spendable replacements expire at block "+
    info.new_expiry+" (previous earliest expiry "+info.expiry+").";
  if(info.state==="empty") return "No spendable outputs to renew.";
  if(info.reason==="transaction-too-large") return "Funding transaction too large for the radio link. Spending is paused. Sync the existing round over a trusted maintenance connection before expiry, then check its status here. Do not resubmit.";
  if(info.reason==="tip-regressed") return "Chain height moved backwards. Verify the chain source. Spending stays paused.";
  if(info.reason==="expiry-uncertain") return "Expiry reached with wallet activity unresolved. Spending stays paused.";
  if(info.state==="expired" && info.replacement_expiry) return "The round completed, but its replacements expired at block "+
    info.replacement_expiry+". Spending is paused. Check the wallet over a trusted maintenance connection.";
  if(info.state==="expired") return "The earliest expiry was block "+info.expiry+
    ". The reported tip is "+info.tip+". One expired output blocks renewal of the entire set. Check the wallet over a trusted maintenance connection.";
  if(info.state==="review") return "Result uncertain. Check the wallet before taking any further action.";
  if(info.state==="rejected") return "Bark rejected this renewal. Review your available funds.";
  if(info.state==="abandoned") return "The operator cleared renewal tracking.";
  if(info.state!=="ready") return "Waiting for an Ark round. Checks continue every five minutes while connected.";
  return info.count+" spendable output"+(info.count===1?"":"s")+" · "+sats(info.sats)+". Earliest expiry at block "+
    info.expiry+" ("+(info.expiry-info.tip)+" blocks left). Authorize the Ark server to complete the round for all these outputs. Fees may reduce your balance. Keep the gateway available for follow-up checks.";
}
$("renew").onclick=async()=>{
  if(!data?.unlocked) return openDialog("pair");
  if(busy || !online) return;
  const last=data[side].renewal;
  const tracking=["pending","submitting","checking","scheduled","partial","review"].includes(last?.state);
  busy=true;
  render();
  let info;
  try {
    info=await post("action",{side,network:data.network,action:tracking?"refresh-status":"refresh-info",
      value:null,nonce:nonce()});
    await refresh();
  } catch(e) {tell(e.message);}
  finally {busy=false;render();}
  if(info) openDialog(info.state==="ready"?"renew":"status",info);
};
let lnMode, lnReview, lnSide, lnNetwork;
// Only receive fields get a QR. The address never enters a URL or a request.
function receiveQR(field,show) {
  field.parentNode.querySelector(".qr")?.remove();
  if (!show || !field.value) return;
  const panel=document.createElement("details");
  panel.className="qr";
  panel.innerHTML="<summary>Show QR code</summary>";
  field.before(panel);
  panel.ontoggle=async()=>{
    if (!panel.open || panel.childElementCount>1) return;
    try {
      const {encode}=await import("/qr.js");
      if (!panel.isConnected || !panel.open || !field.closest("dialog").open || !field.value) return;
      const {size,data:modules}=encode(field.value,{ecc:"M",border:4});
      const canvas=document.createElement("canvas");
      const scale=Math.max(1,Math.floor(Math.min(320,panel.clientWidth)/size));
      canvas.width=canvas.height=size*scale;
      const ctx=canvas.getContext("2d");
      ctx.fillStyle="white";
      ctx.fillRect(0,0,canvas.width,canvas.height);
      ctx.fillStyle="black";
      modules.forEach((row,y)=>row.forEach((dark,x)=>{if(dark)ctx.fillRect(x*scale,y*scale,scale,scale);}));
      panel.append(canvas);
    } catch {panel.append("QR unavailable. Copy the text below.");}
  };
}

// Scanning can edit a draft, never create an action or a review ticket.
for (const [id,kind,result] of [["arkAddress","ark","arkResult"],["lnText","lightning","lnResult"],
                                ["btcDest","bitcoin","btcResult"]]) {
  const field=$(id), dialog=field.closest("dialog"), button=document.createElement("button");
  button.type="button";
  button.className="scan";
  button.textContent="Scan QR";
  field.after(button);
  button.onclick=()=>{
    const original=field.value, chain=data?.network, station=side;
    const active=()=>dialog.open && online && !busy && data?.unlocked && data.network===chain &&
      side===station && !field.readOnly && !field.hidden && !field.disabled && field.value===original;
    if (!active()) return;
    scanQR(chain,kind,active,value=>{
      if (!active() || value.length>field.maxLength) return;
      field.value=value;
      field.dispatchEvent(new Event("input",{bubbles:true}));
      $(result).textContent="Check the full destination and amount before review.";
      field.focus();
    });
  };
}

function lnPanel(step,info=null) {
  lnMode=step;
  lnReview=step==="pay"?info:step==="copy"?{expires:info.expires,tag:info.receipt_tag,sats:info.sats}:null;
  const syncing=step==="sync", paying=step==="pay", copying=step==="copy";
  const tab=syncing?"lnCheck":step==="invoice"||copying?"lnReceive":"lnSend";
  for(const id of ["lnSend","lnReceive","lnCheck"]) $(id).setAttribute("aria-pressed",id===tab);
  $("lnStatus").hidden=!syncing;
  $("lnText").hidden=syncing || step==="invoice";
  $("lnText").readOnly=step!=="review";
  $("lnText").value=info?.invoice||"";
  receiveQR($("lnText"),copying);
  const auto=data[lnSide]?.lightning_auto;
  $("lnWatch").checked=false;
  $("lnWatchOption").hidden=step!=="invoice" || lnNetwork!=="mainnet" ||
    lnSide!=="a" || !auto?.receive_only || auto.armed || auto.checking;
  $("lnAmount").hidden=step!=="invoice";
  $("lnAmount").value="";
  $("lnHelp").textContent=paying?
    "Pay "+sats(info.sats)+" plus an estimated "+sats(info.fee)+" fee. Estimated debit "+sats(info.sats+info.fee)+". The fee may change. Check the full invoice."+deadline(info):
    copying?currency()+" · "+sats(info.sats)+" requested. Estimated fee "+sats(info.fee)+", net "+sats(info.sats-info.fee)+"."+
      (info.watch_until?" Keep both stations connected. A will check once on a gateway alert within 15 minutes. If the alert is missed, choose Check.":lnNetwork==="signet" && auto?" Keep Station A online for automatic checks.":" As soon as the payer starts, choose Check and approve Sync and check. The payer may still be waiting.")+deadline(info,"Invoice"):

    syncing?"Check locally reads Bark’s latest payment records. If the payment is pending, Sync and check can advance it and other wallet operations over the radio."+
      (auto?.armed?" A full sync cancels the one-time watch.":auto && !auto.receive_only?" Automatic checks are on.":""):
    step==="invoice"?"Enter the invoice amount in whole sats. Fees reduce the amount you receive.":
    data[lnSide]?.renewal?.state==="review"?"Sending is paused for renewal review. Close this window and select Check renewal before requesting an invoice.":
    "Paste a fixed-amount BOLT11 invoice for 1–100 whole sats.";
  $("lnConsent").hidden=lnNetwork!=="mainnet" || !(paying || syncing);
  $("lnConsent").lastChild.textContent=data.preview?" Confirm simulated Mainnet action.":
    paying?" Confirm this real bitcoin payment.":" Confirm wallet-wide Mainnet sync.";
  $("lnConfirm").checked=false;
  $("lnSubmit").dataset.label=({review:"Review invoice",pay:"Pay invoice",invoice:"Create invoice",
    copy:"Copy invoice",sync:"Sync and check"})[step];
  $("lnResult").textContent="";
  updateWait();
}
$("ln").onclick=()=>{
  if(!data?.unlocked) return openDialog("pair");
  if(busy || !online || !data[side]?.lightning_enabled) return;
  lnSide=side;
  lnNetwork=data.network;
  $("lnTitle").textContent="Lightning · "+label(side);
  $("lnIntro").textContent=currency()+" · "+(data.preview?"Simulation only. Never use a real invoice.":
    data[side].transport?.role==="offline"?"The gateway sees invoice and claim data, including the payment preimage.":"BOLT11 through Bark over Tor.");
  $("bolt").showModal();
  lnPanel("review");
};
$("lnSend").onclick=()=>lnPanel("review");
$("lnReceive").onclick=()=>lnPanel("invoice");
$("lnCheck").onclick=()=>lnPanel("sync");
$("lnConfirm").onchange=updateWait;
$("bolt").querySelector(".close").onclick=()=>{if(!busy)$("bolt").close();};
$("bolt").oncancel=e=>{if(busy)e.preventDefault();};
$("bolt").onclose=()=>{receiveQR($("lnText"),false);lnReview=null;$("lnText").value=$("lnAmount").value="";};
$("lnStatus").onclick=()=>submitLightning(true);
$("lnForm").onsubmit=e=>{
  e.preventDefault();
  submitLightning(false);
};
async function submitLightning(local) {
  if(busy || !online || !data?.unlocked || side!==lnSide || data.network!==lnNetwork) return;
  if(local ? lnMode!=="sync" || $("lnStatus").disabled : $("lnSubmit").disabled) return;
  const step=local?"status":lnMode, text=$("lnText").value.trim(), amount=$("lnAmount").value;
  if(local) $("lnConfirm").checked=false;
  if(step==="settled") return $("bolt").close();
  if(step==="copy") {
    if(reviewExpired(lnReview)) return updateWait();
    $("lnText").select();
    try {await navigator.clipboard.writeText(text);if(lnMode==="copy") $("lnResult").textContent="Copied.";}
    catch {if(lnMode==="copy") $("lnResult").textContent="Select and copy the invoice above.";}
    return;
  }
  if(step==="invoice" && (!/^[1-9][0-9]{0,2}$/.test(amount) || +amount>100)) {
    $("lnResult").textContent="Enter 1–100 whole sats.";return;
  }
  const payload={side:lnSide,network:lnNetwork,action:"ln-"+step,nonce:nonce(),
    value:step==="pay"?lnReview?.ticket:step==="review"?text:step==="invoice"?+amount:null};
  if(step==="invoice" && !$("lnWatchOption").hidden && $("lnWatch").checked) {
    payload.action="ln-invoice-watch";
    payload.confirm="WATCH MAINNET";
  }
  if(lnNetwork==="mainnet" && ["pay","sync"].includes(step)) {
    if(!$("lnConfirm").checked) return;
    payload.confirm="MAINNET";
  }
  busy=true;
  render();
  $("lnResult").textContent="Waiting for Bark…";
  try {
    const result=await post("action",payload);
    if(!$("bolt").open) return;
    if(step==="review") lnPanel("pay",result);
    if(step==="invoice") lnPanel("copy",result);
    if(step==="pay") {
      lnPanel("sync");
      $("lnResult").textContent=result.state==="paid"?"Bark confirmed payment.":"Settlement unresolved. Check locally first. Do not resend.";
    }
    if(step==="status" || step==="sync") $("lnResult").textContent=result.length?
      result.map(x=>(x.role==="pay"?"Send":"Receive")+" · "+sats(x.sats)+" · "+x.state).join("\n"):"No Lightning activity.";
    await refresh();
  } catch(error) {
    if(step==="pay") lnPanel("sync");
    $("lnResult").textContent=error.message;
  } finally {busy=false;render();}
}

let btcSide, btcReview=null;
function clearBitcoin() {
  receiveQR($("btcReceive"),false);
  btcReview=null;
  $("btcResume").hidden=$("btcPay").hidden=$("btcReceive").hidden=true;
  $("btcReceive").value=$("btcResult").textContent="";
}
$("btc").onclick=()=>{
  if(!data?.unlocked) return openDialog("pair");
  if(busy || !online || $("btc").hidden) return;
  btcSide=side;
  $("btcTitle").textContent="Bitcoin · "+label(side);
  $("btcIntro").textContent=data.preview?"Simulated Signet funds only.":"Signet only. The gateway can see chain queries and transactions.";
  $("btcDialog").showModal();
  updateWait();
};
$("btcDialog").querySelector(".close").onclick=()=>{if(!busy)$("btcDialog").close();};
$("btcDialog").oncancel=e=>{if(busy)e.preventDefault();};
$("btcDialog").onclose=()=>{clearBitcoin();$("btcForm").reset();};
$("btcForm").oninput=clearBitcoin;
$("btcForm").onsubmit=e=>{e.preventDefault();bitcoin("review");};
for(const button of $("btcDialog").querySelectorAll("[data-btc]")) {
  if(button.dataset.btc!=="review") button.onclick=()=>bitcoin(button.dataset.btc);
}
async function bitcoin(step) {
  if(busy || !online || !data?.unlocked || side!==btcSide || data.network!=="signet" ||
     !data[side].onchain_enabled || performance.now()<nextAction || (step==="pay" && (!btcReview?.ticket || reviewExpired(btcReview)))) return;
  const value=step==="review"?{source:$("btcSource").value,address:$("btcDest").value.trim(),
    sats:Number($("btcAmount").value)}:step==="pay"?btcReview.ticket:step==="sync"?"resume":null;
  clearBitcoin();
  const output=$("btcResult");
  output.textContent="Waiting for Bark…";
  busy=true;
  for(const field of $("btcForm").elements) field.disabled=true;
  render();
  try {
    const r=await post("action",{side,network:"signet",action:"btc-"+step,nonce:nonce(),value});
    if(!$("btcDialog").open || side!==btcSide) return;
    if(step==="address") {
      $("btcReceive").value=r.address;
      $("btcReceive").hidden=false;
      receiveQR($("btcReceive"),true);
      $("btcReceive").select();
      output.textContent="Copy this address. Choose Check chain after the sender broadcasts.";
    } else if(step==="review") {
      const cost=r.source==="ark"?"Ark fee estimate "+sats(r.fee)+" · total "+sats(r.gross):
        "Bitcoin fee rate "+r.rate+" sat/vB · fee buffer "+sats(r.fee_buffer_sat)+
        "\nMinimum spendable balance "+sats(r.sats+r.fee_buffer_sat)+"\nThe fee can exceed this buffer. Very small change may go toward fees.";
      output.textContent="Send "+sats(r.sats)+" to\n"+r.address+"\n"+cost+deadline(r);
      btcReview=r;
      $("btcPay").hidden=false;
    } else if(step==="pay") {
      $("btcForm").reset();
      output.textContent="Submitted. Waiting for Bitcoin confirmation.";
    } else {
      const waiting=r.trusted_pending_sat+r.untrusted_pending_sat;
      output.textContent="Spendable "+sats(r.trusted_spendable_sat)+" · confirmed "+sats(r.confirmed_sat)+
        "\nBitcoin total "+sats(r.total_sat)+" · unconfirmed "+sats(waiting)+
        (r.pending_offboard_sat>0?"\nPending from Ark "+sats(r.pending_offboard_sat):"")+
        (r.activity.some(x=>x.state==="uncertain")?"\nUnresolved payment. Check Bark before spending.":"");
      $("btcResume").hidden=!(r.pending_offboard_sat>0);
    }
    await refresh();
  } catch(error) {
    output.textContent=error.message+(step==="pay"?" Check Bark before sending again.":"");
  } finally {
    for(const field of $("btcForm").elements) field.disabled=false;
    busy=false;render();
  }
}

let arkMode="edit", review=null, arkSide=null, arkNetwork=null;
const arkPrefix=()=>arkNetwork==="mainnet"?"ark1":"tark1";
const inboxNames={scheduled:"Scheduled",window:"Balanced",persistent:"Fast"};
function updateInbox(wait) {
  const info=data.a?.inbox, menu=$("inboxMode");
  $("inbox").hidden=arkSide!=="a" || !info || arkMode==="review";
  if($("inbox").hidden) return;
  const active=data.b?.transport?.mailbox_watch==="active";
  const fresh=online && data.a.paired && Math.abs(data.now-data.a.as_of)<30 &&
    data.b?.transport?.status==="hybrid" && Math.abs(data.now-data.b.transport.at)<15;
  const retry=info.stop_pending && menu.value===info.mode;
  $("inboxStatus").textContent=info.stop_pending?"Stop unconfirmed":inboxNames[info.mode]+(data.preview?" · demo":!fresh || !data.b.transport.mailbox_watch?" · unknown":active?" · watching":" · idle");
  const locked=info.maximum==="scheduled";
  menu.disabled=busy || locked || !fresh;
  for(const opt of menu.options) opt.disabled=locked || (opt.value==="persistent" && info.maximum!=="persistent");
  $("inboxStatus").classList.toggle("warning",!!info.stop_pending);
  $("inboxApply").disabled=menu.disabled || wait>0 || (!retry && menu.value===info.mode);
  $("inboxApply").textContent=retry?"Retry stop":"Apply";
  $("inboxApply").value=retry?"retry-stop":menu.value;
  $("inboxHint").textContent=retry?
    "Saved on A. B may still be listening for up to 15 minutes. Retry only asks B to stop the watch.":{
    scheduled:"No standing watch. A checks pending requests every 5 minutes for up to 2 hours. B sees each read.",
    window:"After a new receive address, B can see mailbox contents and timing for up to 15 minutes.",
    persistent:"B can see mailbox contents and timing continuously, including payments to older addresses."
  }[menu.value]+(locked?" Watches are disabled by the operator.":"");
}
$("inboxMode").onchange=updateWait;
$("inboxApply").onclick=()=>arkAction("inbox-mode",$("inboxApply").value);
function arkPanel(step,details=null) {
  arkMode=step;
  $("inbox").open=false;
  $("inboxMode").value=data.a?.inbox?.mode||"scheduled";
  review=step==="review"?details:null;
  const receiving=step==="receive", fee=review?.gateway_fee===true;
  $("arkTitle").textContent=fee?"Pay gateway 1 sat?":(review?"Send "+sats(review.sats)+"?":currency()+" Ark")+" · "+label(arkSide);
  $("arkHelp").textContent=(data.preview?"Simulation only. Never send real funds here. ":"")+(receiving?
    data.preview?"Check the simulated inbox after payment.":
    "Keep the radio connected. Incoming payments are checked automatically. Check inbox for an earlier update.":
    fee?label(arkSide)+" verified the "+currency()+" debit of "+sats(review.original_sats)+". Paying the gateway brings the total to "+
      sats(review.original_sats+1)+"."+deadline(review,"Offer"):
    review?"Check the full "+currency()+" address and amount."+
      (review.optional_fee_sats?" You can pay the gateway 1 sat separately after verification.":"")+deadline(review):
    "Send to a fresh "+arkPrefix()+" address or receive from a compatible "+currency()+" wallet. Browser limit 100 sats.");
  $("arkSkip").hidden=!fee;
  $("arkConsent").hidden=!review || (!fee && arkNetwork!=="mainnet");
  $("arkConsent").lastChild.textContent=fee?
    " I agree to pay the gateway 1 sat"+(arkNetwork==="mainnet" && !data.preview?" in real bitcoin.":"."):
    data.preview?" Confirm simulated Mainnet payment.":" I confirm this Mainnet payment uses real bitcoin.";
  $("arkConfirm").checked=false;
  $("arkAddress").placeholder=arkPrefix()+"…";
  $("arkAmount").setAttribute("aria-label",currency()+" sats");
  $("arkLabel").textContent=fee?"Gateway payout address":receiving?"Your receive address":"Recipient address";
  $("arkAddress").value=details?.address||"";
  $("arkAddress").readOnly=step!=="edit";
  receiveQR($("arkAddress"),receiving);
  $("arkAmount").hidden=step!=="edit";
  $("arkAmount").value="";
  $("arkSubmit").hidden=false;
  $("arkSubmit").dataset.label=fee?"Pay gateway 1 sat":receiving?"Copy address":review?"Send "+sats(review.sats):"Review send";
  $("arkReceive").hidden=step!=="edit";
  $("arkCheck").hidden=!!review;
  $("arkResult").textContent="";
  updateWait();
}
$("ark").onclick=()=>{
  if(!data?.unlocked) return openDialog("pair");
  if(busy || !online || !["signet","mainnet"].includes(data.network)) return;
  arkSide=side;
  arkNetwork=data.network;
  $("outside").showModal();
  arkPanel("edit");
};
$("outside").querySelector(".close").onclick=()=>{if(!busy)$("outside").close();};
$("outside").oncancel=e=>{if(busy)e.preventDefault();};
$("outside").onclose=()=>{receiveQR($("arkAddress"),false);review=arkNetwork=null;$("arkAddress").value=$("arkAmount").value="";};
$("arkSkip").onclick=()=>{
  if(!busy && review?.gateway_fee) {
    $("outside").close();
    tell("Original debit verified. Gateway fee skipped.");
  }
};
$("arkConfirm").onchange=updateWait;
async function arkAction(action,value=null) {
  if(busy || side!==arkSide || !data?.unlocked || data.network!==arkNetwork) return;
  const payload={side:arkSide,action,value,nonce:nonce(),network:arkNetwork};
  const fee=action==="confirm-gateway-fee", confirming=fee || action==="confirm-send";
  if(confirming && (fee || arkNetwork==="mainnet")) {
    if(!$("arkConfirm").checked || review?.network!==arkNetwork) return;
    if(arkNetwork==="mainnet") payload.confirm="MAINNET";
  }
  busy=true;
  $("arkSkip").disabled=fee;
  render();
  $("arkResult").textContent="Waiting for Bark…";
  try {
    const result=await post("action",payload);
    if(!$("outside").open) return;
    if(action==="inbox-mode") {
      $("arkResult").textContent=value==="retry-stop"?"Station B confirmed the stop.":
        "Saved on Station A. "+inboxNames[result.mode]+" inbox selected.";
    }
    if(action==="review-send") arkPanel("review",result);
    if(action==="receive-address") arkPanel("receive",result);
    if(confirming && !fee && result.state==="sent" && result.gateway_fee) {
      arkPanel("review",result.gateway_fee);
      $("arkSkip").focus();
    } else if(confirming) {
      $("outside").close();
      tell(fee?(result.state==="sent"?"Gateway fee paid · 1 sat.":"Original debit verified. Check gateway fee history."):
        result.state==="sent"?"Bark verified the debit.":"Check history before sending again.");
    }
    if(action==="check-external") {
      $("arkResult").textContent=result.some(x=>x.role==="pay" && !["sent","failed","abandoned"].includes(x.state))?
        "Payment unresolved. Do not resend.":"Mailbox checked. See activity for verified credits.";
    }
    await refresh();
  } catch(e) {
    if(action==="inbox-mode") await refresh();
    if(confirming) {
      review=null;
      $("arkSubmit").hidden=$("arkConsent").hidden=$("arkSkip").hidden=true;
      $("arkResult").textContent=(fee?"Original debit verified. Check gateway fee history. ":
        "Check activity before sending again. ")+e.message;
    } else $("arkResult").textContent=e.message;
  } finally {busy=false;render();}
}
$("arkReceive").onclick=()=>arkAction("receive-address");
$("arkCheck").onclick=()=>arkAction("check-external");
$("arkForm").onsubmit=async e=>{
  e.preventDefault();
  if(busy || $("arkSubmit").disabled || $("arkSubmit").hidden) return;
  if(arkMode==="receive") {
    $("arkAddress").select();
    try {await navigator.clipboard.writeText($("arkAddress").value);$("arkResult").textContent="Copied.";}
    catch {$("arkResult").textContent="Select and copy the address above.";}
    return;
  }
  if(arkMode==="review") return review && arkAction(review.gateway_fee?"confirm-gateway-fee":"confirm-send",review.ticket);
  const address=$("arkAddress").value.trim(), amount=$("arkAmount").value;
  if(!address.startsWith(arkPrefix()) || !/^[023456789acdefghjklmnpqrstuvwxyz]{30,220}$/.test(address.slice(arkPrefix().length)) ||
     !/^[1-9]\d{0,2}$/.test(amount) || +amount>100) {
    $("arkResult").textContent="Enter a "+currency()+" "+arkPrefix()+" address and 1–100 sats.";
    return;
  }
  return arkAction("review-send",{address,sats:+amount});
};
for(const k of ["a","b"]) $(k).onclick=()=>switchTo(k);
for(const op of ["send","request","gift"]) $(op).onclick=()=>openDialog(op);
$("lock").onclick=()=>data?.unlocked?submit("lock"):openDialog("pair");
$("dialog").querySelector(".close").onclick=()=>{if(!busy)$("dialog").close();};
$("dialog").oncancel=e=>{if(busy)e.preventDefault();};
$("quick").onclick=e=>{if(e.target.matches("button"))$("entry").value=e.target.textContent;};
$("confirm").onsubmit=e=>{
  e.preventDefault();
  if ($("submit").disabled) return;
  const text=$("entry").value;
  if(mode==="pair") return submit(mode,text);
  if(mode==="status") return $("dialog").close();
  if(mode==="renew") return submit(mode,pending.ticket);
  if(pending) return submit(mode,pending.id);
  if(!/^[1-9]\d{0,2}$/.test(text) || +text>100) {
    $("error").textContent="Choose 1–100 "+currency()+" sats.";
    return;
  }
  submit(mode,+text);
};
$("thread").onclick=e=>{
  const btn=e.target.closest("button");
  if(!btn) return;
  if(btn.dataset.op==="switch") return switchTo(other(side));
  const p=data[side].payments.find(x=>x.id===btn.dataset.id);
  if(p) openDialog(btn.dataset.op,p);
};
$("composer").onsubmit=e=>{
  e.preventDefault();
  if(!data?.unlocked) return openDialog("pair");
  const message=$("body").value.trim();
  if(!message) return;
  if(new TextEncoder().encode(message).length>108) return tell("Shorten the message to 108 UTF-8 bytes.");
  if(online) submit("chat",message);
};
async function pollReports() {
  try {
    await refresh();
  } finally {
    // Only poll the local report faster during an active visible check.
    const checking=online && data?.unlocked && !document.hidden && data[side]?.lightning_auto?.checking;
    setTimeout(pollReports,checking?400:2000);
  }
}
pollReports();
setInterval(updateWait,250);

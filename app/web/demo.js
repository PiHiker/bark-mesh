"use strict";
const $ = id => document.getElementById(id);
const other = side => side === "a" ? "b" : "a";
const esc = text => String(text).replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;");
const sats = n => (Number.isFinite(n) ? n.toLocaleString("en-US") : "—")+" sats";
const clock = t => new Date(t*1000).toLocaleTimeString([], {hour:"2-digit",minute:"2-digit"});
const label = k => "Station "+k.toUpperCase();
const currency = () => data?.network==="mainnet"?"Mainnet":"Signet";
const drafts = {a:"",b:""};
const icons = {send:"Direct send",gift:"Gift",request:"Request"};
const nonce = () => Array.from(crypto.getRandomValues(new Uint8Array(16)),n=>n.toString(16).padStart(2,"0")).join("");
let data, side="a", mode, pending, busy=false, online=false, lastView="", version=0, notice="", until=0;
let nextAction=0, reviewEnd=0, reportTime=0;

function updateWait() {
  const wait=Math.max(0,Math.ceil((nextAction-performance.now())/1000));
  $("renew").disabled=busy || wait>0;
  if($("outside").open) {
    for(const name of ["arkCheck","arkReceive","arkSubmit"])
      $(name).disabled=busy || (wait>0 && !(name==="arkSubmit" && arkMode==="receive"));
    $("arkSubmit").textContent=wait && arkMode!=="receive"?"Wait "+wait+"s":$("arkSubmit").dataset.label;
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
  } else if (!verified && p.expires>data.now && p.sats<=100) {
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
function render() {
  if (!data) return;
  $("ark").hidden=data.network!=="signet";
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
  for(const x of own.external||[]) {
    const text=x.sats?sats(x.sats)+" · External Ark":"Awaiting an Ark payment";
    const status={sent:"Debit verified",received:"Credit verified",waiting:"Check inbox",
      submitted:"Check history",uncertain:"Uncertain · do not resend",failed:"Failed",sending:"Sending"}[x.state];
    items.push({at:x.updated,html:line(x.role==="pay",x.updated,text,
      x.state==="abandoned"?"Tracking cleared":status||"Check history",x.role==="receive"?"External Ark":null)});
  }
  for (const m of own.messages||[]) {
    const mine=m.direction==="tx";
    const delivered=peer.messages?.some(n=>n.direction==="rx" && n.id===m.id && n.body===m.body);
    items.push({at:m.at,html:line(mine,m.at,esc(m.body),mine?(delivered?"Delivered":"Sent to radio"):"Received")});
  }
  const html=items.sort((a,b)=>a.at-b.at).map(v=>v.html).join("") || '<div class="empty">Send a message, request a payment or drop a gift.</div>';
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
      body:JSON.stringify(body),signal:AbortSignal.timeout(620000)});
    result=await r.json();
    if(!r.ok && !result.error) throw Error();
  } catch {
    throw Error("No reply. Check Monitor before trying again.");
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
  if(info.state==="partial") return renewalSchedule(info)+
    ". Small outputs still need coverage. Check the wallet before the earliest expiry. No automatic resubmission.";
  if(info.state==="scheduled") return renewalSchedule(info)+
    ". Keep the gateway available and reconnect before expiry to verify the replacements."+
    (info.auto_enabled?"":" New schedules are off. The existing request is still tracked.");
  if(!info) return "";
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
let arkMode="edit", review=null, arkSide=null;
function arkPanel(step,details=null) {
  arkMode=step;
  review=step==="review"?details:null;
  const receiving=step==="receive";
  $("arkTitle").textContent=(review?"Send "+sats(review.sats)+"?":"Signet Ark")+" · "+label(arkSide);
  $("arkHelp").textContent=(data.preview?"Simulation only. ":"")+(receiving?
    "Share this Signet address with the sender. Keep the radio available and check your inbox after payment.":
    review?"Verify the full address below. This pays an external wallet on Signet. Approval expires in five minutes.":
    "Send to a compatible tark1 address or receive from another Signet wallet.");
  $("arkLabel").textContent=receiving?"Your receive address":"Recipient address";
  $("arkAddress").value=details?.address||"";
  $("arkAddress").readOnly=step!=="edit";
  $("arkAmount").hidden=step!=="edit";
  $("arkAmount").value="";
  $("arkSubmit").hidden=false;
  $("arkSubmit").dataset.label=receiving?"Copy address":review?"Send "+sats(review.sats):"Review send";
  $("arkReceive").hidden=step!=="edit";
  $("arkCheck").hidden=!!review;
  $("arkResult").textContent="";
  updateWait();
}
$("ark").onclick=()=>{
  if(!data?.unlocked) return openDialog("pair");
  if(busy || !online || data.network!=="signet") return;
  arkSide=side;
  $("outside").showModal();
  arkPanel("edit");
};
$("outside").querySelector(".close").onclick=()=>{if(!busy)$("outside").close();};
$("outside").oncancel=e=>{if(busy)e.preventDefault();};
$("outside").onclose=()=>{review=null;$("arkAddress").value=$("arkAmount").value="";};
async function arkAction(action,value=null) {
  if(busy || side!==arkSide || !data?.unlocked || data.network!=="signet") return;
  busy=true;
  render();
  $("arkResult").textContent="Waiting for Bark…";
  try {
    const result=await post("action",{side:arkSide,action,value,nonce:nonce(),network:"signet"});
    if(!$("outside").open) return;
    if(action==="review-send") arkPanel("review",result);
    if(action==="receive-address") arkPanel("receive",result);
    if(action==="confirm-send") {
      $("outside").close();
      tell(result.state==="sent"?"Bark verified the debit.":"Check history before sending again.");
    }
    if(action==="check-external") {
      $("arkResult").textContent=result.some(x=>x.role==="pay" && !["sent","failed","abandoned"].includes(x.state))?
        "Payment unresolved. Do not resend.":"Mailbox checked. See activity for verified credits.";
    }
    await refresh();
  } catch(e) {
    if(action==="confirm-send") {
      review=null;
      $("arkSubmit").hidden=true;
      $("arkResult").textContent="Check activity before sending again. "+e.message;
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
  if(arkMode==="review") return review && arkAction("confirm-send",review.ticket);
  const address=$("arkAddress").value.trim(), amount=$("arkAmount").value;
  if(!/^tark1[023456789acdefghjklmnpqrstuvwxyz]{30,220}$/.test(address) ||
     !/^[1-9]\d{0,2}$/.test(amount) || +amount>100) {
    $("arkResult").textContent="Enter a Signet tark1 address and 1–100 sats.";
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
refresh();
setInterval(updateWait,250);
setInterval(refresh,2000);

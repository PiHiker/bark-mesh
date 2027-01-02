// Run with node --test test/network.test.js. No browser or backend required.
const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const scope = {};
vm.runInNewContext(fs.readFileSync(require.resolve("../app/web/network.js"), "utf8"), scope);
const state = scope.networkState;

test("only the watched invoice can clear its QR code and show its own timing",()=>{
  const status=scope.watchedInvoiceStatus, tag="a".repeat(32), review={sats:21,tag};
  const receipt={tag,path:"mailbox",ms:1234};
  for(const other of [undefined,{}, {...receipt,tag:"b".repeat(32)}])
    assert.equal(status(review,other,false),"");
  assert.equal(status({}, {}, false),"");
  assert.equal(status(review,receipt,false),"21-sat invoice settled. Alert to confirmation · 1.2 s via mailbox.");
  assert.equal(status(review,receipt,true),"Simulated 21-sat invoice settled.");
  assert.match(status(review,{tag,path:"wallet",ms:60}),/under 0.1 s via full sync/);
  for(const bad of [{path:"<test>"},{ms:undefined},{ms:-1},{ms:"secret"}])
    assert.equal(status(review,{...receipt,...bad},false),"21-sat invoice settled.");
});

test("elapsed time belongs only to the active Ark call",()=>{
  const view={};
  vm.runInNewContext(fs.readFileSync(require.resolve("../app/web/progress.js"), "utf8"), view);
  const link={stage:"register",stage_since:100};
  assert.equal(view.stageElapsed(link,118)," · 18s");
  assert.equal(view.stageElapsed(link,174)," · 1m 14s");
  assert.equal(view.stageElapsed(link,80),"");
  assert.equal(view.stageElapsed({...link,stage:null},174),"");
  assert.equal(view.stageElapsed({stage:"chain"},174),"");
});

test("a wallet error ends startup even during the pairing grace period",()=>{
  const station={transport:{role:"offline"},events:[{at:5,event:"Station started"}]};
  assert.equal(scope.walletStarting(station,100),true);
  station.events.unshift({at:105,event:"Waiting for local wallet startup"});
  assert.equal(scope.walletStarting(station,224),true);
  assert.equal(scope.walletStarting(station,225),false);
  station.events.unshift({at:110,event:"Balance failed (Barkd wallet/ark-info HTTP 404)"});
  assert.equal(scope.walletStarting(station,111),false);
  station.events.unshift({at:120,event:"Station started"});
  assert.equal(scope.walletStarting(station,121),true);
  station.balance=0;
  assert.equal(scope.walletStarting(station,121),false);
});

test("external route follows the gateway and Tor in each direction",()=>{
  const d={...fixture(),egress:"tor"};
  const hops=(k,rx)=>scope.externalRoute(d,k,rx).join(">");
  assert.equal(hops("a",false),"A>B>Tor>Ark");
  assert.equal(hops("a",true),"Ark>Tor>B>A");
  assert.equal(hops("b",false),"B>Tor>Ark");
  [d.a,d.b]=[d.b,d.a];
  assert.equal(hops("b",true),"Ark>Tor>A>B");
  d.egress="direct";
  d.b.transport.role="direct";
  assert.equal(hops("b",false),"B>Ark");
});

test("radio log groups local startup retries and rolls after 25 filtered rows",()=>{
  const retries=[500,495,490].map(at=>({at,direction:"lab",event:"Balance failed (Barkd wallet/ark-info HTTP 404)"}));
  const events=Array.from({length:35},(_,i)=>({at:450-i,event:"Sent"}));
  const d={a:{events:retries},b:{events}};
  const rows=scope.radioLog(d);
  assert.equal(rows.length,25);
  assert.match(rows[0].event,/3 checks/);
  assert.equal(scope.radioLog(d,"a").length,1);
  assert.equal(scope.radioLog(d,"b").length,25);
  assert.equal(d.a.events[0].event,"Balance failed (Barkd wallet/ark-info HTTP 404)");
});

test("mark the last wallet report independently from current radio traffic", () => {
  assert.equal(scope.walletReport({as_of:100},115,false).fresh,true);
  assert.equal(scope.walletReport({as_of:100},116,false).fresh,false);
  assert.equal(scope.walletReport({as_of:100},226,false).label,"Last report · 2m 6s ago");
  assert.equal(scope.walletReport({as_of:100},102,true).fresh,false);
  assert.equal(scope.walletReport(null,102,false).fresh,false);
  assert.equal(scope.walletReport({as_of:120},101,false).fresh,false);
});

test("route shows the configured group only for valid opt-in windows", () => {
  const health = {retries:2,reconnects:1};
  assert.equal(scope.stationHealth("a",null),"");
  for (const ack_window of [1,undefined,0,"4",17]) {
    assert.equal(scope.stationHealth("a",{...health,ack_window}),"A · 2 retries · 1 reconnect");
  }
  assert.match(scope.stationHealth("b",{...health,ack_window:4}),/up to 4 packets per ACK/);
  assert.match(scope.stationHealth("b",{...health,ack_window:16}),/up to 16 packets per ACK/);
  const link={...health,tx_packets:9,rx_packets:6,tx_bytes:1024,rx_bytes:512,rssi:-72,snr:0};
  assert.match(scope.stationHealth("a",link),/9 TX \/ 6 RX · 1.5 KiB · -72 dBm · SNR 0 dB/);
  assert.doesNotMatch(scope.stationHealth("a",{...link,rssi:null}),/dBm/);
  assert.match(scope.stationHealth("b",{...link,protocol:3,oversized_frames:2}),
    /BarkMesh v3 · 2 oversized · check frame sizes/);
  assert.doesNotMatch(scope.stationHealth("a",{...link,oversized_frames:0}),/oversized/);
  assert.match(scope.stationHealth("a",{...link,piggyback:true,bundled_acks:0}),/0 combined ACKs/);
  assert.match(scope.stationHealth("b",{...link,piggyback:true,bundled_acks:1}),/1 combined ACK$/);
  assert.doesNotMatch(scope.stationHealth("b",{...link,bundled_acks:5}),/combined/);
  assert.doesNotMatch(scope.stationHealth("a",{...link,piggyback:true,bundled_acks:-1}),/combined/);
});

test("payment timing ends when both histories agree and excludes time awaiting approval", () => {
  const payer={state:"sent",started:100,updated:146};
  const receiver={state:"received",updated:303};
  assert.equal(scope.verificationTime(payer,receiver,false)," in 203 s");
  assert.equal(scope.verificationTime({...payer,updated:322},receiver,false)," in 222 s");
  assert.equal(scope.verificationTime({...payer,started:null},receiver,false),"");
  assert.equal(scope.verificationTime(payer,{...receiver,updated:97},false),"");
  assert.equal(scope.verificationTime(payer,{state:"requested"},false),"");
  assert.equal(scope.verificationTime(payer,receiver,true),"");
});

function fixture() {
  const station = role => ({as_of:500, paired:true,
    transport:{at:500, status:"hybrid", role}});
  return {now:500, a:station("offline"), b:station("gateway")};
}

test("the reported roles select the uplink", () => {
  const d=fixture();
  d.egress="tor";
  assert.equal(state({...d,egress:"direct"},true).b,"Mesh + Internet");
  const first=state(d,true);
  assert.equal(first.walletMode,"Gateway mode");
  assert.equal(first.a,"Mesh only");
  assert.equal(first.b,"Mesh + Tor");
  assert.equal(first.route,"right");
  assert.ok(first.hybrid && first.connected);
  [d.a,d.b]=[d.b,d.a];
  assert.equal(state(d,true).route,"left");
  assert.equal(state(d,true).b,"Mesh only");
});

test("stale transport or failed browser polls dim the link", () => {
  const d=fixture();
  assert.equal(state(d,false).connected,false);
  d.b.transport.at-=12;
  assert.equal(state(d,true).connected,false);
  assert.equal(state(d,true).route,"right");
  d.b.transport.at=d.now;
  d.b.transport.status="pairing";
  assert.equal(state(d,true).mode,"Pairing radios…");
  d.b=null;
  assert.equal(state(d,true).route,"unknown");
  assert.equal(state(d,true).walletMode,"Route unknown");
  assert.equal(state(d,true).b,"Route unknown");
  d.a=null;
  assert.equal(state(d,true).connected,false);
});

test("both uplinks require an explicit direct profile", () => {
  const d=fixture();
  delete d.a.transport;
  delete d.b.transport;
  assert.equal(state(d,true).route,"unknown");
  assert.equal(state(d,true).connected,false);
  d.a.profile=d.b.profile="direct";
  assert.equal(state(d,true).connected,false);
  d.a.transport=d.b.transport={role:"direct",at:500,status:"hybrid"};
  const direct=state(d,true);
  assert.equal(direct.route,"direct");
  assert.equal(direct.walletMode,"Mesh mode");
  assert.equal(direct.a,"Mesh + Tor");
  assert.equal(direct.b,direct.a);
  assert.equal(direct.hybrid,true);
  d.a.transport.status="down";
  assert.equal(state(d,true).connected,false);
});

test("fresh radio traffic remains visible during a blocking wallet call", () => {
  const d=fixture();
  d.a.as_of-=60;
  d.b.transport.flight={acked:2,total:3};
  assert.equal(state(d,true).flow,"reverse");
  d.b.transport.flight.acked=3;
  assert.equal(state(d,true).flow,"");
  d.a.transport.flight={acked:0,total:1};
  assert.equal(state(d,true).flow,"forward");
  assert.equal(state(d,false).flow,"");
});

test("a future renewal is distinct from a verified replacement",()=>{
  const data={state:"scheduled",scheduled_height:426,expiry:450};
  assert.equal(scope.renewalSchedule(data),"Scheduled at block 426 · expires at 450");
  for (const state of ["submitting","checking","review","pending","renewed","expired"])
    assert.equal(scope.renewalSchedule({...data,state}),"");
  for (const scheduled_height of [null,0,"426",450,500])
    assert.equal(scope.renewalSchedule({...data,scheduled_height}),"Check renewal schedule");
  assert.equal(scope.renewalSchedule(null),"");
});

test("partial renewal reports uncovered outputs without claiming complete coverage",()=>{
  const info={state:"partial",count:4,uncovered:1,expiry:450,scheduled_height:426};
  assert.equal(scope.renewalSchedule(info),"Partial · 3 of 4 scheduled · earliest expiry 450");
  for(const uncovered of [null,-1,0,4,5,"1"])
    assert.equal(scope.renewalSchedule({...info,uncovered}),"Check partial renewal");
});

test("unlock and amount dialogs need no renewal details",()=>{
  const source = fs.readFileSync(require.resolve("../app/web/demo.js"), "utf8");
  const view = {renewalSchedule:()=>"Scheduled"};
  vm.runInNewContext(source.slice(source.indexOf("function renewalDetails("),source.indexOf('$("renew").onclick')), view);
  assert.equal(view.renewalDetails(null),"");
  assert.equal(view.renewalDetails(undefined),"");
  assert.match(view.renewalDetails({state:"scheduled",auto_enabled:true}),/Scheduled/);
});

test("wallet-free gateway keeps external Ark and renewal on A only",()=>{
  const source=fs.readFileSync(require.resolve("../app/web/demo.js"),"utf8");
  const controls={};
  const view={data:{network:"signet",b:{relay_only:true}},side:"a",$:id=>controls[id]??={}};
  vm.runInNewContext(source.slice(source.indexOf("function walletTools("),source.indexOf("function render(")),view);
  for (const side of ["a","b"]) {
    view.side=side;
    assert.match(view.walletTools(),/Chat/);
    for (const id of ["send","request","gift"]) assert.equal(controls[id].hidden,true);
    for (const id of ["ark","renew"]) assert.equal(controls[id].hidden,side==="b");
  }
  view.data.b.relay_only=false;
  view.walletTools();
  for (const control of Object.values(controls)) assert.equal(control.hidden,false);
});

test("missing balances never imply a wallet-free relay",()=>{
  const relay={relay_only:true,transport:{role:"gateway"},balance:null};
  assert.equal(scope.relayOnly(relay),true);
  assert.equal(scope.relayOnly({...relay,balance:0}),false);
  assert.equal(scope.relayOnly({...relay,relay_only:undefined}),false);
  assert.equal(scope.relayOnly({...relay,transport:{role:"offline"}}),false);
  assert.equal(scope.relayOnly(null),false);
});

test("route details show session measurements without trusting arbitrary labels",()=>{
  assert.equal(scope.mailboxHealth({}),"");
  const proof={raw_bytes:17804,encoded_bytes:2041,last:"range_deflate",methods:{range_deflate:2,private:8}};
  const link={mailbox_compression:proof,mailbox_timing:{wakeups:3,credited_wakes:2,last_dispatch_us:124,last_credit_ms:5012}};
  const text=scope.mailboxHealth(link);
  assert.match(text,/5.012 s/);
  assert.match(text,/Last wake to station loop · 0\.124 ms/);
  for(const last_dispatch_us of [undefined,null,-4,"fake",1.5])
    assert.doesNotMatch(scope.mailboxHealth({mailbox_timing:{wakeups:1,credited_wakes:0,last_dispatch_us}}),/station loop/);
  assert.match(text,/17804 → 2041 B/);
  assert.match(text,/range deflate × 2/);
  assert.doesNotMatch(text,/private/);
  assert.match(scope.mailboxHealth({prefetch:{hits:2,attempts:3}}),/2 hits \/ 3 attempts/);
  assert.equal(scope.mailboxHealth({mailbox_compression:{...proof,last:"private"}}),"");
});

test("monitor uses verified history and bounded numeric counters only",()=>{
  const view={document:{getElementById:()=>({disabled:true})},setInterval(){}};
  const load=name=>fs.readFileSync(require.resolve("../app/web/"+name+".js"),"utf8");
  vm.runInNewContext(load("network")+"\n"+load("view"),view);
  const row={from:"a",to:"b",a:{state:"sent",started:100,updated:101},b:{state:"received",updated:105}};
  const stat={mailbox_timing:{last_credit_ms:1230},prefetch:{hits:3,attempts:4},
    mailbox_compression:{raw_bytes:8000,encoded_bytes:2000}};
  const html=view.performanceStrip(Array(15).fill(row),[stat],false);
  assert.equal(html.match(/<rect /g).length,12);
  for(const n of ["5 s","1.23 s","3/4","75% saved"]) assert.ok(html.includes(n));
  assert.equal(view.performanceStrip([row],[],true),"");
  assert.equal(view.performanceStrip([{...row,b:null}],[{prefetch:{hits:5,attempts:1},
    mailbox_timing:{last_credit_ms:"<b>"},mailbox_compression:{raw_bytes:0}}],false),"");
});

test("on-demand QR encoder keeps a four-module quiet zone at payment sizes",async()=>{
  const src=fs.readFileSync(require.resolve("../app/web/qr.js"));
  const {encode}=await import("data:text/javascript;base64,"+src.toString("base64"));
  for(const n of [62,225,1200]) {
    const {size,data}=encode("q".repeat(n),{ecc:"M",border:4});
    assert.ok(size<=185 && data[4][4]);
    assert.ok(data.every((row,y)=>row.every((dark,x)=>!dark ||
      Math.min(x,y,size-1-x,size-1-y)>=4)));
  }
});

test("local scanner decodes the dashboard encoder at all three payment sizes",async()=>{
  const module=async name=>{
    const src=fs.readFileSync(require.resolve("../app/web/"+name+".js"));
    return import("data:text/javascript;base64,"+src.toString("base64"));
  };
  const {encode}=await module("qr"), {default:read}=await module("decoder");
  for(const text of ["tb1p"+"q".repeat(58),"tark1"+"r".repeat(126),"lntbs50n1"+"p".repeat(1191)]) {
    const {size,data}=encode(text,{ecc:"M",border:4});
    const width=size*4, pixels=new Uint8ClampedArray(width*width*4).fill(255);
    for(let i=0;i<width*width;i++) {
      if(data[Math.floor(i/width/4)][Math.floor(i%width/4)]) pixels.fill(0,i*4,i*4+3);
    }
    assert.equal(read(pixels,width,width)?.data,text);
  }
});

test("QR scan stays bound to one destination, payment method and network",()=>{
  const context={document:{getElementById:()=>null}};
  vm.runInNewContext(fs.readFileSync(require.resolve("../app/web/scan.js"),"utf8"),context);
  const parse=context.qrDestination;
  const ark="tark1"+"q".repeat(126), btc="tb1p"+"r".repeat(58), ln="lntbs50n1"+"p".repeat(150);
  for(const [kind,text] of [["ark",ark],["lightning",ln],["bitcoin",btc]]) {
    assert.equal(parse(text,"signet",kind).text,text);
    assert.equal(parse(kind+":"+text.toUpperCase(),"signet").text,text);
    assert.equal(parse(text,"mainnet"),null);
    assert.equal(parse(text,"signet",kind==="ark"?"bitcoin":"ark"),null);
    assert.equal(parse(text+"?amount=1","signet"),null);
    assert.equal(parse(text+"\n"+text,"signet"),null);
  }
  assert.equal(parse(ark.slice(1),"mainnet").kind,"ark");
  assert.equal(parse(ln.replace("lntbs","lnbc"),"mainnet").kind,"lightning");
  for(const bad of [null,{},true,btc+"p",ln+"p".repeat(1200),"lightning:"+btc,
      ark+"Q","https://example.org", "javascript:alert(1)", "lnurl1qq", "tark1", "bitcoin:?r=test"]) {
    assert.equal(parse(bad,"signet"),null);
  }
  for(const silent of ["sp1q","TSP1Q","bitcoin:tsp1q","bitcoin:"+btc+"?sp=tsp1q",
                        "bitcoin:"+btc+"?amount=1&req-sp=tsp1q"]) {
    assert.throws(()=>parse(silent,"signet"),/Silent Payments/);
  }
  assert.throws(()=>parse("bitcoin:"+btc+"?pay=other","signet"),/Private payment/);
});

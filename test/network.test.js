// Run with node --test test/network.test.js. No browser or backend required.
const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const scope = {};
vm.runInNewContext(fs.readFileSync(require.resolve("../app/web/network.js"), "utf8"), scope);
const state = scope.networkState;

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
  for (const ack_window of [1,undefined,0,"4",5]) {
    assert.equal(scope.stationHealth("a",{...health,ack_window}),"A · 2 retries · 1 reconnect");
  }
  assert.match(scope.stationHealth("b",{...health,ack_window:4}),/up to 4 packets per ACK/);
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

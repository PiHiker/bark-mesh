"use strict";

// Roles describe the configured route. Only fresh radio reports can light up
// the mesh. An Internet icon by itself is never a reachability test.
function networkState(data, online) {
  const sides = ["a", "b"];
  const stations = sides.map(k=>data[k]);
  const links = stations.map(s=>s?.transport);
  const roles = links.map(t=>t?.role);
  const direct = stations.every(s=>s?.profile==="direct" && !s.transport);
  const gateway = roles.includes("offline") && roles.includes("gateway");
  const recent = at=>online && Number.isFinite(at) && Math.abs(data.now-at)<12;
  const paired = online && stations.every(s=>s?.paired && Math.abs(data.now-s.as_of)<16);
  const hybrid = gateway && links.every(t=>recent(t.at) && t.status==="hybrid");
  const pairing = links.some(t=>recent(t?.at) && t.status==="pairing");
  const connected = hybrid || (paired && direct);
  const mode = !online ? "Dashboard offline" : hybrid ? "PKI + ML-KEM" :
    pairing ? "Pairing radios…" : connected ? "PKI paired" : "Check mesh link";
  const labels = roles.map(role=>direct || role==="gateway" ? "Mesh + Internet" :
    role==="offline" ? "Mesh only" : "Route unknown");
  const route = direct ? "direct" : !gateway ? "unknown" : roles[1]==="gateway" ? "right" : "left";
  const transfer = links.findIndex(t=>t?.flight && t.flight.acked<t.flight.total);
  const flow = !hybrid || transfer<0 ? "" : transfer===0 ? "forward" : "reverse";
  return {a: labels[0], b: labels[1], route, connected, hybrid, mode, flow};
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

function showNetwork(state, status) {
  const map = document.getElementById("network");
  const {route, connected, mode, flow} = state;
  map.dataset.mesh = connected ? "up" : "down";
  map.dataset.flow = flow;
  const summary = `Station A, ${state.a}. Station B, ${state.b}. ${mode}.`;
  map.setAttribute("aria-label", summary);
  map.title = summary + " Internet shows the configured uplink.";
  if (map.dataset.route !== route) {
    map.dataset.route = route;
    const station = (side, gateway) => `<div class="point ${side}">
      <i>${networkIcon(gateway ? "router" : "radio")}<b>${side.toUpperCase()}</b></i>
      <span>${gateway ? "Gateway" : route==="unknown" || route==="direct" ? "Radio" : "Mesh node"}</span>
    </div>`;
    const internet = `<div class="point uplink"><i>${networkIcon("globe")}</i><span>Internet</span></div>`;
    const cable = '<div class="cable"></div>';
    const mesh = '<div class="wireless"><span>Mesh</span></div>';
    map.innerHTML = (route==="left" || route==="direct" ? internet+cable : "") +
      station("a",route==="left") + mesh + station("b",route==="right") +
      (route==="right" || route==="direct" ? cable+internet : "");
  }
  status.classList.toggle("ok", connected);
  if (status.textContent !== mode) status.innerHTML = (connected ? networkIcon("lock") : "") + mode;
}

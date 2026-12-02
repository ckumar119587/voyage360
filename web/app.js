"use strict";
const $ = id => document.getElementById(id);
const na = "Not available";
const format = new Intl.NumberFormat(undefined, {maximumFractionDigits: 4});
const display = (value, unit = "") => typeof value === "number" ? format.format(value) + unit : na;
const timeText = value => value && Number.isFinite(Date.parse(value)) ? new Date(value).toISOString() : na;
const human = value => value ? value.toLowerCase().replaceAll("_", " ") : na;
function element(tag, text, cls) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
function cards(id, items) {
  $(id).replaceChildren(...items.map(([label, value, cls]) => {
    const node = element("div", undefined, "metric");
    node.append(element("small", label), element("strong", display(value), cls));
    return node;
  }));
}
function details(id, items) {
  $(id).replaceChildren(...items.map(([label, value]) => {
    const row = element("div");
    row.append(element("span", label), element("b", value));
    return row;
  }));
}
function chart(id, counts) {
  const entries = Object.entries(counts || {}).sort((a,b) => b[1]-a[1]);
  const max = Math.max(1, ...entries.map(e => e[1]));
  $(id).replaceChildren(...entries.map(([label,count]) => {
    const row = element("div", undefined, "bar");
    const bar = element("meter");
    bar.max = max; bar.value = count; bar.setAttribute("aria-label", human(label));
    row.append(element("span", human(label)), bar, element("b", display(count)));
    return row;
  }));
  if (!entries.length) $(id).append(element("span", counts ? "No observations" : na, "unavailable"));
}
let offset = 0, sequence = 0, searchTimer, refreshTimer;
const filterIds = ["severity", "domain", "exception_type"];
function renderAlerts(a) {
  const count = key => a ? a.counts.severity[key] || 0 : null;
  cards("alertmetrics", [["Observations", a?.total], ["Open alerts", a?.open], ["Critical", count("CRITICAL"), "red"],
    ["High", count("HIGH"), "amber"], ["Medium", count("MEDIUM")]]);
  chart("domains", a?.counts.domain); chart("types", a?.counts.exception_type);
  for (const key of filterIds) {
    const select = $(key), selected = select.value;
    const options = new Set(Object.keys(a?.counts[key] || {}));
    if (selected) options.add(selected);
    select.replaceChildren(new Option("All", ""), ...Array.from(options).sort().map(v => new Option(human(v),v)));
    select.value = selected;
  }
  const cell = (text, secondary, cls) => {
    const td = element("td"); td.append(element("span", text, cls));
    if (secondary) td.append(element("small", secondary));
    return td;
  };
  $("rows").replaceChildren(...(a?.rows || []).map(r => {
    const tr = element("tr");
    tr.append(cell(r.record_id, human(r.domain)), cell(r.severity, r.status, r.severity === "CRITICAL" ? "red" : r.severity === "HIGH" ? "amber" : ""),
      cell(human(r.exception_type), r.changed_fields.join(", ") || "No changed fields"), cell(r.recommended_action),
      cell(timeText(r.source_result_timestamp), timeText(r.alert_created_at)));
    return tr;
  }));
  $("page").textContent = !a ? na : a.rows.length ? (offset+1)+"–"+(offset+a.rows.length)+" of "+a.matched : "No matching observations";
  $("prev").disabled = offset === 0; $("next").disabled = !a || offset+50 >= a.matched;
}
async function read(path) {
  try {
    const r = await fetch(path, {cache:"no-store"});
    return r.ok ? await r.json() : null;
  } catch { return null; }
}
async function refresh() {
  const seq = ++sequence;
  $("refresh").textContent = "Refreshing…";
  const params = new URLSearchParams({offset:String(offset)});
  for (const key of [...filterIds,"q"]) if ($(key).value) params.set(key,$(key).value);
  const [o,a,q] = await Promise.all([read("/api/overview"),read("/api/alerts?"+params),read("/api/queue")]);
  if (seq !== sequence) return;
  const f=o?.full, latest=q?.latest, p=latest?.result, b=o?.benchmark;
  $("scope").textContent = f ? human(f.scope) : "Full report unavailable";
  cards("records", [["Shore records",f?.shore_records],["Ship records",f?.ship_records],["Matched",f?.matched_records,"teal"],["Exceptions",f?.exception_count,"amber"]]);
  details("fullmetrics",[["Processing duration",display(f?.processing_seconds," s")],["Application-body exchange",display(f?.exchange_bytes," B")],["Application-body reduction",display(f?.reduction_percent,"%")]]);
  $("reportdate").textContent="Full report timestamp · "+timeText(f?.source_timestamp);
  renderAlerts(a);
  $("latest").textContent="Latest acknowledged result · "+human(p?.scope);
  details("perfmetrics", [["Requested records","requested_records",""],["Matched records","matched_records",""],["Detected exceptions","exception_count",""],
    ["Manifest body","manifest_bytes_received"," B"],["Field request body","field_request_bytes"," B"],["Field response body","field_response_bytes"," B"],
    ["Application-body exchange","total_exchange_bytes"," B"],["Manifest request duration","manifest_request_seconds"," s"],["Processing duration","total_processing_seconds"," s"]]
    .map(([label,key,unit]) => [label,display(p?.[key],unit)]));
  details("queuemetrics",[...["PENDING","PROCESSING","ACKED","FAILED"].map(s=>[s,display(q?.counts[s])]),["Total messages",display(q?.total)],["Latest acknowledged attempts",display(latest?.attempts)]]);
  details("evidence",b ? [["Full reconciliation",display(b.full_seconds," s")],["Selective comparison",display(b.selective_seconds," s")],
    ["Retry",display(b.retry_seconds," s")],["Unit tests passed",display(b.unit_tests_passed)],["Acceptance scenarios passed",display(b.acceptance_scenarios_passed)],["Evidence timestamp",timeText(b.source_timestamp)]] : [["Supplied evidence",na]]);
  details("dates",[["Dashboard refreshed",timeText(o?.refreshed_at || new Date().toISOString())],["Latest ACKED result",timeText(latest?.source_timestamp)],
    ["Latest alert created",timeText(a?.latest_alert_created_at)],["Last alert processor invocation",na]]);
  const missing=[!f && "full report",!a && "alerts database",!q && "queue database",latest && !p && "ACKED result metrics",!b && "optional benchmark evidence"].filter(Boolean);
  $("warning").textContent=missing.length ? "Unavailable · "+missing.join(", ") : "";
  $("refresh").textContent="↻  Refresh";
}
$("refresh").addEventListener("click",refresh);
$("auto").addEventListener("change",()=>{clearInterval(refreshTimer); if($("auto").checked) refreshTimer=setInterval(refresh,30000);});
for(const id of filterIds) $(id).addEventListener("change",()=>{offset=0;refresh();});
$("q").addEventListener("input",()=>{clearTimeout(searchTimer); offset=0; searchTimer=setTimeout(refresh,220);});
$("prev").addEventListener("click",()=>{offset=Math.max(0,offset-50);refresh();});
$("next").addEventListener("click",()=>{offset+=50;refresh();});
refresh();


const routeLinks = [...document.querySelectorAll(".appnav [data-route]")];
const sections = [...document.querySelectorAll("main > .view")];
function showRoute() {
  const target = document.getElementById(location.hash.slice(1));
  const view = target?.closest("article.view") || $("challenge");
  for (const section of sections) section.hidden = section !== view;
  for (const link of routeLinks) {
    if (link.dataset.route === view.id) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  document.title = routeLinks.find(link => link.dataset.route === view.id).textContent + " · VOYAGE 360";
  if (target && target !== view) target.scrollIntoView();
  else window.scrollTo(0, 0);
}
for (const button of document.querySelectorAll("[data-diagram]")) {
  button.addEventListener("click", () => {
    for (const choice of document.querySelectorAll("[data-diagram]")) {
      const selected = choice === button;
      choice.setAttribute("aria-pressed", String(selected));
      $(choice.getAttribute("aria-controls")).hidden = !selected;
    }
  });
}
window.addEventListener("hashchange", showRoute);
showRoute();

// The laboratory owns its run state independently of historical dashboard refreshes.
let networkView = null, networkPending = false;
const laboratory = {
  catalog: null, token: null, id: null, run: null, events: [], alerts: [],
  online: false, busy: false, active: false, replay: -1, timer: null
};
const expectations = {
  HEALTHY_BASELINE: "Aligned fixtures; zero exceptions and alerts.",
  FINANCIAL_FAILURE: "One missing settlement and one amount mismatch; two critical observations.",
  KYC_MISMATCH: "One photo fingerprint mismatch; one critical observation.",
  MULTIPLE_FAILURES: "Six exceptions across four domains; four critical and two high observations."
};
const labNodes = [
  ["fixtures", "Synthetic stores"], ["reconciliation", "Fingerprint comparison"],
  ["dispatcher", "Durable queue"], ["alerts", "Alert processor"]
];
const nodeElements = new Map();
for (const [key,label] of labNodes) {
  const node = element("span", label);
  document.querySelector(".lab-flow").append(node);
  nodeElements.set(key,node);
}

async function demoRequest(path, body) {
  const options = {mode:"same-origin", credentials:"same-origin", cache:"no-store"};
  if (body !== undefined) {
    options.method = "POST";
    options.headers = {"Content-Type":"application/json","X-CSRF-Token":laboratory.token};
    options.body = JSON.stringify(body);
  }
  const response = await fetch("/api/demo/" + path, options);
  if (response.status !== ((path === "start" || path.startsWith("network/")) ? 202 : 200)) throw response.status;
  return response.json();
}
function terminal(run) {
  return run?.state === "COMPLETED" || run?.state === "FAILED";
}
function labControls() {
  const l = laboratory;
  const locked = l.busy || l.active || !l.online || !l.token || networkPending || networkView?.reserved;
  const networkScenario = networkStartAction($("lab-scenario").value);
  $("lab-start").disabled = (networkScenario && !networkView?.actions?.includes(networkScenario)) || locked || !$("lab-scenario").value || !$("lab-size").value;
  $("lab-size").disabled = $("lab-scenario").disabled = locked;
  $("lab-reset").disabled = locked || !l.id;
  $("lab-connect").hidden = l.online || l.busy;
  $("lab-download").disabled = !terminal(l.run);
  $("lab-replay").disabled = !terminal(l.run) || !l.events.length;
  $("lab-expected").textContent = expectations[$("lab-scenario").value] || na;
}
function drawEvents() {
  const l = laboratory, replaying = l.replay >= 0;
  const events = replaying ? l.events.slice(0,l.replay+1) : l.events;
  $("lab-steps").hidden = !replaying;
  $("lab-replay").textContent = replaying ? "Show complete timeline" : "Replay recorded events";
  $("lab-position").textContent = "Recorded event " + (l.replay+1) + " of " + l.events.length;
  $("lab-back").disabled = l.replay <= 0;
  $("lab-forward").disabled = l.replay >= l.events.length-1;
  $("lab-events").replaceChildren(...events.map(e => {
    const item = element("li");
    item.append(element("time",timeText(e.timestamp)),element("b",e.description),
      element("small",[e.stage,e.component,e.severity,e.outcome].join(" · ")));
    return item;
  }));
  const recent = events.at(-1);
  const prototypeIds = {dispatcher:"outbox", reconciliation:"dispatcher", alerts:"alerts"};
  for (const [key,node] of nodeElements) {
    const seen = events.some(e=>e.component === key);
    const state = recent?.component === key ? "active" : seen ? "observed" : "idle";
    node.dataset.state = state;
    if (prototypeIds[key]) $("arch-prototype-"+prototypeIds[key]).dataset.state = state;
  }
}
function drawLab() {
  const l = laboratory, r = l.run, c = r?.comparison, t = r?.timings_seconds;
  const complete = r?.state === "COMPLETED";
  $("lab-stage").textContent = !l.online ? "Connection unavailable" : r?.state || (l.active ? "Run accepted" : "Ready");
  $("lab-identity").textContent = l.id ? [human(r?.scenario_id), l.id, r?.execution_mode || "Awaiting evidence"].join(" · ") : "No run selected";
  const count = key => r?.severity_counts ? (r.severity_counts[key] ?? 0) : null;
  cards("lab-kpis", [["Dataset size",r?.dataset_size],["Shore records",c?.shore_records],["Ship records",c?.ship_records],
    ["Matched records",c?.matched_records,"teal"],["Exceptions",c?.exception_count,"amber"],["Critical alerts",count("CRITICAL"),"red"],
    ["High alerts",count("HIGH"),"amber"],["Medium alerts",count("MEDIUM")]]);
  details("lab-processing",[["Queue status",r?.queue?.status || na],["Processing attempts",display(r?.queue?.attempts)],
    ["Modeled application-body exchange",display(c?.simulated_exchange_bytes," B")],
    ["Reconciliation duration",display(t?.reconciliation," s")],["Total execution duration",display(t?.end_to_end," s")]]);
  $("lab-assessment").textContent = complete && l.online ?
    [r.sla.assessment, ...(t.source_change_to_alert == null ? [] : [display(t.source_change_to_alert," s")])].join(" · ") :
    "No completed SLA assessment";
  $("lab-meter").hidden = !complete || !l.online || t?.source_change_to_alert == null;
  if (!$("lab-meter").hidden) $("lab-meter").value = t.source_change_to_alert;
  drawEvents();
  const potentialImpact = {
    financial: "Revenue protection and settlement integrity. A ledger discrepancy may delay or misstate settlement.",
    kyc: "Passenger experience and compliance. A document discrepancy may require another identity check at boarding.",
    guest: "Boarding efficiency and passenger satisfaction. Inconsistent guest status may send a passenger to the service desk.",
    voyage: "Operational continuity. Conflicting voyage status may leave teams working from different schedules."
  };
  const investigations = l.alerts.map(a=>{
    const panel = element("details"), summary = element("summary",a.record_id+" · "+a.severity+" · "+human(a.exception_type));
    panel.append(summary,element("p","Business domain · "+human(a.domain)),
      element("p","Changed fields · "+(a.changed_fields.join(", ") || "None recorded")),element("p","Potential customer impact \u00b7 "+(potentialImpact[a.domain] || "Requires operational assessment")),
      element("p","Recommended action \u00b7 "+a.recommended_action), element("small","Resolution requires confirmation by the responsible team."));
    return panel;
  });
  $("lab-alerts").replaceChildren(...(investigations.length ? investigations :
    [element("p",complete ? "No alert observations persisted for this run." : "Awaiting current-run observations.", "meta")]));
  labControls();
}
function setRun(id) {
  clearTimeout(laboratory.timer);
  Object.assign(laboratory,{id,run:null,events:[],alerts:[],active:Boolean(id),replay:-1});
}
function labError(code) {
  clearTimeout(laboratory.timer);
  laboratory.online = false;
  const messages = {400:"The simulation request was rejected.",403:"Session unavailable. Reconnect from the configured browser origin.",
    409:"Another job is active. Reconnect to follow its recorded progress.",404:"Run evidence is unavailable."};
  $("lab-feedback").textContent = messages[code] || "Unable to confirm simulation state. Reconnect before starting another run.";
  drawLab();
}
async function pollLab() {
  const id = laboratory.id, path = "runs/"+encodeURIComponent(id);
  try {
    const run = await demoRequest(path);
    if (run.run_id !== id) throw 404;
    const [events,alerts] = await Promise.all([demoRequest(path+"/events"),demoRequest(path+"/alerts")]);
    if (id !== laboratory.id) return;
    Object.assign(laboratory,{run,events,alerts,active:!terminal(run)});
    drawLab();
    if (!terminal(run)) laboratory.timer = setTimeout(pollLab,500);
  } catch (code) {
    if (id === laboratory.id) labError(code);
  }
}
async function connectLab() {
  if (laboratory.busy) return;
  laboratory.busy = true;
  labControls();
  try {
    const [catalog,status] = await Promise.all([demoRequest("scenarios"), demoRequest("status")]);
    const old = $("lab-scenario").value, size = $("lab-size").value;
    $("lab-scenario").replaceChildren(...catalog.scenarios.map(s=>{
      const option = new Option(human(s.scenario_id)+(s.available ? "" : " · Phase 4"),s.scenario_id);
      option.disabled = !s.available;
      return option;
    }));
    $("lab-scenario").value = catalog.scenarios.some(s=>s.available && s.scenario_id===old) ? old :
      catalog.scenarios.find(s=>s.available)?.scenario_id || "";
    $("lab-size").replaceChildren(...catalog.dataset_sizes.map(n=>new Option(display(n),String(n))));
    $("lab-size").value = String(catalog.dataset_sizes.includes(Number(size)) ? size :
      catalog.dataset_sizes.includes(20000) ? 20000 : catalog.dataset_sizes[0]);
    setRun(status.run_id);
    Object.assign(laboratory,{catalog,token:status.csrf_token || null,online:true});
    $("lab-feedback").textContent = status.enabled ? "" : "Simulation execution is disabled on this server.";
    if (status.run_id) await pollLab();
  } catch(code) {labError(code);}
  finally {laboratory.busy=false; drawLab();}
}
async function mutateLab(action) {
  if ($("lab-"+action).disabled || laboratory.busy) return;
  const networkAction = networkStartAction($("lab-scenario").value);
  if (action === "start" && networkAction) {
    $("network-resilience").scrollIntoView();
    return actNetwork(networkAction);
  }
  laboratory.busy = true;
  labControls();
  try {
    const body = action === "start" ? {scenario_id:$("lab-scenario").value,dataset_size:Number($("lab-size").value)} : {};
    const outcome = await demoRequest(action,body);
    setRun(outcome.run_id);
    $("lab-feedback").textContent = action === "reset" ? "Selection reset. Previous evidence is retained." : "";
    if (laboratory.id) await pollLab();
  } catch(code) {labError(code);}
  finally {laboratory.busy=false; drawLab();}
}
$("lab-scenario").addEventListener("change",labControls);
for (const action of ["start","reset"]) $("lab-"+action).addEventListener("click",()=>mutateLab(action));
$("lab-connect").addEventListener("click",connectLab);
$("lab-replay").addEventListener("click",()=>{laboratory.replay = laboratory.replay<0 ? 0 : -1; drawEvents();});
$("lab-back").addEventListener("click",()=>{laboratory.replay--; drawEvents();});
$("lab-forward").addEventListener("click",()=>{laboratory.replay++; drawEvents();});
$("lab-download").addEventListener("click",()=>{
  if (!terminal(laboratory.run)) return;
  const url = URL.createObjectURL(new Blob([JSON.stringify(laboratory.run,null,2)],{type:"application/json"}));
  const link = element("a"); link.href=url; link.download="voyage360-"+laboratory.id+".json"; link.click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
});
connectLab();

/* Planning assumptions are browser-local and independent of operational evidence. */
const money = new Intl.NumberFormat("en-US", {style:"currency", currency:"USD", maximumFractionDigits:0});
const percentage = n => n === null ? "Undefined at zero price" : n.toFixed(1) + "%";
function customerEconomics(a) {
  const reconciliation = a.voyages * a.hours * a.reconRate;
  const guest = a.voyages * a.exceptions * a.reduction / 100 * a.minutes / 60 * a.deskRate;
  const capacity = reconciliation + guest;
  const avoidance = a.incidents * a.loss * a.risk / 100;
  return {reconciliation, guest, capacity, avoidance, gross:capacity + avoidance};
}
function accountEconomics(a) {
  const total = a.land + a.expand + a.cross + a.retain;
  const profit = total * a.margin / 100;
  return {total, recurring:a.retain, cost:total-profit, profit, margin:total ? profit/total*100 : null};
}
function reuseEconomics(a) {
  const saved = a.effort * a.reuse / 100 * (1-a.adapt/100);
  const adjusted = a.effort-saved;
  const traditionalCost = a.effort*a.rate+a.other;
  const cost = adjusted*a.rate+a.other;
  const baseline = a.price ? (a.price-traditionalCost)/a.price*100 : null;
  const margin = a.price ? (a.price-cost)/a.price*100 : null;
  return {saved, adjusted, traditionalCost, cost, baseline, margin, impact:a.price ? margin-baseline : null};
}
function bindValueModel(id, render) {
  const form = $(id+"-inputs");
  const fields = [...form.querySelectorAll("input")];
  function update() {
    const invalid = fields.filter(field => !field.validity.valid || !Number.isFinite(field.valueAsNumber));
    for (const field of fields) field.setAttribute("aria-invalid", String(invalid.includes(field)));
    const chart = form.parentElement.querySelector(".effort-bars");
    if (chart) chart.hidden = invalid.length > 0;
    $(id+"-error").textContent = invalid.length ?
      "Check " + invalid[0].parentElement.textContent.trim() + ". Enter a value from " + invalid[0].min + " to " + invalid[0].max + "." : "";
    if (invalid.length) {
      $(id+"-results").replaceChildren();
      return;
    }
    const values = Object.fromEntries(fields.map(field=>[field.name,field.valueAsNumber]));
    details(id+"-results",render(values));
  }
  form.addEventListener("input",update);
  form.addEventListener("reset",()=>queueMicrotask(update));
  form.addEventListener("submit",event=>event.preventDefault());
  update();
}
bindValueModel("customer-model",a=>{
  const v = customerEconomics(a);
  return [["Reconciliation capacity",money.format(v.reconciliation)],["Guest handling capacity",money.format(v.guest)],
    ["Combined labor capacity",money.format(v.capacity)],["Expected loss avoidance",money.format(v.avoidance)],
    ["Gross annual economic benefit",money.format(v.gross)]];
});
bindValueModel("account-model",a=>{
  const v = accountEconomics(a);
  return [["Total opportunity",money.format(v.total)],["Annual recurring opportunity",money.format(v.recurring)],
    ["Estimated delivery cost",money.format(v.cost)],["Gross profit",money.format(v.profit)],["Gross margin",percentage(v.margin)]];
});
bindValueModel("reuse-model",a=>{
  const v = reuseEconomics(a);
  for (const [id,value] of [["effort-before",a.effort],["effort-after",v.adjusted]]) {
    $(id).max = Math.max(1,a.effort);
    $(id).value = value;
    $(id).textContent = display(value," hours");
  }
  return [["Engineering effort saved",display(v.saved," h")],["Adjusted engineering effort",display(v.adjusted," h")],
    ["Traditional delivery cost",money.format(v.traditionalCost)],["Adjusted delivery cost",money.format(v.cost)],
    ["Traditional gross margin",percentage(v.baseline)],["Illustrative adjusted margin",percentage(v.margin)],
    ["Margin change",v.impact === null ? na : v.impact.toFixed(1)+" percentage points"]];
});

function networkStartAction(scenario) {
  if (scenario === "SATELLITE_OUTAGE_RECOVERY") return "initialize";
  if (scenario === "FULL_CONSTRAINED_RECONCILIATION") return "full";
  return null;
}
const netActions = {
  initialize:"Initialize outage scenario", disconnect:"Disconnect satellite", submit:"Submit six-record comparison",
  restore:"Restore satellite", retry:"Retry eligible message", reset:"Reset network run", full:"Run full comparison"
};
const netButtons = {};
for (const [key,label] of Object.entries(netActions)) {
  const button = element("button", label);
  button.disabled = true;
  button.addEventListener("click",()=>actNetwork(key));
  netButtons[key]=button;
  $("net-buttons").append(button);
}
function drawNetwork() {
  const n = networkView, r = n?.run, t = r?.timings, q = n?.queue, result = r?.result;
  const connected = n?.available ? n.proxy_enabled : null;
  $("net-link").textContent = connected === null ? "Proxy state unknown" : connected ? "Proxy listener enabled" : "Proxy disconnected";
  $("net-link").dataset.state = connected === false ? "down" : connected ? "up" : "unknown";
  $("net-storage").textContent = q ? "Queue \u00b7 "+q.status : "Durable queue / alerts";
  $("net-storage").dataset.state = q?.status==="ACKED" ? "up" : q ? "waiting" : "unknown";
  $("net-state").textContent = n?.available ? n.state : "Runner unavailable";
  $("net-state").className = "tag "+(connected === false ? "red" : n?.state==="COMPLETED" ? "teal" : "amber");
  for (const [key,button] of Object.entries(netButtons)) {
    button.disabled = networkPending || laboratory.active || laboratory.busy || !laboratory.online ||
      !laboratory.token || !n?.actions?.includes(key);
  }
  for (const option of $("lab-scenario").options) {
    if (networkStartAction(option.value)) option.disabled = !n?.available;
  }
  details("net-queue",[
    ["Proxy listener",connected===null ? na : connected ? "Enabled" : "Disconnected"],
    ["Restricted profile",n?.profile ? n.profile.downstream_kbps+" kbps down · "+n.profile.upstream_latency_ms+" / "+n.profile.downstream_latency_ms+" ms up / down" : na],
    ["Data confidence",r?.confidence || "UNKNOWN"],["Durable message",q?.message_id || na],
    ["Queue status",q?.status || na],["Attempts",display(q?.attempts)],
    ["Eligible in",q?.status==="PENDING" ? display(Math.ceil(n.retry_in_seconds)," s") : na],
    ["Following dispatch",r?.subsequent_dispatch || na]]);
  details("net-result",[["Scope",r?.mode || na],["Outage",display(t?.outage_seconds," s")],
    ["Retry eligibility delay",display(t?.retry_eligibility_wait_seconds," s")],
    ["Pending before operator retry",display(t?.pending_before_retry_seconds," s")],["Successful comparison",display(result?.total_processing_seconds," s")],
    ["Request to acknowledgment",display(t?.request_to_ack_seconds," s")],["Outage start to acknowledgment",display(t?.outage_to_ack_seconds," s")],
    ["Alert generation",display(t?.alert_generation_seconds," s")],["Shore / ship records",result ? result.shore_records+" / "+result.ship_records : na],
    ["Matched",display(result?.matched_records)],["Detected exceptions",display(result?.exception_count)],
    ["Application-body exchange",display(result?.total_exchange_bytes," B")],["Persisted alerts",display(r?.alert_counts?.total_alerts)],
    ["Critical / high",r?.alert_counts ? (r.alert_counts.severity_counts.CRITICAL || 0)+" / "+(r.alert_counts.severity_counts.HIGH || 0) : na]]);
  $("net-events").replaceChildren(...(r?.events || []).map(e=>element("li",timeText(e.at)+" · "+e.state+" · "+e.description)));
  const impact = {guest:"Passenger boarding experience",financial:"Settlement integrity",kyc:"Compliance and identity verification",voyage:"Operational continuity"};
  $("net-impacts").replaceChildren(...(r?.alerts || []).map(a=>element("p",a.record_id+" · "+a.severity+" · "+impact[a.domain]+" — "+a.recommended_action)));
  labControls();
}
let netPollTimer, netRevision=0;
async function refreshNetwork() {
  const revision=++netRevision;
  clearTimeout(netPollTimer);
  let view;
  try {view=await demoRequest("network");} catch {view=null;}
  if (revision!==netRevision) return;
  networkView=view;
  drawNetwork();
  netPollTimer=setTimeout(refreshNetwork,view?.reserved ? 850 : 5000);
}
async function actNetwork(action) {
  if (networkPending || netButtons[action].disabled) return;
  networkPending=true;
  drawNetwork();
  try {
    await demoRequest("network/"+action,{});
    $("net-feedback").textContent="Action accepted · "+netActions[action];
  } catch(code) {
    $("net-feedback").textContent=code===409 ? "Action unavailable in the current state." :
      code===403 ? "Session unavailable. Reconnect to the laboratory." : "Network action could not be confirmed.";
    if(code===403) labError(code);
  } finally {
    networkPending=false;
    await refreshNetwork();
  }
}
refreshNetwork();

let investigationCases = [];
function drawInvestigation() {
  const item = investigationCases.find(c => c.case_id === $("case-choice").value);
  if (!item) return;
  const list = (id, lines) => $(id).replaceChildren(...lines.map(line => element("li", line)));
  const first = item.timeline[0];
  $("case-context").textContent = [item.provenance === "synthetic" ? "Synthetic vendor-format examples" : "Observed prototype evidence",
    "Grouped by " + item.basis, first.run_id && "Run " + first.run_id,
    first.correlation_id && "Correlation " + first.correlation_id, first.voyage_id && "Voyage " + first.voyage_id].filter(Boolean).join(" · ");
  $("case-events").replaceChildren(...item.timeline.map(e => {
    const li = element("li");
    li.append(element("small", timeText(e.timestamp) + " · " + e.provenance),
      element("b", e.source + " · " + human(e.event_type)),
      element("span", e.description), element("small", [e.severity, e.component, e.record_id, e.voyage_id].filter(Boolean).join(" · ")),
      element("code", e.evidence_ref));
    return li;
  }));
  const alerts = item.timeline.filter(e => item.alert_refs.includes(e.evidence_ref));
  list("case-alerts", alerts.length ? alerts.map(e => e.record_id + " · " + e.severity + " · " + human(e.event_type) + " · " + e.evidence_ref)
    : ["No persisted alert in this case."]);
  const edges = item.impact.depends_on.map(pair => {
    const row = element("li");
    for (const [index, name] of pair.entries()) {
      if (index) row.append(element("span", "→", "dependency-arrow"));
      const node = element("span", name, "service-node");
      if (item.impact.evidenced.includes(name)) node.classList.add("in-evidence");
      row.append(node);
    }
    return row;
  });
  if (item.impact.unknown || !edges.length) edges.push(element("li", "Dependency relationship unknown."));
  $("case-impact").replaceChildren(...edges);
  $("case-hypothesis").textContent = item.hypothesis;
  list("case-citations", item.references);
  list("case-gaps", [...item.conflicts, ...item.missing]);
  $("case-owner").textContent = item.runbook + " · " + item.owner;
  $("case-action").textContent = item.recommendation;
  $("case-approval").textContent = item.approval;
}
$("case-choice").addEventListener("change", drawInvestigation);
$("investigate").addEventListener("click", async () => {
  const button = $("investigate"), select = $("case-choice"), previous = select.value;
  button.disabled = true;
  $("case-status").textContent = "Reading saved evidence…";
  try {
    const result = await read("/api/investigations");
    investigationCases = result?.cases || [];
    $("case-workspace").hidden = !investigationCases.length;
    select.replaceChildren(...investigationCases.map(c => {
      const first = c.timeline[0];
      return new Option((c.provenance === "observed" ? "Observed" : "Synthetic") + " · " +
        (first.record_id || first.component) + " · " + timeText(first.timestamp) + " · " + c.case_id.slice(0,8), c.case_id);
    }));
    if (investigationCases.some(c => c.case_id === previous)) select.value = previous;
    $("case-status").textContent = result ? [investigationCases.length + " evidence groups · " + result.window_minutes +
      "-minute window", ...result.warnings].join(" · ") : "Investigation evidence unavailable.";
    drawInvestigation();
  } finally { button.disabled = false; }
});


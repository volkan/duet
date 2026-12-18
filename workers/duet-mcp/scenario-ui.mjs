// The Worker serves one self-contained MCP Apps resource. No remote assets or model calls.
export const scenarioHtml = `<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Duet · Decision</title>
<style>
:root { color-scheme:light dark; font:15px/1.45 system-ui,sans-serif; --accent:light-dark(#194fc1,#9dbdff);
  --line:light-dark(#dce1ea,#424856); --ink:light-dark(#17202f,#f4f6fb); --muted:light-dark(#526174,#bbc5d8) }
* { box-sizing:border-box }
body { margin:0; color:var(--ink); background:transparent; font-variant-numeric:tabular-nums }
main { padding:16px; max-width:760px; margin:auto }
h2,p { margin:0; overflow-wrap:anywhere }
h2 { font-size:1.24rem; letter-spacing:-.02em }
p { color:var(--muted); font-size:.92rem }
#summary { margin:4px 0 16px }
#totals { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(150px,100%),1fr)); gap:10px }
article { border:1px solid var(--line); padding:12px; border-radius:14px; min-width:0 }
article.win { background:light-dark(#edf4ff,#172742); border-color:var(--accent); color:var(--accent) }
strong,small { display:block; overflow-wrap:anywhere }
strong { font-size:1.22rem }
small { color:var(--muted); font-size:.86rem }
label,.ends,.actions { display:flex; flex-wrap:wrap; justify-content:space-between; gap:8px }
label { margin-top:16px; font-weight:550 }
output { color:var(--accent); overflow-wrap:anywhere }
label { margin-bottom:5px }
input { width:100%; min-height:32px; accent-color:var(--accent); margin:0; cursor:pointer }
.ends { font-size:.85rem; color:var(--muted) }
.actions { margin:15px 0 8px; justify-content:flex-start }
button { min-height:42px; padding:8px 14px; cursor:pointer; font:inherit; font-weight:550;
  color:inherit; background:transparent; border:1px solid var(--line); border-radius:10px }
#tie { color:light-dark(white,#12203a); background:var(--accent); border-color:var(--accent) }
button:disabled { opacity:.5; cursor:default }
:focus-visible { outline:3px solid var(--accent); outline-offset:3px }
</style></head>
<body><main>
<p id="fallback" role="status">See the comparison in the chat.</p>
<div id="card" hidden>
<div aria-live="polite" aria-atomic="true"><h2 id="winner"></h2><p id="summary"></p></div>
<div id="totals">
  <article id="left"><b>A</b><strong id="amountA"></strong><small id="formula"></small></article>
  <article id="right"><b>B</b><strong id="amountB"></strong><small id="fixed"></small></article>
</div>
<label for="change"><span id="label"></span><output id="current" for="change"></output></label>
<input id="change" type="range">
<div class="ends"><span id="min"></span><span id="max"></span></div>
<div class="actions"><button id="tie" type="button"></button><button id="reset" type="button"></button></div>
<p id="local"></p></div>
</main><script>
"use strict";
const el = id => document.getElementById(id);
const slider = el("change");
const version = "2026-01-26";
let ready = false;
let origin;
let scenario;
let locale = window.openai?.locale || navigator.language;
const milli = n => Math.round(n * 1000);
const valid = n => Number.isFinite(n) && Math.abs(n) <= 1e9 && milli(n) / 1000 === n;
const units = {
  seconds:["s","sn"], minutes:["min","dk"], hours:["h","sa"], days:["days","gün"],
  items:["items","adet"], points:["pts","puan"], EUR:["EUR","EUR"], USD:["USD","USD"], TRY:["TRY","TRY"]
};

function translate(en, tr) {
  return String(locale).toLowerCase().startsWith("tr") ? tr : en;
}

function render() {
  const d = scenario;
  const x = milli(Number(slider.value));
  const a = milli(d.left_base) + x;
  const b = milli(d.right_base);
  const aWins = d.prefer === "lower" ? a < b : a > b;
  const leader = aWins ? "A" : "B";
  const fmt = new Intl.NumberFormat(translate("en", "tr"), { maximumFractionDigits: 3 });
  const num = n => fmt.format(n / 1000);
  const amount = n => num(n) + " " + translate(...units[d.left_unit]);
  el("winner").textContent = a === b ? translate("A and B tie", "A ve B eşit") :
    translate(leader + " leads by " + amount(Math.abs(a-b)), leader + " önde · Fark " + amount(Math.abs(a-b)));
  const goal = d.prefer === "lower" ? translate("Lower wins", "Küçük değer kazanır") :
    translate("Higher wins", "Büyük değer kazanır");
  el("summary").textContent = goal + " · " + translate("Tie at ", "Eşitlik noktası ") + amount(milli(d.threshold))
    + (d.threshold_in_range ? "" : translate(" (outside range)", " (aralık dışında)"));
  el("amountA").textContent = amount(a);
  el("amountB").textContent = amount(b);
  el("formula").textContent = num(milli(d.left_base)) + (x < 0 ? " − " : " + ") + num(Math.abs(x));
  el("fixed").textContent = translate("Fixed", "Sabit");
  el("left").classList.toggle("win", aWins || a === b);
  el("right").classList.toggle("win", !aWins);
  el("current").textContent = amount(x);
  slider.setAttribute("aria-valuetext", amount(x));
  el("min").textContent = num(milli(d.lower));
  el("max").textContent = num(milli(d.upper));
}

function show(d) {
  el("card").hidden = true;
  el("fallback").hidden = false;
  el("fallback").textContent = translate("See the comparison in the chat.", "Karşılaştırma için sohbete bak.");
  if (!d || ![d.left_base,d.right_base,d.lower,d.upper,d.value].every(valid)
      || d.value < d.lower || d.value > d.upper || !["lower","higher"].includes(d.prefer)
      || typeof d.left_unit !== "string" || !Object.hasOwn(units,d.left_unit) || d.left_unit !== d.right_unit || d.left_unit !== d.variable_unit) return;
  const limit = milli(d.right_base) - milli(d.left_base);
  if (d.threshold !== limit / 1000 || d.threshold_in_range !== (limit >= milli(d.lower) && limit <= milli(d.upper))) return;
  scenario = d;
  document.documentElement.lang = translate("en","tr");
  slider.min = d.lower;
  slider.max = d.upper;
  slider.step = [d.lower,d.upper,d.value,d.threshold].every(Number.isInteger) ? 1 : 0.001;
  slider.value = d.value;
  slider.disabled = d.lower === d.upper;
  el("label").textContent = translate("Amount added to A", "A’ya eklenen değer");
  el("tie").textContent = translate("Show tie", "Eşitliği göster");
  el("tie").disabled = !d.threshold_in_range;
  el("reset").textContent = translate("Reset", "Başa dön");
  el("local").textContent = translate("Changes stay in this card.", "Değişiklikler bu kartta kalır.");
  render();
  el("fallback").hidden = true;
  el("card").hidden = false;
}
slider.addEventListener("input", render);
el("tie").onclick = () => { slider.value = scenario.threshold; render(); };
el("reset").onclick = () => { slider.value = scenario.value; render(); };

function notify(method, params, id) {
  const message = {jsonrpc:"2.0", method, params};
  if (id !== undefined) message.id = id;
  window.parent.postMessage(message, origin && origin !== "null" ? origin : "*");
}
window.addEventListener("message", event => {
  if (event.source !== window.parent || (origin !== undefined && event.origin !== origin)) return;
  const data = event.data;
  if (data?.jsonrpc !== "2.0") return;
  if (!ready && data.id === 1 && data.result?.protocolVersion === version) {
    origin = event.origin;
    ready = true;
    const context = data.result.hostContext;
    locale = context?.locale || locale;
    if (["light","dark"].includes(context?.theme)) document.documentElement.style.colorScheme = context.theme;
    notify("ui/notifications/initialized", {});
    new ResizeObserver(() => notify("ui/notifications/size-changed",
      {height:Math.ceil(document.body.getBoundingClientRect().height)})).observe(document.body);
  } else if (ready && data.method === "ui/notifications/tool-result") {
    show(data.params?.isError ? null : data.params?.structuredContent);
  } else if (ready && data.method === "ui/notifications/tool-cancelled") {
    show(null);
  }
});
if (window.openai?.toolOutput) show(window.openai.toolOutput);
window.addEventListener("openai:set_globals", event => {
  const globals = event.detail?.globals;
  if (!ready && globals && Object.hasOwn(globals,"toolOutput")) show(globals.toolOutput);
});
if (window.parent !== window) notify("ui/initialize", {
  protocolVersion:version, appInfo:{name:"Duet",version:"0.3.0"}, appCapabilities:{}
}, 1);
</script></body></html>`;

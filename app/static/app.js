const pkr = new Intl.NumberFormat("en-PK", { maximumFractionDigits: 0 });
const pct = (x) => (x * 100).toFixed(1) + "%";
const COLORS = { "Lump sum": "#2563eb", "Monthly instalments": "#0f766e", "Risk-aware": "#c2410c" };
let chart;

async function getJSON(url, opts) {
  const r = await fetch(url, opts);
  if (!r.ok) throw new Error(`${url}: ${r.status}`);
  return r.json();
}

async function loadMarket() {
  const m = await getJSON("/market");
  document.getElementById("mk-last").textContent = pkr.format(m.last);
  const d = document.getElementById("mk-change");
  d.textContent = `${m.change >= 0 ? "+" : ""}${pkr.format(m.change)} (${pct(m.change_pct)})`;
  d.className = "delta " + (m.change >= 0 ? "up" : "down");
  document.getElementById("mk-date").textContent = m.date;
  if (m.live) document.getElementById("mk-live").textContent = "· live snapshot shown";
}

async function loadRisk() {
  const r = await getJSON("/risk");
  document.getElementById("risk-list").innerHTML = r.items.map((i) =>
    `<li><span>${i.symbol}</span><span class="pill ${i.risk}">${i.risk}</span></li>`).join("");
}

async function loadPipeline() {
  const m = await getJSON("/model-info");
  const p = m.pipeline || {};
  document.getElementById("synthetic-banner").hidden = !p.synthetic_data;
  const rows = [
    ["Last data update", p.last_ingestion], ["Data up to", m.data_date],
    ["Rows processed (Spark)", p.rows_processed ? pkr.format(p.rows_processed) : "–"],
    ["Model version", m.model_version],
    ["Model error (MAE)", `${m.mae} vs naive ${m.baseline_mae}`],
    ["Last gate decision", p.gate_decision || "–"], ["Build", p.build_number],
    ["Served by pod", m.pod],
  ];
  document.getElementById("pipe").innerHTML = rows.map(([k, v]) => `<dt>${k}</dt><dd>${v ?? "–"}</dd>`).join("");
}

async function runPlan(e) {
  if (e) e.preventDefault();
  const body = {
    amount: Number(document.getElementById("amount").value),
    months: Number(document.getElementById("months").value),
    risk: document.getElementById("risk").value,
  };
  const p = await getJSON("/plan", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  document.getElementById("period").textContent = `${p.period.from} to ${p.period.to}`;
  const s = p.suggestion;
  document.getElementById("suggestion").innerHTML =
    `Next month's KSE-100 risk is <span class="pill ${s.next_month_risk}">${s.next_month_risk}</span>. ` +
    `The risk-aware plan would invest <b>PKR ${pkr.format(s.invest_next_month)}</b> next month ` +
    `(normal instalment PKR ${pkr.format(s.base_instalment)}).`;
  const hist = Object.fromEntries((p.history?.strategies || []).map((h) => [h.name, h]));
  document.querySelector("#results tbody").innerHTML = p.strategies.map((st) => {
    const h = hist[st.name];
    return `<tr><td>${st.name}</td><td>PKR ${pkr.format(st.final_value)}</td><td>${pct(st.total_return)}</td>
      <td>${pct(st.max_drawdown)}</td><td>${h ? "PKR " + pkr.format(h.median_value) : "–"}</td>
      <td>${h ? pct(h.win_share) : "–"}</td></tr>`;
  }).join("");
  const data = {
    labels: p.labels,
    datasets: p.strategies.map((st) => ({ label: st.name, data: st.values, borderColor: COLORS[st.name],
      backgroundColor: COLORS[st.name], tension: 0.2, pointRadius: 2 })),
  };
  if (chart) { chart.data = data; chart.update(); }
  else chart = new Chart(document.getElementById("chart"), { type: "line", data,
    options: { interaction: { mode: "index", intersect: false },
      scales: { y: { ticks: { callback: (v) => pkr.format(v) } } } } });
}

window.addEventListener("DOMContentLoaded", () => {
  document.getElementById("plan-form").addEventListener("submit", runPlan);
  document.getElementById("refresh").addEventListener("click", loadPipeline);
  Promise.all([loadMarket(), loadRisk(), loadPipeline(), runPlan()]).catch((err) => console.error(err));
});

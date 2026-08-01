/* ═══════════════════════════════════════════════════════════
   IEMS — app.js  (Real-World Edition)
   7-step wizard:
     1. Budget & Setup  →  2. Package Comparison  →
     3. Weather Forecast →  4. Load & Solar Profiles →
     5. GA Optimization →  6. DQN Training  →  7. Report
   ═══════════════════════════════════════════════════════════ */

const API    = window.location.origin;
const STEPS  = 7;
const charts = {};

// ─── Global state ─────────────────────────────────────────
const S = {
  step        : 1,
  monthlyKwh  : 300,
  budgetInr   : 150000,
  lat         : 12.97,
  lon         : 77.59,
  city        : 'Bengaluru',
  solar_kw    : 3.0,   // set after GA
  battery_kwh : 5.0,

  // Data from each step
  budgetData  : null,
  weatherData : null,
  loadProfile : null,
  solarProfile: null,
  gaResult    : null,
  dqnResult   : null,
  reportData  : null,
};

// ═══════════════════════════════════════════════════════════
// STEP NAVIGATION
// ═══════════════════════════════════════════════════════════
async function goStep(n) {
  if (n < 1 || n > STEPS) return;

  // Update nav circles
  for (let i = 1; i <= STEPS; i++) {
    const el = document.getElementById(`nav${i}`);
    if (!el) continue;
    el.classList.remove('active', 'done');
    if (i < n)  { el.classList.add('done');   el.onclick = () => goStep(i); }
    if (i === n) { el.classList.add('active'); el.onclick = null; }
    if (i > n)   el.onclick = null;
  }

  // Progress bar
  document.getElementById('progressBar').style.width = `${(n / STEPS) * 100}%`;

  // Show/hide steps
  document.querySelectorAll('.wizard-step').forEach(s => s.classList.remove('active'));
  document.getElementById(`step${n}`).classList.add('active');
  S.step = n;
  window.scrollTo({ top: 0, behavior: 'smooth' });

  // Load data
  await loadStepData(n);
}

async function loadStepData(n) {
  if (n === 1) await updateBillPreview();
  if (n === 2) await loadPackages();
  if (n === 3) await loadWeather();
  if (n === 4) await loadProfiles();
  if (n === 5) await runGA();
  if (n === 6) await runDQN();
  if (n === 7) await loadReport();
}

// ═══════════════════════════════════════════════════════════
// SETUP HELPERS
// ═══════════════════════════════════════════════════════════
function syncInput(sliderId, inputId) {
  document.getElementById(inputId).value = document.getElementById(sliderId).value;
  onSetupChange();
}
function syncSlider(inputId, sliderId) {
  document.getElementById(sliderId).value = document.getElementById(inputId).value;
  onSetupChange();
}

let _debounceTimer;
function onSetupChange() {
  S.monthlyKwh = parseFloat(document.getElementById('monthlyKwh').value) || 300;
  S.budgetInr  = parseFloat(document.getElementById('budgetInr').value)  || 150000;
  clearTimeout(_debounceTimer);
  _debounceTimer = setTimeout(() => {
    updateBillPreview();
    updateBestPackagePreview();
  }, 400);
}

function updateLocation() {
  const sel = document.getElementById('citySelect');
  const [lat, lon] = sel.value.split(',').map(Number);
  S.lat  = lat;  S.lon = lon;
  S.city = sel.options[sel.selectedIndex].text.split(',')[0];
  document.getElementById('locationHint').textContent =
    `📡 Lat: ${lat} | Lon: ${lon} | ~4.5 peak sun hrs/day`;
}

// ─── Live bill preview ─────────────────────────────────────
async function updateBillPreview() {
  if (!S.monthlyKwh) return;
  try {
    const res  = await apiFetch('/api/economics/bill', { monthly_kwh: S.monthlyKwh });
    document.getElementById('billPreviewAmount').textContent = `₹ ${fmt(res.total_bill)}`;
    document.getElementById('billPreviewSub').textContent =
      `Avg tariff ₹${res.avg_tariff_per_unit}/unit  |  BESCOM Karnataka`;
    const el = document.getElementById('billSlabs');
    el.innerHTML = res.slab_breakdown.map(s =>
      `<div class="slab-row">
         <span>${s.slab} units × ₹${s.rate_per_unit}</span>
         <span class="slab-charge">₹${fmt(s.charge_inr)}</span>
       </div>`
    ).join('') +
    `<div class="slab-row">
       <span>Fixed + Fuel surcharge</span>
       <span class="slab-charge">₹${fmt(res.fixed_charge + res.fuel_adjustment)}</span>
     </div>`;
  } catch { /* silent on step-1 */ }
}

// ─── Live best-package preview on budget drag ──────────────
async function updateBestPackagePreview() {
  const MIN = 55000;
  const inf = document.getElementById('infeasibleCard');
  const bp  = document.getElementById('bestPackagePreview');

  if (S.budgetInr < MIN) {
    hide('bestPackagePreview'); show('infeasibleCard');
    document.getElementById('infMsg').textContent =
      `Minimum budget for solar: ₹${fmt(MIN)}. You need ₹${fmt(MIN - S.budgetInr)} more.`;
    return;
  }
  hide('infeasibleCard');

  try {
    const res = await apiFetch('/api/advisor/budget', {
      monthly_kwh: S.monthlyKwh, budget_inr: S.budgetInr,
      latitude: S.lat, longitude: S.lon,
    });
    if (!res.feasible || !res.best_package?.package) return;
    const br = res.best_package;
    const p  = br.package;

    document.getElementById('bpEmoji').textContent = p.emoji;
    document.getElementById('bpName').textContent  = p.name;
    document.getElementById('bpType').textContent  = p.type;
    document.getElementById('bpSpec').textContent  =
      `${p.solar_kw} kW solar${p.battery_kwh > 0 ? ` + ${p.battery_kwh} kWh battery` : ' (no battery)'}`;
    document.getElementById('bpFor').textContent   = p.best_for;
    document.getElementById('bpCost').textContent  = `₹${fmt(br.cost_after_subsidy)}`;
    document.getElementById('bpSaving').textContent =
      br.monthly_savings_inr
        ? `Save ₹${fmt(br.monthly_savings_inr)}/month`
        : '';
    document.getElementById('bpNote').textContent  = br.note || '';

    show('bestPackagePreview');
    S.budgetData = res;
  } catch { /* silent */ }
}

// ═══════════════════════════════════════════════════════════
// STEP 2 — PACKAGE COMPARISON
// ═══════════════════════════════════════════════════════════
async function loadPackages() {
  show('step2Loader'); hide('step2Content');
  try {
    const res = await apiFetch('/api/advisor/budget', {
      monthly_kwh: S.monthlyKwh, budget_inr: S.budgetInr,
      latitude: S.lat, longitude: S.lon,
    });
    S.budgetData = res;
    renderPackages(res);
    hide('step2Loader');
    show('step2Content');
    toast('✅ Package comparison ready');
  } catch (e) {
    hide('step2Loader');
    toast(`❌ Package error: ${e.message}`, 'error');
  }
}

function renderPackages(res) {
  const pkgs    = res.all_packages || [];
  const bestId  = res.best_package?.package?.id;
  const grid    = document.getElementById('packagesGrid');

  grid.innerHTML = pkgs.map(p => {
    const isAffordable = p.affordable;
    const isBest       = p.id === bestId;
    const cls = [
      'pkg-card',
      isAffordable ? 'affordable' : 'locked',
      isBest       ? 'selected'  : '',
    ].join(' ');
    const subsidy = p.subsidy_inr > 0
      ? `<div class="pkg-subsidy">🏛️ Subsidy ₹${fmt(p.subsidy_inr)} applied</div>` : '';
    const lock = !isAffordable
      ? `<div class="pkg-locked-badge">Over budget</div>` : '';

    return `
      <div class="${cls}" onclick="selectPackage('${p.id}')">
        ${lock}
        <div class="pkg-emoji">${p.emoji}</div>
        <div class="pkg-name">${p.name}</div>
        <div class="pkg-spec">${p.solar_kw} kW solar
          ${p.battery_kwh > 0 ? `+ ${p.battery_kwh} kWh battery` : '(no battery)'}</div>
        <div class="pkg-cost">₹${fmt(p.system_cost_inr)}</div>
        <div class="pkg-cost-sub">After subsidy</div>
        ${subsidy}
        <div class="pkg-divider"></div>
        <div class="pkg-stat"><span>Solar covers</span><span>${p.solar_covers_pct}%</span></div>
        <div class="pkg-stat"><span>Monthly save</span>
          <span class="pkg-saving-highlight">₹${fmt(p.monthly_savings_inr)}</span></div>
        <div class="pkg-stat"><span>Payback</span>
          <span>${p.payback_years ? `${p.payback_years} yrs` : 'N/A'}</span></div>
        <div class="pkg-highlights">
          ${(p.highlights || []).slice(0, 3).map(h =>
            `<div class="pkg-hi">${h}</div>`).join('')}
        </div>
      </div>`;
  }).join('');

  // Bar chart: savings vs cost
  buildChart('packagesChart', 'bar',
    pkgs.map(p => p.name),
    [
      {
        label: 'System Cost (₹)',
        data : pkgs.map(p => p.system_cost_inr),
        backgroundColor: pkgs.map(p => p.affordable
          ? 'rgba(245,158,11,.7)' : 'rgba(100,116,139,.3)'),
        borderRadius: 6, yAxisID: 'y',
      },
      {
        label: 'Monthly Savings (₹)',
        data : pkgs.map(p => p.monthly_savings_inr),
        backgroundColor: 'rgba(34,197,94,.7)',
        borderRadius: 6, yAxisID: 'y2', type: 'bar',
      },
    ],
    { dualAxis: true }
  );
}

function selectPackage(id) {
  // Highlight selected
  document.querySelectorAll('.pkg-card').forEach(c => c.classList.remove('selected'));
  const found = document.querySelector(`.pkg-card[onclick*="${id}"]`);
  if (found) found.classList.add('selected');

  // Update state with chosen package
  const pkg = S.budgetData?.all_packages?.find(p => p.id === id);
  if (pkg) {
    S.solar_kw    = pkg.solar_kw;
    S.battery_kwh = pkg.battery_kwh;
    toast(`✅ Selected: ${pkg.emoji} ${pkg.name} — ${pkg.solar_kw} kW + ${pkg.battery_kwh} kWh`);
  }
}

// ═══════════════════════════════════════════════════════════
// STEP 3 — 2-DAY WEATHER ADVISORY
// ═══════════════════════════════════════════════════════════
async function loadWeather() {
  show('step3Loader'); hide('step3Content');
  try {
    const res = await apiFetch('/api/weather/2day', {
      latitude: S.lat, longitude: S.lon, solar_kw: S.solar_kw || 3,
    });
    S.weatherData = res;
    renderWeather(res);
    hide('step3Loader');
    show('step3Content');
    toast('✅ Weather forecast loaded');
  } catch (e) {
    hide('step3Loader');
    toast(`❌ Weather error: ${e.message}`, 'error');
  }
}

function renderWeather(data) {
  // ── Alert strip ────────────────────────────────────────
  const alertEl = document.getElementById('alertStrip');
  alertEl.innerHTML = (data.alerts || []).map(a => `
    <div class="alert-card ${a.type}">
      <div class="alert-icon">${a.icon}</div>
      <div class="alert-body">
        <div class="alert-title">${a.title}</div>
        <div class="alert-message">${a.message}</div>
        <div class="alert-action">→ ${a.action}</div>
      </div>
    </div>`).join('') ||
    `<div class="alert-card info">
       <div class="alert-icon">ℹ️</div>
       <div class="alert-body">
         <div class="alert-title">Weather data loaded</div>
         <div class="alert-message">No critical alerts for the next 48 hours.</div>
       </div>
     </div>`;

  // ── Today & Tomorrow day cards ─────────────────────────
  renderDayCard('today',    data.today);
  renderDayCard('tomorrow', data.tomorrow);

  // ── 48-hr solar chart ──────────────────────────────────
  const todayH    = (data.today?.hourly    || []);
  const tomorrowH = (data.tomorrow?.hourly || []);
  const all48     = [...todayH, ...tomorrowH];
  const labels48  = all48.map(h => h.time_str);
  const solar48   = all48.map(h => h.solar_gen_kwh);
  const rain48    = all48.map(h => h.rain_prob_pct);
  const cloud48   = all48.map(h => h.cloud_pct);

  buildChart('weatherSolarChart', 'line', labels48, [
    {
      label: 'Solar Generation (kWh)',
      data : solar48,
      borderColor: '#f59e0b', backgroundColor: 'rgba(245,158,11,.15)',
      fill: true, tension: .4, pointRadius: 0,
    },
  ]);

  buildChart('weatherRainChart', 'line', labels48, [
    {
      label: 'Cloud Cover (%)',
      data : cloud48,
      borderColor: '#94a3b8', backgroundColor: 'rgba(148,163,184,.1)',
      fill: true, tension: .4, pointRadius: 0,
    },
    {
      label: 'Rain Probability (%)',
      data : rain48,
      borderColor: '#3b82f6', borderDash: [4, 3],
      fill: false, tension: .4, pointRadius: 0,
    },
  ]);
}

function renderDayCard(prefix, day) {
  if (!day) return;
  document.getElementById(`${prefix}Icon`).textContent  = day.overall_icon;
  document.getElementById(`${prefix}Cond`).textContent  = day.overall;

  const badge = document.getElementById(`${prefix}SolarBadge`);
  badge.innerHTML = `<div class="sb-val">${day.daily_solar_kwh} kWh</div>
                     <div class="sb-label">Solar today</div>`;

  document.getElementById(`${prefix}Stats`).innerHTML = `
    ${wdStat('☀️ Solar Score',  day.solar_score)}
    ${wdStat('🌡️ Avg Temp',    `${day.avg_temp_c}°C`)}
    ${wdStat('☁️ Cloud Cover', `${day.avg_cloud_pct}%`)}
    ${wdStat('🌧️ Rain Chance', `${day.max_rain_prob}%`)}`;

  const advEl = document.getElementById(`${prefix}Advisory`);
  advEl.className = `advisory-box ${day.advisory_type || 'info'}`;
  // Convert **bold** markdown to <strong>
  advEl.innerHTML = (day.advisory || '').replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>');

  document.getElementById(`${prefix}BestHours`).innerHTML =
    (day.best_hours || []).slice(0, 4).map(h =>
      `<div class="bh-pill">${h.time} (${h.solar_kwh} kWh)</div>`
    ).join('');
}

function wdStat(label, val) {
  return `<div class="wd-stat">
    <div class="ws-label">${label}</div>
    <div class="ws-val">${val}</div>
  </div>`;
}

// ═══════════════════════════════════════════════════════════
// STEP 4 — LOAD & SOLAR PROFILES
// ═══════════════════════════════════════════════════════════
async function loadProfiles() {
  show('step4Loader'); hide('step4Content');
  try {
    const [loadRes, solarRes] = await Promise.all([
      apiFetch('/api/generate/load', { monthly_kwh: S.monthlyKwh, num_days: 30, seed: 42 }),
      apiFetch('/api/solar/irradiance', {
        solar_kw: S.solar_kw || 3, latitude: S.lat, longitude: S.lon, year: 2022,
      }),
    ]);

    S.loadProfile  = loadRes.hourly_load;
    S.solarProfile = solarRes.hourly_solar;

    const avgLoad  = (loadRes.stats.total_kwh / 30).toFixed(1);
    const coverage = Math.min(100, (solarRes.total_kwh_30d / loadRes.stats.total_kwh * 100)).toFixed(0);

    document.getElementById('profileStats').innerHTML = `
      ${pill('⚡ Load (30d)',   `${loadRes.stats.total_kwh} kWh`, 'sp-solar')}
      ${pill('📊 Daily Avg',   `${avgLoad} kWh`,               'sp-blue')}
      ${pill('🔝 Peak',        `${loadRes.stats.peak_kw} kW`,  'sp-teal')}
      ${pill('☀️ Solar (30d)', `${solarRes.total_kwh_30d} kWh`,'sp-solar')}
      ${pill('🔋 Coverage',    `${coverage}%`,                 'sp-green')}`;

    const h24 = [...Array(24)].map((_,i) => `${i}:00`);
    buildChart('loadProfileChart',  'line', h24,
      [{ label:'Load kWh',  data: avg24h(loadRes.hourly_load),   borderColor:'#f59e0b', backgroundColor:'rgba(245,158,11,.1)', fill:true, tension:.4, pointRadius:2 }]);
    buildChart('solarProfileChart', 'line', h24,
      [{ label:'Solar kWh', data: avg24h(solarRes.hourly_solar), borderColor:'#22c55e', backgroundColor:'rgba(34,197,94,.1)',  fill:true, tension:.4, pointRadius:2 }]);

    const step = 4;
    const xs   = loadRes.hourly_load.filter((_,i)   => i % step === 0);
    const ss   = solarRes.hourly_solar.filter((_,i)  => i % step === 0);
    const labs = xs.map((_,i) => `H${i*step}`);
    buildChart('loadSolarChart', 'line', labs, [
      { label:'Load',  data:xs, borderColor:'#f59e0b', fill:false, tension:.3, pointRadius:0, borderWidth:1.5 },
      { label:'Solar', data:ss, borderColor:'#22c55e', fill:true, backgroundColor:'rgba(34,197,94,.08)', tension:.3, pointRadius:0, borderWidth:1.5 },
    ]);

    hide('step4Loader'); show('step4Content');
    toast('✅ Profiles ready');
  } catch(e) {
    hide('step4Loader');
    toast(`❌ Profile error: ${e.message}`, 'error');
  }
}

// ═══════════════════════════════════════════════════════════
// STEP 5 — GENETIC ALGORITHM
// ═══════════════════════════════════════════════════════════
async function runGA() {
  show('step5Loader'); hide('step5Content');
  try {
    const res = await apiFetch('/api/optimize/size', {
      monthly_kwh: S.monthlyKwh, budget_inr: S.budgetInr,
      latitude: S.lat, longitude: S.lon, year: 2022, num_days: 30,
      generations: 50, population_size: 30,
    });
    S.gaResult    = res;
    S.solar_kw    = res.optimal_solar_kw    ?? S.solar_kw;
    S.battery_kwh = res.optimal_battery_kwh ?? S.battery_kwh;
    renderGA(res);
    hide('step5Loader'); show('step5Content');
    toast('✅ GA optimisation complete');
  } catch(e) {
    hide('step5Loader');
    toast(`❌ GA error: ${e.message}`, 'error');
  }
}

function renderGA(d) {
  document.getElementById('optSolar').textContent   = `${d.optimal_solar_kw} kW`;
  document.getElementById('optBattery').textContent = `${d.optimal_battery_kwh} kWh`;
  document.getElementById('optCost').textContent    = `₹${fmt(d.system_cost_inr)}`;
  document.getElementById('optSavings').textContent = `₹${fmt(d.monthly_savings_inr)}/mo`;

  document.getElementById('gaMetrics').innerHTML = [
    metricPill('NPV (25 yr)',      `₹${fmt(d.npv_inr)}`,              '#22c55e'),
    metricPill('Payback',          d.payback_years ? `${d.payback_years} yrs` : 'N/A', '#14b8a6'),
    metricPill('Self-Sufficiency', `${d.self_sufficiency_pct}%`,       '#3b82f6'),
    metricPill('Grid Reduction',   `${d.grid_reduction_pct}%`,         '#f59e0b'),
    metricPill('Within Budget',    d.within_budget ? '✅ Yes' : '⚠️ No',
               d.within_budget ? '#22c55e' : '#f97316'),
  ].join('');

  const hist = d.ga_history || [];
  buildChart('gaChart', 'line', hist.map(h => `Gen ${h.generation}`), [
    { label:'Best NPV (₹k)', data:hist.map(h => h.best_fitness/1000), borderColor:'#f59e0b', backgroundColor:'rgba(245,158,11,.1)', fill:true, tension:.4, pointRadius:0 },
    { label:'Avg NPV (₹k)',  data:hist.map(h => h.avg_fitness/1000),  borderColor:'#64748b', borderDash:[4,4], fill:false, tension:.4, pointRadius:0 },
  ], { yLabel:'NPV (₹ thousands)' });

  const bd = d.system_breakdown || {};
  document.getElementById('costBreakdown').innerHTML = `
    <div class="cb-title">💸 Real-World System Cost Breakdown (2024 Indian Market)</div>
    ${cbRow('Solar Panels + Inverter', `₹${fmt(bd.solar_cost_inr)}  (₹40,000/kW)`)}
    ${cbRow('Battery Storage (LFP)',   bd.battery_cost_inr > 0 ? `₹${fmt(bd.battery_cost_inr)}  (₹12,000/kWh)` : 'No battery')}
    ${cbRow('Installation & Wiring',   `₹${fmt(bd.installation_inr)}`)}
    ${cbRow('Annual Maintenance',      `₹${fmt(bd.annual_maintenance)}/year`)}
    <div class="cb-row" style="margin-top:8px;padding-top:8px;border-top:1px solid var(--border)">
      <span class="cb-label" style="font-weight:700;color:var(--text-1)">Total System Cost</span>
      <span class="cb-value" style="color:var(--solar)">₹${fmt(bd.total_system_cost)}</span>
    </div>`;
}

// ═══════════════════════════════════════════════════════════
// STEP 6 — DQN TRAINING
// ═══════════════════════════════════════════════════════════
async function runDQN() {
  show('step6Loader'); hide('step6Content');
  try {
    const res = await apiFetch('/api/dqn/train', {
      monthly_kwh: S.monthlyKwh,
      solar_kw   : S.solar_kw,
      battery_kwh: S.battery_kwh,
      latitude   : S.lat, longitude: S.lon,
      year: 2022, num_days: 30, episodes: 50, tariff_per_kwh: 6.5,
    });
    S.dqnResult = res;
    renderDQN(res);
    hide('step6Loader'); show('step6Content');
    toast('✅ DQN training complete');
  } catch(e) {
    hide('step6Loader');
    toast(`❌ DQN error: ${e.message}`, 'error');
  }
}

function renderDQN(d) {
  const hist = d.training_history || [];
  const impr = d.improvement_pct ?? 0;

  document.getElementById('dqnHeadline').textContent =
    `Grid usage reduced by ${impr}% through smart dispatch`;
  document.getElementById('dqnSub').textContent =
    `Baseline: ${d.baseline_grid_kwh} kWh → Final: ${d.final_grid_kwh} kWh (30-day period)`;
  document.getElementById('dqnImpPct').textContent = `${impr}%`;
  document.getElementById('dqnImpPct').style.color  = impr > 0 ? 'var(--green)' : 'var(--red)';

  document.getElementById('dqnStats').innerHTML = [
    pill('Episodes',       d.episodes,                  'sp-blue'),
    pill('Grid Cut',       `${impr}%`,                  'sp-green'),
    pill('Final Grid',     `${d.final_grid_kwh} kWh`,   'sp-teal'),
    pill('Solar Total',    `${d.solar_stats?.total_kwh ?? '—'} kWh`, 'sp-solar'),
  ].join('');

  buildChart('dqnGridChart', 'line', hist.map(h => `Ep ${h.episode}`),
    [{ label:'Grid (kWh)', data:hist.map(h=>h.total_grid_kwh), borderColor:'#ef4444', backgroundColor:'rgba(239,68,68,.1)', fill:true, tension:.4, pointRadius:0 }]);
  buildChart('dqnRewardChart', 'line', hist.map(h => `Ep ${h.episode}`),
    [{ label:'Reward', data:hist.map(h=>h.total_reward), borderColor:'#22c55e', backgroundColor:'rgba(34,197,94,.1)', fill:true, tension:.4, pointRadius:0 }]);
  buildChart('dqnEpsilonChart', 'line', hist.map(h => `Ep ${h.episode}`),
    [{ label:'Epsilon', data:hist.map(h=>h.epsilon), borderColor:'#8b5cf6', fill:false, tension:.4, pointRadius:0, borderDash:[4,3] }],
    { yLabel:'ε' });
}

// ═══════════════════════════════════════════════════════════
// STEP 7 — ECONOMIC REPORT
// ═══════════════════════════════════════════════════════════
async function loadReport() {
  show('step7Loader'); hide('step7Content');
  try {
    const [repRes] = await Promise.all([
      apiFetch('/api/report/full', {
        monthly_kwh: S.monthlyKwh,
        solar_kw   : S.solar_kw,
        battery_kwh: S.battery_kwh,
        latitude   : S.lat, longitude: S.lon,
        year: 2022, num_days: 30, budget_inr: S.budgetInr,
      }),
    ]);
    S.reportData = repRes;
    renderReport(repRes);
    hide('step7Loader'); show('step7Content');
    toast('✅ Report ready');
  } catch(e) {
    hide('step7Loader');
    toast(`❌ Report error: ${e.message}`, 'error');
  }
}

function renderReport(d) {
  const rec = d.recommendation;
  const eco = d.system_economics;
  const ss  = d.solar_scenario;
  const go  = d.grid_only_scenario;

  document.getElementById('reportBadge').textContent    = rec.badge;
  document.getElementById('reportBadge').style.background = rec.color;
  document.getElementById('reportHeadline').textContent  = rec.headline;

  // Weather advisory strip inside report
  if (S.weatherData) {
    const td = S.weatherData.today;
    const tm = S.weatherData.tomorrow;
    document.getElementById('reportWeatherStrip').innerHTML = `
      <div class="alert-strip">
        ${(S.weatherData.alerts || []).slice(0,2).map(a => `
          <div class="alert-card ${a.type}">
            <div class="alert-icon">${a.icon}</div>
            <div class="alert-body">
              <div class="alert-title">${a.title}</div>
              <div class="alert-action">→ ${a.action}</div>
            </div>
          </div>`).join('')}
      </div>`;
  }

  // Key numbers
  document.getElementById('reportNumbers').innerHTML = `
    ${rnCard('💰', `₹${fmt(ss.monthly_savings_inr)}`,  'Monthly Savings')}
    ${rnCard('📈', `₹${fmt(eco.npv_inr)}`,             'NPV (25 yr)')}
    ${rnCard('⏱️', eco.payback_years ? `${eco.payback_years} yrs` : 'N/A', 'Payback')}
    ${rnCard('☀️', `${ss.self_sufficiency_pct}%`,       'Self-Sufficiency')}
    ${rnCard('⚡', `${ss.grid_reduction_pct}%`,         'Grid Reduction')}
    ${rnCard('🌱', `${ss.co2_saved_kg_year} kg`,        'CO₂ Saved/yr')}`;

  // 25-yr NPV chart
  const cf = eco.npv_cash_flow || [];
  buildChart('npvChart', 'line',
    cf.map((_,i) => i === 0 ? 'Day 1' : `Yr ${i}`),
    [{
      label:'Cumulative NPV (₹k)',
      data : cf.map(v => v / 1000),
      segment: { borderColor: ctx => ctx.p0.parsed.y >= 0 ? '#22c55e' : '#ef4444' },
      backgroundColor:'rgba(34,197,94,.08)', fill:true, tension:.4, pointRadius:0,
    }],
    { yLabel:'NPV (₹ thousands)' }
  );

  // Environmental
  const trees = Math.round(ss.co2_saved_kg_year / 22);
  document.getElementById('ecoStats').innerHTML = `
    ${ecoStat('🌱', `${ss.co2_saved_kg_year} kg`, 'CO₂ Saved/Year')}
    ${ecoStat('🌳', `${trees}`,                    'Trees Equivalent')}
    ${ecoStat('⚡', `${d.solar_profile.total_kwh_30d}`, 'Solar kWh/30 days')}
    ${ecoStat('🔋', `${ss.self_sufficiency_pct}%`,  'Self-Sufficient')}`;

  // Summary table
  const rows = [
    ['Monthly kWh (baseline)',   `${S.monthlyKwh} kWh`],
    ['Solar Capacity (optimal)', `${S.solar_kw} kW`],
    ['Battery Size (optimal)',   S.battery_kwh > 0 ? `${S.battery_kwh} kWh` : 'No battery'],
    ['Solar Cost (₹40k/kW)',     `₹${fmt(eco.solar_cost_inr)}`],
    ['Battery Cost (₹12k/kWh)', eco.battery_cost_inr > 0 ? `₹${fmt(eco.battery_cost_inr)}` : '—'],
    ['Installation',             `₹${fmt(eco.installation_inr)}`],
    ['Total System Cost',        `₹${fmt(eco.total_system_cost)}`],
    ['Grid-Only Monthly Bill',   `₹${fmt(go.monthly_bill_inr)}`],
    ['Solar Monthly Bill',       `₹${fmt(ss.monthly_bill_inr)}`],
    ['Monthly Savings',          `₹${fmt(ss.monthly_savings_inr)}`],
    ['Annual Savings',           `₹${fmt(ss.annual_savings_inr)}`],
    ['25-Year NPV',              `₹${fmt(eco.npv_inr)}`],
    ['Payback Period',           eco.payback_years ? `${eco.payback_years} years` : 'N/A'],
    ['IRR (approx)',             `${eco.irr_approx_pct}%`],
    ['CO₂ Saved/Year',          `${ss.co2_saved_kg_year} kg`],
    ['Tariff Basis',             'BESCOM Karnataka LT-2A 2024-25'],
    ['Market Pricing',           '₹40k/kW solar, ₹12k/kWh battery (2024 India)'],
  ];
  document.getElementById('reportTable').innerHTML =
    rows.map(([k,v]) => `<tr><td>${k}</td><td>${v}</td></tr>`).join('');
}

// ═══════════════════════════════════════════════════════════
// CHART BUILDER
// ═══════════════════════════════════════════════════════════
function buildChart(id, type, labels, datasets, opts = {}) {
  const ctx = document.getElementById(id);
  if (!ctx) return;
  if (charts[id]) { charts[id].destroy(); delete charts[id]; }

  const scales = {
    x: { ticks:{ color:'#64748b', font:{size:10}, maxTicksLimit:12 }, grid:{ color:'rgba(255,255,255,.04)' } },
    y: { ticks:{ color:'#64748b', font:{size:10} }, grid:{ color:'rgba(255,255,255,.04)' },
         title: opts.yLabel ? { display:true, text:opts.yLabel, color:'#64748b', font:{size:10} } : undefined },
  };

  if (opts.dualAxis) {
    scales.y2 = {
      position: 'right', ticks:{ color:'#22c55e', font:{size:10} },
      grid:{ drawOnChartArea:false },
    };
  }

  charts[id] = new Chart(ctx, {
    type,
    data: { labels, datasets },
    options: {
      responsive: true, animation:{ duration:600 },
      plugins: { legend:{ labels:{ color:'#94a3b8', font:{size:11} } } },
      scales,
    },
  });
}

// ═══════════════════════════════════════════════════════════
// API HELPER
// ═══════════════════════════════════════════════════════════
async function apiFetch(path, body) {
  const res = await fetch(`${API}${path}`, {
    method : 'POST',
    headers: { 'Content-Type': 'application/json' },
    body   : JSON.stringify(body),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `HTTP ${res.status}`);
  }
  return res.json();
}

// ═══════════════════════════════════════════════════════════
// UI HELPERS
// ═══════════════════════════════════════════════════════════
const show = id => { const e = document.getElementById(id); if (e) e.style.display = ''; };
const hide = id => { const e = document.getElementById(id); if (e) e.style.display = 'none'; };

function fmt(n) {
  if (n == null) return '—';
  return new Intl.NumberFormat('en-IN', { maximumFractionDigits:0 }).format(Math.round(n));
}

function avg24h(arr) {
  const h = new Array(24).fill(0), c = new Array(24).fill(0);
  arr.forEach((v,i) => { h[i%24] += v; c[i%24]++; });
  return h.map((v,i) => c[i] ? +(v/c[i]).toFixed(4) : 0);
}

const pill  = (label, value, cls) =>
  `<div class="stat-pill"><div class="sp-label">${label}</div><div class="sp-value ${cls}">${value}</div></div>`;
const metricPill = (label, value, color) =>
  `<div class="metric-pill"><div class="mp-label">${label}</div><div class="mp-value" style="color:${color}">${value}</div></div>`;
const cbRow  = (label, value) =>
  `<div class="cb-row"><span class="cb-label">${label}</span><span class="cb-value">${value}</span></div>`;
const rnCard = (icon, value, label) =>
  `<div class="rn-card"><div class="rn-icon">${icon}</div><div class="rn-value">${value}</div><div class="rn-label">${label}</div></div>`;
const ecoStat = (icon, value, label) =>
  `<div class="eco-stat"><div>${icon}</div><div class="es-value">${value}</div><div class="es-label">${label}</div></div>`;

let _toastT;
function toast(msg, type = 'info') {
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.style.borderColor = type === 'error' ? 'rgba(239,68,68,.4)' : 'rgba(245,158,11,.3)';
  el.classList.add('show');
  clearTimeout(_toastT);
  _toastT = setTimeout(() => el.classList.remove('show'), 3800);
}

// ═══════════════════════════════════════════════════════════
// INIT
// ═══════════════════════════════════════════════════════════
document.addEventListener('DOMContentLoaded', () => {
  // Wire live events
  ['monthlyKwh','budgetInr'].forEach(id =>
    document.getElementById(id)?.addEventListener('input', onSetupChange));
  ['monthlyKwhSlider','budgetSlider'].forEach(id =>
    document.getElementById(id)?.addEventListener('input', onSetupChange));

  // Initial render
  updateBillPreview();
  updateBestPackagePreview();

  // API health check
  fetch(`${API}/api/health`).then(r => r.json()).then(d => {
    document.getElementById('statusText').textContent = `v${d.version || '2.0'} — Online`;
  }).catch(() => {
    document.getElementById('statusText').textContent = 'Server offline';
    document.querySelector('.status-dot').style.background = '#ef4444';
  });

  console.log('⚡ IEMS Real-World Wizard v2 initialised');
});

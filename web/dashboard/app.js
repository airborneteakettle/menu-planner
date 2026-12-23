import { api, esc, num, addDays, niceDate, toast, guard } from './api.js';
import { openLog, openEntry } from './sheet.js';
import { renderSettings } from './settings.js';
import { openWeight } from './weight.js';

const view = document.getElementById('view');
export const state = { me: null, date: null };
let chart = null;
let renderId = 0;

const BADGES = {
  tandoor: ['Tandoor', 'text-bg-success'], tandoor_shared: ['shared', 'text-bg-info'],
  adhoc: ['ad hoc', 'text-bg-secondary'], barcode: ['barcode', 'text-bg-dark'],
  legacy: ['imported', 'text-bg-light'],
};
const SLOT_NAMES = { breakfast: 'Breakfast', lunch: 'Lunch', dinner: 'Dinner', snack: 'Snacks' };

export function recipeLink(id) {
  return `${state.me.tandoor_url}/recipe/${id}`;
}

function ago(iso) {
  if (!iso) return 'Not synced yet';
  const mins = Math.max(0, Math.round((Date.now() - new Date(iso)) / 60000));
  const text = mins < 60 ? `${mins} min` : mins < 1440 ? `${Math.round(mins / 60)} h` : `${Math.round(mins / 1440)} d`;
  return `Synced from Tandoor ${text} ago`;
}

function macroBar(label, value, target) {
  const pct = target ? Math.min(100, value / target * 100) : 0;
  return `<div class="mb-2">
    <div class="d-flex justify-content-between small"><span>${label}</span>
      <span>${num(value)}${target ? ' / ' + num(target) : ''} g</span></div>
    <div class="progress bar"><div class="progress-bar ${target && value > target ? 'bg-warning' : 'bg-success'}"
      style="width:${pct}%"></div></div></div>`;
}

// One dial: the average against the goal. Going over only counts against carbs and fat.
function dial(label, value, target, limit) {
  const pct = target ? Math.round(value / target * 100) : null;
  const over = limit && pct > 100;
  return `<figure class="dial">
    <svg viewBox="0 0 100 100" role="img" aria-label="${label}: ${num(value)} g${target ? `, ${pct}% of ${num(target)} g goal` : ''}">
      <circle class="track" cx="50" cy="50" r="42"/>
      ${pct ? `<circle class="arc ${over ? 'over' : ''}" cx="50" cy="50" r="42" pathLength="100"
        stroke-dasharray="${Math.min(pct, 100)} 100" transform="rotate(-90 50 50)"/>` : ''}
      <text x="50" y="50" class="value">${num(value)} g</text>
      <text x="50" y="67" class="sub">${pct === null ? 'no goal' : pct + '%'}</text>
    </svg>
    <figcaption>${label}${target ? ` <span class="text-muted">/ ${num(target)} g</span>` : ''}${over ? ' · over' : ''}</figcaption></figure>`;
}

function weekDials(days, goal) {
  const logged = days.filter(d => d.logged);
  if (!logged.length) return '<p class="small text-muted mb-0">No food logged in the last 7 days.</p>';
  const avg = key => logged.reduce((sum, d) => sum + d[key], 0) / logged.length;
  return `<div class="dials">
      ${dial('Protein', avg('protein_g'), goal.protein_g_target)}
      ${dial('Carbs', avg('carbs_g'), goal.carbs_g_target, true)}
      ${dial('Fat', avg('fat_g'), goal.fat_g_target, true)}
      ${dial('Fiber', avg('fiber_g'), goal.fiber_g_target)}
    </div>
    <div class="small text-muted">Per day, over the ${logged.length} day${logged.length > 1 ? 's' : ''} with food logged.</div>`;
}

// Water is stored in ml and shown in the unit chosen in Settings.
export const ML_PER_OZ = 29.5735;
export const waterIn = (ml, unit) => unit === 'oz' ? ml / ML_PER_OZ : ml;
const WATER_STEPS = { oz: [8, 16], ml: [250, 500] };

function waterCard(water, goalMl, unit) {
  const show = ml => num(waterIn(ml, unit));
  const pct = goalMl ? Math.min(100, water.total_ml / goalMl * 100) : 0;
  const met = goalMl && water.total_ml >= goalMl;
  return `<section class="card mb-3"><div class="card-body">
      <div class="d-flex justify-content-between align-items-baseline">
        <h2 class="h6 mb-1">Water</h2>
        <span><strong>${show(water.total_ml)}</strong>${goalMl ? ` / ${show(goalMl)}` : ''} ${unit}${met ? ' · goal met' : ''}</span>
      </div>
      ${goalMl ? `<div class="progress bar mb-2" role="progressbar" aria-label="Water" aria-valuenow="${Math.round(pct)}" aria-valuemin="0" aria-valuemax="100">
        <div class="progress-bar water" style="width:${pct}%"></div></div>`
        : '<p class="small text-muted mb-2"><a href="#settings">Set a water goal</a></p>'}
      <form id="water" class="d-flex gap-2">
        ${WATER_STEPS[unit].map(n => `<button type="button" class="btn btn-outline-primary text-nowrap" data-water="${n}">+${n} ${unit}</button>`).join('')}
        <div class="input-group"><input class="form-control" name="amount" type="number" min="0" step="any" inputmode="decimal" placeholder="${unit}" aria-label="Other amount in ${unit}" required>
          <button class="btn btn-primary">Add</button></div>
      </form>
      ${water.entries.length ? `<div class="d-flex flex-wrap gap-1 mt-2">${water.entries.map(w =>
        `<button class="btn btn-sm btn-light border" data-unwater="${w.id}" aria-label="Remove ${show(w.ml)} ${unit}">${show(w.ml)} ${unit} ×</button>`).join('')}</div>` : ''}
      ${water.average_ml ? `<div class="small text-muted mt-2">7-day average: ${show(water.average_ml)} ${unit} a day, over the days with water logged.</div>` : ''}
    </div></section>`;
}

const ENTRY_MACROS = [['protein_g', 'protein'], ['carbs_g', 'carbs'], ['fat_g', 'fat'], ['fiber_g', 'fiber']];

function entryRow(e) {
  const [label, cls] = BADGES[e.source] || [e.source, 'text-bg-light'];
  const off = e.status === 'skipped' || !e.counted;
  const missing = e.nutrition_source === 'missing';
  return `<li class="list-group-item entry ${off ? 'opacity-50' : ''}" data-id="${e.id}" tabindex="0" role="button">
    <div class="d-flex justify-content-between gap-2">
      <span class="${e.status === 'skipped' ? 'text-decoration-line-through' : ''}">${esc(e.name)}</span>
      <span class="text-nowrap">${missing ? '–' : num(e.kcal * e.servings)} kcal</span>
    </div>
    ${missing ? '' : `<div class="small d-flex flex-wrap column-gap-2">${ENTRY_MACROS.map(([k, label]) =>
      `<span class="text-nowrap">${e[k] == null ? '–' : num(e[k] * e.servings) + ' g'} ${label}</span>`).join('')}</div>`}
    <div class="small text-muted d-flex flex-wrap gap-1 align-items-center">
      <span class="badge ${cls}">${label}</span><span>${+e.servings.toFixed(2)} serving(s)</span>
      ${e.source === 'tandoor_shared' && !e.counted ? '<span>· not counted</span>' : ''}
      ${e.orphaned ? '<span class="badge text-bg-warning">removed from plan</span>' : ''}
      ${missing ? '<span class="badge text-bg-warning">missing nutrition</span>' : ''}
      ${missing && e.tandoor_recipe_id ? `<a href="${esc(recipeLink(e.tandoor_recipe_id))}" target="_blank" rel="noopener">fix in Tandoor</a>` : ''}
    </div></li>`;
}

async function renderToday() {
  const id = ++renderId;
  const date = state.date;
  const [day, week, weights, water] = await Promise.all([
    api('/log?date=' + date), api('/log/week?end=' + state.me.today), api('/weight'), api('/water?date=' + date),
  ]);
  if (id !== renderId || location.hash === '#settings') return;
  const goal = day.goal || {};
  const t = day.totals;
  const left = goal.calories_target ? goal.calories_target - t.kcal : null;
  const max = Math.max(1, goal.calories_target || 0, ...week.days.map(d => d.kcal));
  const latest = weights.at(-1);

  view.innerHTML = `
    <div class="d-flex align-items-center justify-content-between mb-1">
      <button class="btn btn-outline-secondary" data-step="-1" aria-label="Previous day">‹</button>
      <h1 class="h5 mb-0">${date === state.me.today ? 'Today · ' : ''}${esc(niceDate(date))}</h1>
      <button class="btn btn-outline-secondary" data-step="1" aria-label="Next day">›</button>
    </div>
    <div class="text-center small text-muted mb-2">${esc(ago(state.me.last_synced_at))}
      <button class="btn btn-link btn-sm p-0 align-baseline" id="sync">Sync now</button></div>
    ${!state.me.tandoor_linked ? '<div class="alert alert-info">Link your Tandoor token in <a href="#settings">Settings</a>.</div>' : ''}
    ${state.me.last_error ? `<div class="alert alert-warning small">${esc(state.me.last_error)}</div>` : ''}

    <section class="card mb-3"><div class="card-body">
      <div class="text-center mb-3">
        <div class="${left < 0 ? 'text-danger' : ''}"><span class="big">${num(t.kcal)}</span> <span class="fs-5">kcal eaten</span></div>
        <div class="text-muted">${left === null ? '<a href="#settings">Set a goal</a>'
          : `${num(Math.abs(left))} ${left < 0 ? 'over' : 'remain of'} ${num(goal.calories_target)} kcal`}</div>
      </div>
      ${macroBar('Protein', t.protein_g, goal.protein_g_target)}
      ${macroBar('Carbs', t.carbs_g, goal.carbs_g_target)}
      ${macroBar('Fat', t.fat_g, goal.fat_g_target)}
      ${macroBar('Fiber', t.fiber_g, goal.fiber_g_target)}
    </div></section>

    ${date <= state.me.today ? waterCard(water, goal.water_ml_target, state.me.water_unit) : ''}

    ${Object.entries(SLOT_NAMES).map(([slot, name]) => {
      const rows = day.entries.filter(e => e.meal_slot === slot);
      return rows.length ? `<h2 class="h6 text-muted">${name}</h2>
        <ul class="list-group mb-3">${rows.map(entryRow).join('')}</ul>` : '';
    }).join('') || '<p class="text-muted text-center">Nothing logged.</p>'}

    <section class="card mb-3"><div class="card-body">
      <h2 class="h6">7-day average</h2>
      ${weekDials(week.days, goal)}
    </div></section>

    <section class="card mb-3"><div class="card-body">
      <h2 class="h6">Last 7 days</h2>
      <div class="week">${week.days.map(d => `<button data-date="${d.date}">
        <span>${d.kcal ? num(d.kcal) + '<br>kcal' : ''}</span>
        <i class="${goal.calories_target && d.kcal > goal.calories_target ? 'over' : ''}" style="height:${d.kcal / max * 55}%"></i>
        <span class="${d.date === date ? 'fw-bold' : ''}">${esc(niceDate(d.date, { weekday: 'short' }))}</span></button>`).join('')}</div>
    </div></section>

    <section class="card mb-3"><div class="card-body">
      <div class="d-flex justify-content-between align-items-baseline gap-2">
        <h2 class="h6">Weight ${latest ? `<span class="fw-normal text-muted">${latest.weight}${goal.goal_weight ? ` · goal ${goal.goal_weight} · ${Math.abs(latest.weight - goal.goal_weight).toFixed(1)} to go` : ''}</span>` : ''}</h2>
        ${latest ? '<button type="button" class="btn btn-link btn-sm p-0 text-nowrap" id="weight-more">Bigger graph</button>' : ''}
      </div>
      ${latest ? '<div style="height:180px" class="weight-open"><canvas id="chart"></canvas></div>' : '<p class="small text-muted">Log a weight to start the progress graph.</p>'}
      <form id="weight" class="input-group mt-2">
        <input class="form-control" name="weight" type="number" step="0.1" min="1" inputmode="decimal" placeholder="Weight" required>
        <input class="form-control" name="date" type="date" value="${state.me.today}" max="${state.me.today}" required aria-label="Date">
        <button class="btn btn-success">Log</button>
      </form>
      ${weights.slice(-5).reverse().map(w => `<div class="d-flex justify-content-between align-items-center border-bottom small py-1">
        <span class="text-muted">${esc(niceDate(w.date, { month: 'short', day: 'numeric', year: 'numeric' }))}</span><span>${w.weight}</span>
        <button class="btn btn-link btn-sm text-danger p-0" data-weight="${w.id}">Delete</button></div>`).join('')}
    </div></section>`;

  view.querySelectorAll('[data-step]').forEach(b => b.onclick = () => go(addDays(date, +b.dataset.step)));
  view.querySelectorAll('[data-date]').forEach(b => b.onclick = () => go(b.dataset.date));
  view.querySelectorAll('.entry').forEach(li => li.onclick = ev => {
    if (ev.target.tagName !== 'A') openEntry(day.entries.find(e => e.id === +li.dataset.id));
  });
  view.querySelector('#sync').onclick = guard(async () => {
    const result = await api('/sync', { method: 'POST', body: {} });
    if (result.status === 'skipped') toast('Synced less than 5 minutes ago');
    if (result.status === 'error') toast(result.error);
    await refresh();
  });
  const unit = state.me.water_unit;
  const drink = guard(async amount => {
    await api('/water', { method: 'POST', body: { date, amount, unit } });
    toast(`Added ${amount} ${unit} of water`);
    await refresh();
  });
  view.querySelectorAll('[data-water]').forEach(b => b.onclick = () => drink(+b.dataset.water));
  const waterForm = view.querySelector('#water');
  if (waterForm) waterForm.onsubmit = ev => { ev.preventDefault(); drink(+ev.target.elements.amount.value); };
  view.querySelectorAll('[data-unwater]').forEach(b => b.onclick = guard(async () => {
    await api('/water/' + b.dataset.unwater, { method: 'DELETE' });
    toast('Removed');
    await refresh();
  }));
  view.querySelector('#weight').onsubmit = guard(async ev => {
    ev.preventDefault();
    await api('/weight', { method: 'POST', body: Object.fromEntries(new FormData(ev.target)) });
    await refresh();
  });
  view.querySelectorAll('[data-weight]').forEach(btn => btn.onclick = guard(async () => {
    if (!confirm('Delete this weigh-in?')) return;
    await api('/weight/' + btn.dataset.weight, { method: 'DELETE' });
    await refresh();
  }));
  if (latest && window.Chart) {
    drawWeight(weights, goal.goal_weight);
    const big = () => openWeight(weights, goal.goal_weight, state.me.today);
    view.querySelector('#weight-more').onclick = big;
    view.querySelector('.weight-open').onclick = big;
  }
}

function drawWeight(weights, goalWeight) {
  const line = { data: weights.map(w => w.weight), label: 'Weight', borderColor: '#2e7d32', tension: 0, pointRadius: 3 };
  const target = { data: weights.map(() => goalWeight), label: 'Goal', borderColor: '#e64a19', borderDash: [6, 3], pointRadius: 0 };
  chart?.destroy();
  chart = new Chart(view.querySelector('#chart'), {
    type: 'line',
    data: { labels: weights.map(w => niceDate(w.date, { month: 'short', day: 'numeric' })),
      datasets: goalWeight ? [line, target] : [line] },
    options: { maintainAspectRatio: false, plugins: { legend: { display: !!goalWeight, labels: { boxWidth: 12 } } },
      scales: { x: { ticks: { maxTicksLimit: 6, maxRotation: 0 } } } },
  });
}

function go(date) { state.date = date; refresh(); }

export const refresh = guard(async () => {
  state.me = await api('/me');
  state.date ||= state.me.today;
  const settings = location.hash === '#settings';
  document.getElementById('fab').hidden = settings;
  await (settings ? renderSettings(view) : renderToday());
});

let touch = null;
view.addEventListener('touchstart', e => { touch = e.changedTouches[0]; }, { passive: true });
view.addEventListener('touchend', e => {
  if (!touch || location.hash === '#settings') return;
  const dx = e.changedTouches[0].clientX - touch.clientX;
  const dy = e.changedTouches[0].clientY - touch.clientY;
  if (Math.abs(dx) > 80 && Math.abs(dx) > 2 * Math.abs(dy)) go(addDays(state.date, dx < 0 ? 1 : -1));
}, { passive: true });

document.getElementById('fab').onclick = () => openLog();
window.addEventListener('hashchange', refresh);

await refresh();
// Pull the plan in the background; the server skips it if one ran in the last 5 minutes.
if (state.me?.tandoor_linked) {
  api('/sync', { method: 'POST', body: {} }).then(r => { if (r.status !== 'skipped') refresh(); }).catch(() => {});
}

import { esc, addDays, niceDate } from './api.js';

// The large weight graph: a full-screen dialog with a choice of time range.
const RANGES = [['1m', '1 month', 30], ['3m', '3 months', 91], ['6m', '6 months', 182], ['1y', '1 year', 365], ['all', 'All time', null]];
const DAY = 86400000;
const KEY = 'weight-range';
const el = document.getElementById('weight-modal');
const ms = iso => Date.parse(iso + 'T00:00:00Z');
let chart = null;
let data = null;

const signed = n => (n > 0 ? '+' : n < 0 ? '−' : '') + Math.abs(n).toFixed(1);

function draw() {
  const { weights, goal, today } = data;
  const range = RANGES.find(r => r[0] === localStorage.getItem(KEY)) || RANGES[1];
  el.querySelectorAll('[data-range]').forEach(b => {
    b.classList.toggle('active', b.dataset.range === range[0]);
    b.setAttribute('aria-pressed', b.dataset.range === range[0]);
  });
  const from = range[2] ? addDays(today, -range[2]) : weights[0].date;
  const shown = weights.filter(w => w.date >= from);
  const summary = el.querySelector('#weight-summary');
  const box = el.querySelector('#weight-box');
  chart?.destroy();
  chart = null;
  if (!shown.length) {
    summary.innerHTML = '';
    box.innerHTML = `<p class="text-muted text-center mt-5">No weigh-ins in the last ${esc(range[1])}.</p>`;
    return;
  }
  const first = shown[0], last = shown.at(-1);
  const change = last.weight - first.weight;
  const low = Math.min(...shown.map(w => w.weight)), high = Math.max(...shown.map(w => w.weight));
  summary.innerHTML = `
    <div><span class="text-muted">Change</span><strong>${signed(change)}</strong></div>
    <div><span class="text-muted">Latest</span><strong>${last.weight}</strong></div>
    <div><span class="text-muted">Low · high</span><strong>${low} · ${high}</strong></div>
    ${goal ? `<div><span class="text-muted">To goal</span><strong>${Math.abs(last.weight - goal).toFixed(1)}</strong></div>` : ''}
    <div class="w-100 small text-muted">${shown.length} weigh-in${shown.length > 1 ? 's' : ''}, ${esc(niceDate(first.date, { month: 'short', day: 'numeric', year: 'numeric' }))} to ${esc(niceDate(last.date, { month: 'short', day: 'numeric', year: 'numeric' }))}</div>`;
  box.innerHTML = '<canvas id="weight-big" role="img" aria-label="Weight over time"></canvas>';

  const x0 = ms(from), x1 = ms(today);
  const long = x1 - x0 > 200 * DAY;
  const tick = v => niceDate(new Date(v).toISOString().slice(0, 10), long ? { month: 'short', year: 'numeric' } : { month: 'short', day: 'numeric' });
  const line = { label: 'Weight', data: shown.map(w => ({ x: ms(w.date), y: w.weight })), borderColor: '#2e7d32',
    backgroundColor: '#2e7d32', borderWidth: 2, tension: 0, pointRadius: shown.length > 60 ? 0 : 3, pointHoverRadius: 5 };
  const target = { label: 'Goal', data: [{ x: x0, y: goal }, { x: x1, y: goal }], borderColor: '#e64a19',
    borderWidth: 2, borderDash: [6, 3], pointRadius: 0, pointHoverRadius: 0 };
  // A goal far from this range's weights would flatten the line, so it shows only when it is near.
  const span = Math.max(high - low, 1);
  const near = goal && goal >= low - span && goal <= high + span;
  if (goal && !near) {
    summary.insertAdjacentHTML('beforeend', `<div class="w-100 small text-muted">Goal ${goal} is ${goal < low ? 'below' : 'above'} this range.${range[2] ? ' Choose a longer range to see it.' : ''}</div>`);
  }
  chart = new Chart(el.querySelector('#weight-big'), {
    type: 'line',
    data: { datasets: near ? [line, target] : [line] },
    options: {
      maintainAspectRatio: false, animation: false,
      interaction: { mode: 'nearest', axis: 'x', intersect: false },
      plugins: {
        legend: { display: near, labels: { boxWidth: 12 } },
        tooltip: { filter: i => i.datasetIndex === 0, callbacks: {
          title: items => niceDate(new Date(items[0].parsed.x).toISOString().slice(0, 10), { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' }),
          label: i => `Weight ${i.parsed.y}` } },
      },
      scales: {
        x: { type: 'linear', min: x0, max: x1, grid: { display: false },
          ticks: { maxTicksLimit: 6, maxRotation: 0, callback: tick } },
        y: { grid: { color: '#eee' } },
      },
    },
  });
}

el.querySelectorAll('[data-range]').forEach(b => b.onclick = () => { localStorage.setItem(KEY, b.dataset.range); draw(); });
el.addEventListener('shown.bs.modal', draw);
el.addEventListener('hidden.bs.modal', () => { chart?.destroy(); chart = null; });

export function openWeight(weights, goal, today) {
  data = { weights, goal, today };
  bootstrap.Modal.getOrCreateInstance(el).show();
}

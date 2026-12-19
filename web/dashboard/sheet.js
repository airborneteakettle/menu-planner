import { api, esc, num, toast, guard } from './api.js';
import { state, refresh, recipeLink } from './app.js';

const sheetEl = document.getElementById('sheet');
const body = document.getElementById('sheet-body');
const title = document.getElementById('sheet-title');
const sheet = () => bootstrap.Offcanvas.getOrCreateInstance(sheetEl);
let scanner = null;
let scanRun = 0;
let picked = [];

function stopScan() {
  scanRun++;
  scanner?.stop();
  scanner = null;
}
sheetEl.addEventListener('hidden.bs.offcanvas', stopScan);

const defaultSlot = () => {
  const h = new Date().getHours();
  return h < 10 ? 'breakfast' : h < 15 ? 'lunch' : h < 21 ? 'dinner' : 'snack';
};
const where = () => ({ date: state.date, meal_slot: body.parentElement.querySelector('#slot').value });
const post = (path, data) => api(path, { method: 'POST', body: data });

async function done(message = 'Logged') {
  sheet().hide();
  toast(message);
  await refresh();
}

export function openEntry(e) {
  title.textContent = e.name;
  body.innerHTML = `
    <p class="text-muted">${num(e.kcal)} kcal · ${num(e.protein_g)} g protein per serving${
      e.tandoor_servings ? ` · plan cooks ${e.tandoor_servings}` : ''}</p>
    <form id="servings" class="input-group mb-3">
      <span class="input-group-text">Servings eaten</span>
      <input class="form-control" type="number" min="0" step="0.25" inputmode="decimal" value="${e.servings}">
      <button class="btn btn-success">Save</button>
    </form>
    <div class="d-grid gap-2">
      <button class="btn btn-outline-secondary" data-act="skip">${e.status === 'skipped' ? 'Not skipped' : 'Skip'}</button>
      ${e.source === 'tandoor_shared' ? `<button class="btn btn-outline-primary" data-act="count">${e.counted ? 'Do not count' : 'Count this meal'}</button>` : ''}
      ${e.tandoor_recipe_id && state.me.tandoor_url ? `<a class="btn btn-outline-secondary" target="_blank" rel="noopener" href="${esc(recipeLink(e.tandoor_recipe_id))}">Open recipe in Tandoor</a>` : ''}
      ${['tandoor', 'tandoor_shared'].includes(e.source) && !e.orphaned ? '' : '<button class="btn btn-outline-danger" data-act="delete">Delete</button>'}
    </div>`;
  const patch = async data => { await api('/log/' + e.id, { method: 'PATCH', body: data }); await done('Saved'); };
  body.querySelector('#servings').onsubmit = guard(async ev => {
    ev.preventDefault();
    await patch({ eaten_servings: ev.target.querySelector('input').value });
  });
  body.querySelectorAll('[data-act]').forEach(b => b.onclick = guard(async () => {
    if (b.dataset.act === 'skip') await patch({ status: e.status === 'skipped' ? 'planned' : 'skipped' });
    else if (b.dataset.act === 'count') await patch({ counted: !e.counted });
    else if (confirm('Delete this entry?')) {
      await api('/log/' + e.id, { method: 'DELETE' });
      await done('Deleted');
    }
  }));
  sheet().show();
}

export function openLog() {
  picked = [];
  title.textContent = 'Log food';
  body.innerHTML = `
    <select id="slot" class="form-select mb-2" aria-label="Meal">
      ${['breakfast', 'lunch', 'dinner', 'snack'].map(s => `<option value="${s}" ${s === defaultSlot() ? 'selected' : ''}>${s[0].toUpperCase() + s.slice(1)}</option>`).join('')}
    </select>
    <ul class="nav nav-pills nav-fill mb-3">
      ${['Recent', 'Quick add', 'Search', 'Scan'].map((t, i) => `<li class="nav-item"><button class="nav-link ${i ? '' : 'active'}" data-tab="${t}">${t}</button></li>`).join('')}
    </ul>
    <div id="pane"></div>`;
  body.querySelectorAll('[data-tab]').forEach(b => b.onclick = () => {
    body.querySelectorAll('[data-tab]').forEach(x => x.classList.toggle('active', x === b));
    show(b.dataset.tab);
  });
  show('Recent');
  sheet().show();
}

const pane = () => body.querySelector('#pane');

const show = guard(async (tab, code) => {
  stopScan();
  if (tab === 'Recent') return recent();
  if (tab === 'Quick add') return quickAdd(code);
  if (tab === 'Search') return search();
  return scan();
});

async function recent() {
  const rows = await api('/log/recent');
  pane().innerHTML = rows.length ? `<div class="list-group">${rows.map(r => `
    <button class="list-group-item list-group-item-action d-flex justify-content-between" data-id="${r.id}">
      <span>${esc(r.name)}</span><span>${num(r.kcal * r.servings)} kcal</span></button>`).join('')}</div>`
    : '<p class="text-muted">Nothing yet.</p>';
  pane().querySelectorAll('[data-id]').forEach(b => b.onclick = guard(async () => {
    await post('/log/repeat', { ...where(), id: +b.dataset.id });
    await done();
  }));
}

const field = (name, label, attrs = 'type="number" step="any" min="0" inputmode="decimal"') =>
  `<label class="form-label w-100">${label}<input class="form-control" name="${name}" ${attrs}></label>`;
const values = form => Object.fromEntries([...new FormData(form)].filter(([, v]) => v !== ''));

/** With a barcode, the values are saved for the household and then logged. */
function quickAdd(code) {
  pane().innerHTML = `<form>
    ${code ? `<p class="small">Unknown barcode <strong>${esc(code)}</strong>. Enter the values for one serving; the next scan will find them.</p>` : ''}
    ${field('name', 'Name', 'required maxlength="200"')}
    ${field('kcal', 'kcal', 'type="number" step="any" min="0" inputmode="decimal" required')}
    ${field('protein_g', 'Protein (g)')}
    ${field('carbs_g', 'Carbs (g)')}
    ${field('fat_g', 'Fat (g)')}
    ${field('fiber_g', 'Fiber (g)')}
    ${code ? field('serving_g', 'Serving size (g, optional)') : ''}
    <button class="btn btn-success w-100">Add</button></form>`;
  pane().querySelector('form').onsubmit = guard(async ev => {
    ev.preventDefault();
    const data = values(ev.target);
    if (code) {
      await post('/barcode/' + code, { ...data, per: 'serving' });
      await post('/log/barcode', { ...where(), barcode: code, servings: 1 });
    } else {
      await post('/log/quick', { ...where(), ...data });
    }
    await done();
  });
}

function search() {
  pane().innerHTML = `
    <input type="search" class="form-control mb-2" id="q" placeholder="Search Tandoor foods" autocomplete="off">
    <div id="picked"></div><div class="list-group" id="results"></div>`;
  let timer, latest = 0;
  pane().querySelector('#q').oninput = ev => {
    clearTimeout(timer);
    timer = setTimeout(guard(async () => {
      const id = ++latest;
      const rows = await api('/foods/search?q=' + encodeURIComponent(ev.target.value));
      const list = pane().querySelector('#results');
      if (id !== latest || !list) return;
      list.innerHTML = rows.map((f, i) => f.has_nutrition
        ? `<button class="list-group-item list-group-item-action" data-i="${i}">${esc(f.name)}
             <span class="small text-muted d-block">${num(f.kcal)} kcal per ${f.per_amount} ${esc(f.per_unit)}</span></button>`
        : `<div class="list-group-item">${esc(f.name)}<span class="small d-block"><span class="badge text-bg-warning">missing nutrition</span>
             <a href="${esc(f.tandoor_link)}" target="_blank" rel="noopener">fix in Tandoor</a></span></div>`).join('');
      list.querySelectorAll('[data-i]').forEach(b => b.onclick = guard(async () => {
        const food = rows[+b.dataset.i];
        const units = await api(`/foods/${food.id}/units`);
        picked.push({ id: food.id, name: food.name, units, unit: units[0]?.name, amount: '' });
        drawPicked();
      }));
    }), 300);
  };
  drawPicked();
}

function drawPicked() {
  const box = pane().querySelector('#picked');
  box.innerHTML = picked.length ? `<form class="mb-3">${picked.map((p, i) => `
    <div class="input-group mb-1">
      <span class="input-group-text text-truncate" style="max-width:40%">${esc(p.name)}</span>
      <input class="form-control" type="number" step="any" min="0" inputmode="decimal" required data-amount="${i}" value="${p.amount}" aria-label="Amount of ${esc(p.name)}">
      <select class="form-select" data-unit="${i}" style="max-width:6rem">${p.units.map(u => `<option ${u.name === p.unit ? 'selected' : ''}>${esc(u.name)}</option>`).join('')}</select>
      <button type="button" class="btn btn-outline-secondary" data-remove="${i}" aria-label="Remove">×</button>
    </div>`).join('')}<button class="btn btn-success w-100">Add ${picked.length} food(s)</button></form>` : '';
  box.querySelectorAll('[data-amount]').forEach(x => x.oninput = () => { picked[+x.dataset.amount].amount = x.value; });
  box.querySelectorAll('[data-unit]').forEach(x => x.onchange = () => { picked[+x.dataset.unit].unit = x.value; });
  box.querySelectorAll('[data-remove]').forEach(x => x.onclick = () => { picked.splice(+x.dataset.remove, 1); drawPicked(); });
  const form = box.querySelector('form');
  if (form) form.onsubmit = guard(async ev => {
    ev.preventDefault();
    await post('/log/adhoc', { ...where(), items: picked.map(p =>
      ({ tandoor_food_id: p.id, unit: p.unit, amount: p.amount })) });
    await done();
  });
}

async function scan() {
  pane().innerHTML = `<video id="video" muted playsinline></video>
    <form id="manual" class="input-group my-2"><input class="form-control" inputmode="numeric" pattern="[0-9]{6,14}" placeholder="Or type the barcode" required>
    <button class="btn btn-outline-success">Look up</button></form><div id="product"></div>`;
  pane().querySelector('#manual').onsubmit = ev => {
    ev.preventDefault();
    stopScan();
    lookUp(ev.target.querySelector('input').value);
  };
  if (!window.ZXingBrowser) return toast('Scanner did not load. Type the barcode.');
  const run = ++scanRun;
  try {
    let found = false;
    const controls = await new ZXingBrowser.BrowserMultiFormatReader().decodeFromConstraints(
      { video: { facingMode: 'environment' } }, pane().querySelector('#video'), (result, _err, c) => {
        if (!result || found || run !== scanRun) return;
        found = true;
        c.stop();
        lookUp(result.getText());
      });
    if (run !== scanRun) controls.stop(); else scanner = controls;
  } catch {
    toast('Camera not available. Type the barcode.');
  }
}

const lookUp = guard(async code => {
  if (!/^\d{6,14}$/.test(code)) return toast('Not a product barcode');
  const p = await api('/barcode/' + code);
  if (!p.found || (p.per_100g?.kcal == null && p.per_serving?.kcal == null)) return quickAdd(code);
  const box = pane().querySelector('#product');
  if (!box) return;
  const bySize = p.per_serving?.kcal != null, byGrams = p.per_100g?.kcal != null;
  box.innerHTML = `<h3 class="h6 mb-0">${esc(p.name || code)}</h3>
    <p class="small text-muted">${esc(p.brand)} · ${bySize ? num(p.per_serving.kcal) + ' kcal per serving' + (p.serving_g ? ` (${p.serving_g} g)` : '') : ''}
      ${byGrams ? ' · ' + num(p.per_100g.kcal) + ' kcal per 100 g' : ''}</p>
    <form class="input-group"><input class="form-control" type="number" step="any" min="0" inputmode="decimal" required value="${bySize ? 1 : p.serving_g || 100}">
      <select class="form-select">${bySize ? '<option value="servings">servings</option>' : ''}${byGrams ? '<option value="grams">grams</option>' : ''}</select>
      <button class="btn btn-success">Add</button></form>`;
  box.querySelector('form').onsubmit = guard(async ev => {
    ev.preventDefault();
    const f = ev.target;
    await post('/log/barcode', { ...where(), barcode: code, [f.querySelector('select').value]: f.querySelector('input').value });
    await done();
  });
});

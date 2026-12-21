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
  body.innerHTML = `${slotSelect(e.meal_slot)}
    <p class="text-muted">${num(e.kcal)} kcal · ${num(e.protein_g)} g protein per serving${
      e.tandoor_servings ? ` · plan cooks ${e.tandoor_servings}` : ''}</p>
    ${e.items?.length ? `<ul class="list-unstyled small">${e.items.map(i => `<li class="d-flex justify-content-between gap-2 border-bottom py-1">
      <span>${esc(i.name)}${i.amount != null ? ` <span class="text-muted">${+(+i.amount).toFixed(2)} ${esc(i.unit)}</span>` : ''}</span>
      <span class="text-nowrap">${num(i.kcal)} kcal</span></li>`).join('')}</ul>` : ''}
    <form id="servings" class="input-group mb-3">
      <span class="input-group-text">Servings eaten</span>
      <input class="form-control" type="number" min="0" step="0.25" inputmode="decimal" value="${e.servings}">
      <button class="btn btn-success">Save</button>
    </form>
    <div class="d-grid gap-2">
      ${e.source === 'adhoc' && !e.tandoor_recipe_id ? '<button class="btn btn-outline-success" data-act="edit">Edit</button>' : ''}
      <button class="btn btn-outline-secondary" data-act="skip">${e.status === 'skipped' ? 'Not skipped' : 'Skip'}</button>
      ${e.source === 'tandoor_shared' ? `<button class="btn btn-outline-primary" data-act="count">${e.counted ? 'Do not count' : 'Count this meal'}</button>` : ''}
      ${e.tandoor_recipe_id && state.me.tandoor_url ? `<a class="btn btn-outline-secondary" target="_blank" rel="noopener" href="${esc(recipeLink(e.tandoor_recipe_id))}">Open recipe in Tandoor</a>` : ''}
      ${['tandoor', 'tandoor_shared'].includes(e.source) && !e.orphaned ? '' : '<button class="btn btn-outline-danger" data-act="delete">Delete</button>'}
    </div>`;
  const patch = async data => { await api('/log/' + e.id, { method: 'PATCH', body: data }); await done('Saved'); };
  body.querySelector('#slot').onchange = guard(async ev => {
    const name = ev.target.selectedOptions[0].text;
    await api('/log/' + e.id, { method: 'PATCH', body: { meal_slot: ev.target.value } });
    await done('Moved to ' + name);
  });
  body.querySelector('#servings').onsubmit = guard(async ev => {
    ev.preventDefault();
    await patch({ eaten_servings: ev.target.querySelector('input').value });
  });
  body.querySelectorAll('[data-act]').forEach(b => b.onclick = guard(async () => {
    if (b.dataset.act === 'edit') await openEdit(e);
    else if (b.dataset.act === 'skip') await patch({ status: e.status === 'skipped' ? 'planned' : 'skipped' });
    else if (b.dataset.act === 'count') await patch({ counted: !e.counted });
    else if (confirm('Delete this entry?')) {
      await api('/log/' + e.id, { method: 'DELETE' });
      await done('Deleted');
    }
  }));
  sheet().show();
}

const slotSelect = chosen => `
    <select id="slot" class="form-select mb-2" aria-label="Meal">
      ${['breakfast', 'lunch', 'dinner', 'snack'].map(s => `<option value="${s}" ${s === chosen ? 'selected' : ''}>${s[0].toUpperCase() + s.slice(1)}</option>`).join('')}
    </select>`;

/** A saved ingredient as a row that can be changed. */
async function reopen(i) {
  const saved = { name: i.unit, macros: scaled(i.macros, 1 / i.amount) };
  const item = { name: i.name, amount: +(+i.amount).toFixed(3), unit: i.unit, units: [saved] };
  if (i.tandoor_recipe_id) return { ...item, kind: 'recipe', id: i.tandoor_recipe_id };
  if (!i.tandoor_food_id) return { ...item, kind: 'usda' };
  // Other units come from Tandoor. If the food is gone there, its saved values still work.
  const units = await api(`/foods/${i.tandoor_food_id}/units`).catch(() => []);
  return units.some(u => u.name === i.unit) ? { ...item, kind: 'food', id: i.tandoor_food_id, units } : { ...item, kind: 'usda' };
}

async function openEdit(e) {
  // Entries saved without ingredient details open with their totals as typed macros.
  const full = e.items?.length && e.items.every(i => i.macros && (i.extra || i.amount > 0));
  const loaded = full ? await Promise.all(e.items.filter(i => !i.extra).map(reopen)) : [];
  const typed = full ? e.items.find(i => i.extra)?.macros || {} : e;
  picked = loaded;
  title.textContent = 'Edit entry';
  body.innerHTML = slotSelect(e.meal_slot) + '<div id="pane"></div>';
  entryForm({ name: e.name, typed, button: 'Save', save: async data => {
    await api('/log/' + e.id, { method: 'PUT', body: { ...data, meal_slot: where().meal_slot } });
    await done('Saved');
  } });
}

export function openLog() {
  picked = [];
  title.textContent = 'Log food';
  body.innerHTML = `${slotSelect(defaultSlot())}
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

const MACROS = [['kcal', 'kcal'], ['protein_g', 'Protein (g)'], ['carbs_g', 'Carbs (g)'], ['fat_g', 'Fat (g)'], ['fiber_g', 'Fiber (g)']];
const NUMBER = 'type="number" step="any" min="0" inputmode="decimal"';

/** A label, then ingredients, typed macros, or both added together: always one entry. */
function quickAdd(code) {
  if (code) return newProduct(code);
  entryForm({ name: '', typed: {}, button: 'Add', save: async data => {
    if (data.items.length) await post('/log/adhoc', { ...where(), ...data });
    else await post('/log/quick', { ...where(), name: data.name, ...data.extra });
    picked = [];
    await done();
  } });
}

function entryForm({ name, typed: start, button: label, save }) {
  // The search box stays outside the form, so Enter in it does not submit.
  pane().innerHTML = `
    ${field('name', 'Label', 'form="quick" required maxlength="200" placeholder="e.g. Chicken wrap" autocomplete="off"')}
    <h3 class="h6 mt-2">Ingredients <span class="fw-normal text-muted">(optional)</span></h3>
    <div id="picked"></div>
    <div id="finder"></div>
    <button type="button" class="btn btn-outline-success w-100 mb-2" id="scan-item">Scan a barcode to add an ingredient</button>
    <div id="scan-box"></div>
    <form id="quick">
      <h3 class="h6 mt-3">Macros <span class="fw-normal text-muted" id="macro-hint"></span></h3>
      <div class="row g-2">${MACROS.map(([k, label]) => `<div class="col-6">${field(k, label)}</div>`).join('')}</div>
      <p class="mt-2 mb-2" id="total" aria-live="polite"></p>
      <button class="btn btn-success w-100">${label}</button>
    </form>`;
  const form = pane().querySelector('#quick');
  form.elements.name.value = name;
  MACROS.forEach(([k]) => { if (start[k] != null) form.elements[k].value = +start[k].toFixed(2); });
  const typed = () => Object.fromEntries(MACROS.map(([k]) => [k, form.elements[k].value]).filter(([, v]) => v !== ''));
  const update = () => {
    const extra = typed();
    form.elements.kcal.required = !picked.length;
    pane().querySelector('#macro-hint').textContent = picked.length ? '(optional, added to the ingredients)' : '(or add ingredients above)';
    const sum = k => picked.reduce((n, p) => n + (macrosOf(p)[k] || 0), 0) + (+extra[k] || 0);
    pane().querySelector('#total').innerHTML = `<strong>Total ${num(sum('kcal'))} kcal</strong>
      <span class="small text-muted d-block">${num(sum('protein_g'))} g protein · ${num(sum('carbs_g'))} g carbs · ${num(sum('fat_g'))} g fat · ${num(sum('fiber_g'))} g fiber</span>`;
  };
  const draw = () => { drawRows(pane().querySelector('#picked'), 'quick', draw, update); update(); };
  finder(pane().querySelector('#finder'), 'Search to add an ingredient', item => {
    picked.push(item);
    finder.clear();
    draw();
    focusLast();
  });
  const scanButton = pane().querySelector('#scan-item'), scanBox = pane().querySelector('#scan-box');
  const closeScan = () => { stopScan(); scanBox.innerHTML = ''; scanButton.hidden = false; };
  scanButton.onclick = () => {
    scanButton.hidden = true;
    scanBox.innerHTML = `<video id="item-video" muted playsinline></video>
      <form id="item-code" class="input-group my-2"><input class="form-control" inputmode="numeric" pattern="[0-9]{6,14}" placeholder="Or type the barcode" required aria-label="Barcode">
        <button class="btn btn-outline-success">Look up</button><button type="button" class="btn btn-outline-secondary" data-close>Cancel</button></form>
      <div id="item-product"></div>`;
    scanBox.querySelector('[data-close]').onclick = closeScan;
    const found = guard(async code => {
      stopScan();
      scanBox.querySelector('#item-video').hidden = true;
      await barcodeItem(code, scanBox.querySelector('#item-product'), item => {
        closeScan();
        picked.push(item);
        draw();
        focusLast();
      });
    });
    scanBox.querySelector('#item-code').onsubmit = ev => { ev.preventDefault(); found(ev.target.querySelector('input').value); };
    readCode(scanBox.querySelector('#item-video'), found);
  };
  form.oninput = update;
  form.onsubmit = guard(async ev => {
    ev.preventDefault();
    stopScan();
    const button = form.querySelector('button');
    button.disabled = true;
    try {
      await save({ name: form.elements.name.value, items: picked.map(asItem), extra: typed() });
    } finally { button.disabled = false; }
  });
  draw();
}

/** A scanned product as an ingredient: servings and grams as units, when the product has them. */
async function barcodeItem(code, box, pick) {
  if (!/^\d{6,14}$/.test(code)) return toast('Not a product barcode');
  const p = await api('/barcode/' + code);
  const bySize = p.found && p.per_serving?.kcal != null, byGrams = p.found && p.per_100g?.kcal != null;
  if (bySize || byGrams) {
    const units = [];
    if (bySize) units.push({ name: `serving${p.serving_g ? ` (${p.serving_g} g)` : ''}`, macros: p.per_serving });
    if (byGrams) units.push({ name: 'g', macros: scaled(p.per_100g, 1 / 100) });
    return pick({ kind: 'barcode', name: [p.brand, p.name || code].filter(Boolean).join(' '), units,
      unit: units[0].name, amount: bySize ? 1 : p.serving_g || 100 });
  }
  // Unknown: save the values for the household, as the Scan tab does, then add it.
  box.innerHTML = `<form class="border rounded p-2 mb-2">
    <p class="small mb-1">Unknown barcode <strong>${esc(code)}</strong>. Enter the values for one serving; the next scan will find them.</p>
    ${field('name', 'Name', 'required maxlength="200"')}
    <div class="row g-2">${MACROS.map(([k, label]) => `<div class="col-6">${field(k, label, NUMBER + (k === 'kcal' ? ' required' : ''))}</div>`).join('')}
      <div class="col-6">${field('serving_g', 'Serving (g, optional)')}</div></div>
    <button class="btn btn-success w-100">Save and add</button></form>`;
  box.querySelector('form').onsubmit = guard(async ev => {
    ev.preventDefault();
    await post('/barcode/' + code, { ...values(ev.target), per: 'serving' });
    await barcodeItem(code, box, pick);
  });
}

/** An unknown barcode: the values are saved for the household and then logged. */
function newProduct(code) {
  pane().innerHTML = `<form>
    <p class="small">Unknown barcode <strong>${esc(code)}</strong>. Enter the values for one serving; the next scan will find them.</p>
    ${field('name', 'Name', 'required maxlength="200"')}
    ${MACROS.map(([k, label]) => field(k, label, NUMBER + (k === 'kcal' ? ' required' : ''))).join('')}
    ${field('serving_g', 'Serving size (g, optional)')}
    <button class="btn btn-success w-100">Add</button></form>`;
  pane().querySelector('form').onsubmit = guard(async ev => {
    ev.preventDefault();
    await post('/barcode/' + code, { ...values(ev.target), per: 'serving' });
    await post('/log/barcode', { ...where(), barcode: code, servings: 1 });
    await done();
  });
}

const scaled = (macros, by) => Object.fromEntries(Object.entries(macros).map(([k, v]) => [k, v == null ? null : v * by]));
/** Macros of the chosen amount. Every unit carries the macros of one of it. */
const macrosOf = p => scaled(p.units.find(u => u.name === p.unit).macros, +p.amount || 0);
const asItem = p => p.kind === 'food' ? { tandoor_food_id: p.id, unit: p.unit, amount: p.amount }
  : p.kind === 'recipe' ? { tandoor_recipe_id: p.id, amount: p.amount }
    : { name: p.name, amount: p.amount, unit: p.unit.replace(/ \([\d.]+ g\)$/, ''), macros: macrosOf(p) };

function search() {
  pane().innerHTML = '<div id="picked"></div><div id="finder"></div>';
  finder(pane().querySelector('#finder'), 'Search foods and recipes', item => {
    picked.push(item);
    drawPicked();
    focusLast();
  });
  drawPicked();
}

function focusLast() {
  const inputs = pane().querySelectorAll('[data-amount]');
  inputs[inputs.length - 1]?.focus();
}

/** Search box over Tandoor and, on request, USDA. Calls pick(item) for what is chosen. */
function finder(root, placeholder, pick) {
  root.innerHTML = `
    <input type="search" class="form-control mb-2" id="q" placeholder="${placeholder}" aria-label="${placeholder}" autocomplete="off">
    ${state.me.tandoor_linked ? '' : '<p class="small text-muted">Link Tandoor in Settings to search your own foods and recipes.</p>'}
    <div id="results"></div>
    <button type="button" class="btn btn-outline-success w-100 my-2" id="more" hidden>Search the USDA food database</button>
    <div id="usda"></div>`;
  const q = root.querySelector('#q'), list = root.querySelector('#results');
  const more = root.querySelector('#more'), usda = root.querySelector('#usda');
  let timer, latest = 0;
  q.oninput = () => {
    clearTimeout(timer);
    const id = ++latest;
    usda.innerHTML = '';
    more.hidden = q.value.trim().length < 2;
    timer = setTimeout(guard(async () => {
      const term = encodeURIComponent(q.value);
      const [foods, recipes] = state.me.tandoor_linked && !more.hidden
        ? await Promise.all([api('/foods/search?q=' + term), api('/foods/recipes?q=' + term)]) : [[], []];
      if (id === latest && list.isConnected) showTandoor(list, foods, recipes, !more.hidden, pick);
    }), 300);
  };
  more.onclick = guard(async () => {
    const id = latest;
    more.disabled = true;
    usda.innerHTML = '<p class="text-muted">Searching…</p>';
    try {
      const rows = await api('/foods/usda?q=' + encodeURIComponent(q.value));
      if (id === latest) showUsda(usda, rows, pick);
    } catch (e) {
      if (id === latest) usda.innerHTML = '';
      throw e;
    } finally { more.disabled = false; }
  });
  finder.clear = () => {
    clearTimeout(timer);
    latest++;
    q.value = list.innerHTML = usda.innerHTML = '';
    more.hidden = true;
  };
}

function showTandoor(list, foods, recipes, searched, pick) {
  const heading = text => `<h3 class="h6 text-muted mt-2">${text}</h3>`;
  list.innerHTML = (recipes.length ? heading('Recipes') + `<div class="list-group">${recipes.map(r =>
    `<button class="list-group-item list-group-item-action" data-recipe="${r.id}">${esc(r.name)}</button>`).join('')}</div>` : '')
    + (foods.length ? heading('Tandoor foods') + `<div class="list-group">${foods.map((f, i) => f.has_nutrition
      ? `<button class="list-group-item list-group-item-action" data-i="${i}">${esc(f.name)}
           <span class="small text-muted d-block">${num(f.kcal)} kcal per ${f.per_amount} ${esc(f.per_unit)}</span></button>`
      : `<div class="list-group-item">${esc(f.name)}<span class="small d-block"><span class="badge text-bg-warning">missing nutrition</span>
           <a href="${esc(f.tandoor_link)}" target="_blank" rel="noopener">fix in Tandoor</a></span></div>`).join('')}</div>` : '')
    || (searched && state.me.tandoor_linked ? '<p class="text-muted">Nothing in Tandoor.</p>' : '');
  list.querySelectorAll('[data-i]').forEach(b => b.onclick = guard(async () => {
    const food = foods[+b.dataset.i];
    const units = await api(`/foods/${food.id}/units`);
    pick({ kind: 'food', id: food.id, name: food.name, units, unit: units[0]?.name, amount: '' });
  }));
  list.querySelectorAll('[data-recipe]').forEach(b => b.onclick = guard(async () => {
    const r = await api('/foods/recipes/' + b.dataset.recipe);
    if (r.kcal == null) return toast(`${r.name} has incomplete nutrition. Fix it in Tandoor first.`);
    pick({ kind: 'recipe', id: r.id, name: r.name, units: [{ name: 'servings', macros: r }], unit: 'servings', amount: 1,
      note: `${num(r.kcal)} kcal per serving` });
  }));
}

function showUsda(box, rows, pick) {
  box.innerHTML = rows.length ? `<div class="list-group">${rows.map((f, i) => `
    <button class="list-group-item list-group-item-action" data-i="${i}">${esc(f.name)}
      <span class="small text-muted d-block">${f.brand ? esc(f.brand) + ' · ' : ''}${num(f.per_100g.kcal)} kcal per 100 g</span></button>`).join('')}</div>`
    : '<p class="text-muted">Nothing found. Use Quick add.</p>';
  box.querySelectorAll('[data-i]').forEach(b => b.onclick = () => {
    const f = rows[+b.dataset.i];
    pick({ kind: 'usda', id: f.fdc_id, name: f.name, unit: 'g', amount: '',
      units: f.units.map(u => ({ name: u.name, macros: scaled(f.per_100g, u.grams / 100) })) });
  });
}

/** The chosen items with amount, unit and remove. `formId` is the form that validates them. */
function drawRows(box, formId, redraw, changed = () => {}) {
  box.innerHTML = picked.map((p, i) => `
    <div class="small mt-2">${esc(p.name)}${p.note ? ` <span class="text-muted">· ${esc(p.note)}</span>` : ''}</div>
    <div class="input-group mb-1">
      <input class="form-control" form="${formId}" type="number" step="any" min="0.01" inputmode="decimal" required placeholder="Amount" data-amount="${i}" value="${p.amount}" aria-label="Amount of ${esc(p.name)}">
      <select class="form-select" data-unit="${i}" aria-label="Unit for ${esc(p.name)}">${p.units.map(u => `<option ${u.name === p.unit ? 'selected' : ''}>${esc(u.name)}</option>`).join('')}</select>
      <button type="button" class="btn btn-outline-secondary" data-remove="${i}" aria-label="Remove ${esc(p.name)}">×</button>
    </div>`).join('');
  box.querySelectorAll('[data-amount]').forEach(x => x.oninput = () => { picked[+x.dataset.amount].amount = x.value; changed(); });
  box.querySelectorAll('[data-unit]').forEach(x => x.onchange = () => { picked[+x.dataset.unit].unit = x.value; changed(); });
  box.querySelectorAll('[data-remove]').forEach(x => x.onclick = () => { picked.splice(+x.dataset.remove, 1); redraw(); });
}

function drawPicked() {
  const box = pane().querySelector('#picked');
  box.innerHTML = '<div id="rows"></div><form id="pick" class="mb-3"></form>';
  drawRows(box.querySelector('#rows'), 'pick', drawPicked);
  const form = box.querySelector('form');
  form.innerHTML = picked.length ? `<button class="btn btn-success w-100">Add ${picked.length} item${picked.length > 1 ? 's' : ''}</button>` : '';
  form.onsubmit = guard(async ev => {
    ev.preventDefault();
    form.querySelector('button').disabled = true;
    try {
      await logPicked();
    } catch (e) {
      drawPicked();  // what was logged is gone from the list, so a retry cannot log it twice
      throw e;
    }
    await done();
  });
}

/** Tandoor foods become one entry together; each recipe and USDA food is its own entry. */
async function logPicked() {
  for (const p of picked.filter(x => x.kind !== 'food')) {
    if (p.kind === 'recipe') {
      await post('/log/recipe', { ...where(), tandoor_recipe_id: p.id, servings: p.amount });
    } else {
      await post('/log/adhoc', { ...where(), name: p.name, items: [asItem(p)] });
    }
    picked.splice(picked.indexOf(p), 1);
  }
  if (picked.length) {
    await post('/log/adhoc', { ...where(), items: picked.map(asItem) });
    picked = [];
  }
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
  readCode(pane().querySelector('#video'), lookUp);
}

/** Read one barcode with the camera into `video`, then call found(code). Typing stays possible. */
async function readCode(video, found) {
  stopScan();
  if (!window.ZXingBrowser) return toast('Scanner did not load. Type the barcode.');
  const run = ++scanRun;
  try {
    let done = false;
    const controls = await new ZXingBrowser.BrowserMultiFormatReader().decodeFromConstraints(
      { video: { facingMode: 'environment' } }, video, (result, _err, c) => {
        if (!result || done || run !== scanRun) return;
        done = true;
        c.stop();
        found(result.getText());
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

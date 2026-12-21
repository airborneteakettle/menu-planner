import { api, esc, toast, guard } from './api.js';
import { state, refresh, ML_PER_OZ, waterIn } from './app.js';

const GOALS = [['calories_target', 'Calories (kcal)'], ['protein_g_target', 'Protein (g)'], ['carbs_g_target', 'Carbs (g)'],
  ['fat_g_target', 'Fat (g)'], ['fiber_g_target', 'Fiber (g)'], ['goal_weight', 'Goal weight']];

export async function renderSettings(view) {
  const me = state.me;
  const [goal, types] = await Promise.all([
    api('/goals/current'),
    me.tandoor_linked ? api('/settings/meal-types').catch(e => { toast(e.message); return []; }) : [],
  ]);
  view.innerHTML = `
    <p><a href="#today">‹ Back</a></p>
    <section class="card mb-3"><div class="card-body">
      <p class="mb-2">Signed in as <strong>${esc(me.name || me.username)}</strong>${me.email ? ` <span class="text-muted">(${esc(me.email)})</span>` : ''}</p>
      ${me.logout_url ? `<a class="btn btn-outline-secondary btn-sm" href="${esc(me.logout_url)}">Sign out</a>` : ''}
    </div></section>

    <section class="card mb-3"><div class="card-body">
      <h2 class="h6">Daily goals</h2>
      <form id="goals" class="row g-2">${GOALS.map(([k, label]) => `<label class="col-6 form-label">${label}
        <input class="form-control" type="number" step="any" min="0" inputmode="decimal" name="${k}" value="${goal[k] ?? ''}"></label>`).join('')}
        <label class="col-6 form-label">Water (${me.water_unit})
          <input class="form-control" type="number" step="any" min="0" inputmode="decimal" name="water"
            value="${goal.water_ml_target ? +waterIn(goal.water_ml_target, me.water_unit).toFixed(1) : ''}"></label>
        <label class="col-6 form-label">Water unit
          <select class="form-select" id="water-unit">${[['oz', 'fl oz'], ['ml', 'ml']].map(([v, t]) =>
            `<option value="${v}" ${v === me.water_unit ? 'selected' : ''}>${t}</option>`).join('')}</select></label>
        <p class="col-12 small text-muted mb-1">Calories = protein × 4 + carbs × 4 + fat × 9.</p>
        <div class="col-12"><button class="btn btn-success w-100">Save goals</button></div></form>
    </div></section>

    <section class="card mb-3"><div class="card-body">
      <h2 class="h6">Tandoor ${me.tandoor_linked ? '<span class="badge text-bg-success">linked</span>' : ''}</h2>
      <p class="small text-muted">In Tandoor, make an API token with <strong>read</strong> scope and paste it here.</p>
      <form id="token" class="input-group"><input class="form-control" type="password" autocomplete="off" placeholder="API token" required>
        <button class="btn btn-success">Link</button></form>
    </div></section>

    ${types.length ? `<section class="card mb-3"><div class="card-body">
      <h2 class="h6">Meal types</h2>
      <form id="types">${types.map(t => `<div class="input-group mb-1"><span class="input-group-text w-50">${esc(t.name)}</span>
        <select class="form-select" data-id="${t.id}" data-name="${esc(t.name)}">${['breakfast', 'lunch', 'dinner', 'snack']
          .map(s => `<option ${s === t.meal_slot ? 'selected' : ''}>${s}</option>`).join('')}</select></div>`).join('')}
        <button class="btn btn-success w-100 mt-2">Save mapping</button></form>
    </div></section>` : ''}

    <section class="card mb-3"><div class="card-body">
      <div class="form-check form-switch"><input class="form-check-input" type="checkbox" id="shared" ${me.count_shared_meals ? 'checked' : ''}>
        <label class="form-check-label" for="shared">Count meals that others share with me</label></div>
      <label class="form-label mt-3 w-100">Time zone<input class="form-control" id="tz" value="${esc(me.timezone)}"></label>
    </div></section>`;

  // Calories follow the macros once all three are filled in; otherwise they can be typed.
  const goals = view.querySelector('#goals');
  const calc = () => {
    const [p, c, f] = ['protein_g_target', 'carbs_g_target', 'fat_g_target'].map(k => goals.elements[k].value);
    const all = p !== '' && c !== '' && f !== '';
    goals.elements.calories_target.readOnly = all;
    if (all) goals.elements.calories_target.value = Math.round(4 * p + 4 * c + 9 * f);
  };
  goals.oninput = calc;
  calc();

  view.querySelector('#goals').onsubmit = guard(async ev => {
    ev.preventDefault();
    const { water, ...rest } = Object.fromEntries(new FormData(ev.target));
    const water_ml_target = water === '' ? null : +water * (me.water_unit === 'oz' ? ML_PER_OZ : 1);
    await api('/goals', { method: 'POST', body: { ...rest, water_ml_target } });
    toast('Goals saved');
  });
  view.querySelector('#token').onsubmit = guard(async ev => {
    ev.preventDefault();
    const res = await api('/settings/tandoor-token', { method: 'PUT', body: { token: ev.target.querySelector('input').value } });
    toast(res.sync.status === 'error' ? res.sync.error : 'Tandoor linked');
    await refresh();
  });
  const types_ = view.querySelector('#types');
  if (types_) types_.onsubmit = guard(async ev => {
    ev.preventDefault();
    await api('/settings/meal-types', { method: 'PUT', body: { mapping: [...ev.target.querySelectorAll('select')]
      .map(s => ({ id: +s.dataset.id, name: s.dataset.name, meal_slot: s.value })) } });
    toast('Mapping saved');
  });
  const save = data => guard(async () => { await api('/settings', { method: 'PUT', body: data() }); toast('Saved'); await refresh(); })();
  view.querySelector('#shared').onchange = ev => save(() => ({ count_shared_meals: ev.target.checked }));
  // The unit changes how water is shown; the goal itself is kept in ml.
  view.querySelector('#water-unit').onchange = ev => save(() => ({ water_unit: ev.target.value }));
  view.querySelector('#tz').onchange = ev => save(() => ({ timezone: ev.target.value.trim() }));
}

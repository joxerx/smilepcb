import { colors, fit, paint, prepare } from './board.js';

const $ = selector => document.querySelector(selector);
const all = selector => [...document.querySelectorAll(selector)];
const canvas = $('#board');
const reduce = matchMedia('(prefers-reduced-motion: reduce)');
const names = { compact68: 'Compact68', ansi61: 'ANSI61', st40: 'ST40' };
const stages = [
  ['Layout', 'The KLE layout defines the key positions. The config supplies keycodes and enables per-key RGB.'],
  ['Rows + RGB', 'Each row gets a matrix trace, an LED chain and a power rail. Zoom in to see the repeated connections.'],
  ['Fanout', 'Columns join the STM32 in parallel groups. The router connects the rows and the USB pair.'],
  ['Power', 'Power and control traces connect the STM32, regulator and RGB buffer.'],
  ['Ground', 'Ground pours and stitching vias complete the board. Fills are hidden so you can inspect the traces.']
];
const last = stages.length - 1;
const netNames = { columns: 'Columns', rows: 'Rows', rgb: 'RGB', power: 'Power', usb: 'USB', ground: 'GND', local: 'Other' };
const params = new URLSearchParams(location.search);
const state = {
  board: Object.hasOwn(names, params.get('board')) ? params.get('board') : 'compact68',
  stage: /^[0-4]$/.test(params.get('stage')) ? Number(params.get('stage')) : last,
  face: ['F','B'].includes(params.get('layer')) ? params.get('layer') : 'both',
  focus: params.get('view') === 'mcu', net: null, center: [0, 0], zoom: 1
};
if (!state.stage) state.focus = false;
const cache = new Map();
let autoplay = params.get('play') === '1' && !reduce.matches;
let data, playing = false, speed = 1, timer, reveal, loadId = 0;
const pointers = new Map();

for (const el of all('.checks span')) {
  el.insertAdjacentHTML('afterbegin', '<svg aria-hidden="true"><use href="#check"/></svg>');
}
for (const [i, [name]] of stages.entries()) {
  const button = document.createElement('button');
  button.textContent = name;
  button.addEventListener('click', () => jump(i));
  $('#timeline').append(button);
}
for (const [group, label] of Object.entries(netNames)) {
  const button = document.createElement('button');
  button.textContent = label;
  button.style.setProperty('--net', colors[group]);
  button.dataset.net = group;
  button.title = 'Highlight ' + label;
  button.addEventListener('click', () => {
    state.net = state.net === group ? null : group;
    render();
  });
  $('#legend').append(button);
}

function baseCenter() {
  const [x,y] = data.bounds;
  return [x + data.width / 2, y + data.height / 2];
}

function setView(focus) {
  state.focus = focus;
  state.zoom = 1;
  state.center = baseCenter();
  if (focus) {
    // Keep the USB connector visible even when it occupies the next row.
    const bottom = Math.max(data.mcu[1] + 960, data.connector[1] + 410);
    const top = data.mcu[1] - 1240;
    state.center = [data.mcu[0], (top + bottom) / 2];
    state.zoom = Math.min(canvas.clientWidth / 6400, canvas.clientHeight / (bottom - top)) / fit(canvas, data);
  }
}

function annotate() {
  const { stage, board, face, net } = state;
  $('#workspace').classList.toggle('layout', !stage);
  for (const b of all('[data-board]')) b.setAttribute('aria-pressed', b.dataset.board === board);
  for (const b of all('[data-face]')) {
    b.setAttribute('aria-pressed', b.dataset.face === face);
    b.disabled = !stage;
  }
  for (const b of all('[data-net]')) {
    b.setAttribute('aria-pressed', b.dataset.net === net);
    b.disabled = !stage || !data.traces.some(t =>
      (t.mask & (1 << (stage - 1))) && t.net === b.dataset.net && (face === 'both' || face === t.layer));
  }
  for (const [i,b] of all('#timeline button').entries()) {
    b.classList.toggle('done', i < stage);
    b.setAttribute('aria-current', i === stage ? 'step' : 'false');
  }
  const time = Math.round(data.elapsed);
  $('#duration span').textContent = Math.floor(time / 60) + 'm ' + String(time % 60).padStart(2, '0') + 's';
  const inset = board === 'st40' && stage === 2;
  $('#caption').textContent = inset
    ? 'Column bundles meet the STM32 between sockets. The USB pair runs down to the cable connector.'
    : stages[stage][1];
  const saved = data.snapshots[stage - 1];
  const [first, second] = all('#counts span');
  first.textContent = saved ? saved.segments.toLocaleString('en-US') + ' segments' : data.keys.length + ' keys';
  second.textContent = saved ? saved.vias + ' vias' : data.keys.length + ' LEDs';
  const faceText = face === 'both' ? 'Both layers' : face + '.Cu';
  $('#detail-face').textContent = faceText;
  canvas.setAttribute('aria-label', [names[board], stages[stage][0], stage ? faceText : 'KLE', netNames[net] || ''].join(' '));
  $('#back').disabled = stage === 0;
  $('#forward').disabled = stage === last;
  $('#focus').disabled = !stage;
  $('#focus').setAttribute('aria-label', 'Toggle STM32 close-up');
}

function updateLink() {
  const url = new URL(location.href);
  url.search = '';
  if (state.board !== 'compact68') url.searchParams.set('board', state.board);
  if (state.stage !== last) url.searchParams.set('stage', state.stage);
  if (state.face !== 'both') url.searchParams.set('layer', state.face);
  if (state.focus) url.searchParams.set('view', 'mcu');
  if (url.href !== location.href) history.replaceState(null, '', url);
}

function redraw() {
  if (!data) return;
  cancelAnimationFrame(reveal);
  $('#workspace').classList.toggle('zoomed', state.zoom > 1);
  $('#scale').textContent = Math.round(state.zoom * 100) + '%';
  $('#out').disabled = state.zoom <= 1;
  $('#in').disabled = state.zoom >= 18;
  $('#focus').setAttribute('aria-pressed', state.focus);
  canvas.style.cursor = state.zoom > 1 ? pointers.size ? 'grabbing' : 'grab' : 'zoom-in';
  paint(canvas, data, state);
  paint($('#detail'), data, state, true);
}

// Wipe between saved states. Never infer a route from its endpoints.
function render(animated = false) {
  if (!data) return;
  const before = animated && !reduce.matches ? document.createElement('canvas') : null;
  if (before) {
    before.width = canvas.width;
    before.height = canvas.height;
    before.getContext('2d').drawImage(canvas, 0, 0);
  }
  annotate();
  if (state.focus) setView(true);
  redraw();
  updateLink();
  if (!before || before.width !== canvas.width || before.height !== canvas.height) return;
  const after = document.createElement('canvas');
  after.width = canvas.width;
  after.height = canvas.height;
  after.getContext('2d').drawImage(canvas, 0, 0);
  const c = canvas.getContext('2d');
  const start = performance.now();
  function draw(now) {
    const fraction = Math.min(1, Math.max(0, now - start) * speed / 700);
    const x = Math.round(after.width * fraction);
    c.setTransform(1, 0, 0, 1, 0, 0);
    c.clearRect(0, 0, after.width, after.height);
    if (x > 0) c.drawImage(after, 0, 0, x, after.height, 0, 0, x, after.height);
    if (fraction < 1) {
      const w = after.width - x;
      if (w) c.drawImage(before, x, 0, w, after.height, x, 0, w, after.height);
      c.fillStyle = '#5de7c6';
      c.fillRect(x, 0, 3, after.height);
      reveal = requestAnimationFrame(draw);
    }
  }
  reveal = requestAnimationFrame(draw);
}

function playback(run) {
  clearTimeout(timer);
  playing = run;
  const label = run ? 'Pause' : state.stage === last ? 'Play from start' : 'Play';
  $('#toggle use').setAttribute('href', run ? '#pause' : '#play');
  $('#toggle').setAttribute('aria-label', label);
  $('#toggle').title = label + ' (Space)';
  if (!run) return;
  timer = setTimeout(() => {
    state.stage++;
    render(true);
    playback(state.stage < last);
  }, 2600 / speed);
}

function toggle() {
  if (!data) return;
  if (playing) {
    playback(false);
    redraw();
    return;
  }
  if (state.stage === last) jump(0);
  state.net = null;
  render();
  playback(true);
}

function jump(stage) {
  if (!data) return;
  state.stage = Math.max(0, Math.min(last, stage));
  playback(false);
  if (!state.stage) setView(false);
  if (!state.stage || !data.traces.some(t =>
    t.net === state.net && (t.mask & (1 << (state.stage - 1))) && (state.face === 'both' || state.face === t.layer))) {
    state.net = null;
  }
  render();
}

async function selectBoard(name) {
  const id = ++loadId;
  playback(false);
  $('#loading').hidden = false;
  $('#loading').textContent = 'Loading ' + names[name] + '…';
  try {
    if (!cache.has(name)) {
      const res = await fetch('./data/' + name + '.json?v=2.1.0');
      if (!res.ok) throw new Error('HTTP ' + res.status);
      cache.set(name, prepare(await res.json()));
    }
    if (id !== loadId) return;
    data = cache.get(name);
    state.board = name;
    setView(state.focus);
    render();
    $('#loading').hidden = true;
    if (autoplay) {
      autoplay = false;
      jump(0);
      playback(true);
    }
  } catch (error) {
    if (id === loadId) $('#loading').textContent = 'Could not load ' + names[name] + '. Select the board to retry.';
    console.error(error);
  }
}

for (const b of all('[data-board]')) b.onclick = () => selectBoard(b.dataset.board);
for (const b of all('[data-face]')) b.onclick = () => {
  if (!data) return;
  state.face = b.dataset.face;
  state.net = null;
  render();
};
$('#back').onclick = () => jump(state.stage - 1);
$('#forward').onclick = () => jump(state.stage + 1);
$('#toggle').onclick = toggle;
$('#speed').onclick = () => {
  speed = speed === 1 ? 2 : speed === 2 ? .5 : 1;
  $('#speed').textContent = speed + '×';
  playback(playing);
};
const guide = $('#guide');
$('#about').onclick = () => { playback(false); guide.showModal(); };
guide.addEventListener('click', e => { if (e.target === guide) guide.close(); });
document.addEventListener('visibilitychange', () => { if (document.hidden) playback(false); });

function view(focus = false) {
  if (!data) return;
  setView(focus && state.stage > 0);
  redraw();
  updateLink();
}
$('#focus').onclick = () => view(!state.focus);
$('#fit-view').onclick = $('#scale').onclick = () => view();
$('#in').onclick = () => zoom(1.5);
$('#out').onclick = () => zoom(1 / 1.5);

function adjust(factor, point = [0,0], delta = [0,0]) {
  const scale = fit(canvas, data) * state.zoom;
  const z = Math.min(18, Math.max(1, state.zoom * factor));
  if (z <= 1.001) return view();
  const next = fit(canvas, data) * z;
  state.center = state.center.map((v, i) => {
    const value = v + (point[i] - delta[i]) / scale - point[i] / next;
    return Math.max(data.bounds[i], Math.min(data.bounds[i + 2], value));
  });
  state.zoom = z;
  state.focus = false;
  redraw();
  updateLink();
}
function zoom(factor) {
  if (data) adjust(factor);
}
function pointer(e) {
  const box = canvas.getBoundingClientRect();
  return [e.clientX - box.left - box.width / 2, e.clientY - box.top - box.height / 2];
}
canvas.addEventListener('wheel', e => {
  if (!data) return;
  e.preventDefault();
  adjust(Math.exp(-Math.max(-120, Math.min(120, e.deltaY)) * .0045), pointer(e));
}, { passive: false });
let tap = null;
canvas.addEventListener('pointerdown', e => {
  if (!data || e.button !== 0) return;
  canvas.setPointerCapture(e.pointerId);
  pointers.set(e.pointerId, pointer(e));
  tap = pointers.size === 1 ? pointer(e) : null;
});
function gesture() {
  const [a,b] = pointers.values();
  if (!b) return [a,1];
  return [[(a[0]+b[0])/2, (a[1]+b[1])/2], Math.max(1, Math.hypot(a[0]-b[0], a[1]-b[1]))];
}
canvas.addEventListener('pointermove', e => {
  if (!pointers.has(e.pointerId)) return;
  const [prev,d] = gesture();
  pointers.set(e.pointerId, pointer(e));
  const [point,r] = gesture();
  if (tap && Math.hypot(point[0]-tap[0],point[1]-tap[1]) < 4) return;
  tap = null;
  if (state.zoom > 1 || r !== d) adjust(r / d, point, point.map((v,i) => v - prev[i]));
});
function release(e) {
  if (!pointers.delete(e.pointerId)) return;
  if (e.type === 'pointerup' && tap && state.zoom === 1) adjust(2.5, tap);
  tap = null;
  if (!pointers.size) redraw();
}
canvas.onpointerup = canvas.onpointercancel = canvas.onlostpointercapture = release;
canvas.ondblclick = () => view();

document.addEventListener('keydown', e => {
  if (guide.open || !data || e.altKey || e.ctrlKey || e.metaKey) return;
  if (e.key === 'ArrowRight') jump(state.stage + 1);
  else if (e.key === 'ArrowLeft') jump(state.stage - 1);
  else if (e.key === '0' || e.key === 'Escape') view();
  else if (e.key === '+' || e.key === '=') zoom(1.5);
  else if (e.key === '-') zoom(1/1.5);
  else if (e.key.toLowerCase() === 'm') view(!state.focus);
  else if (e.code === 'Space' && !e.target.closest('button,a')) toggle();
  else return;
  e.preventDefault();
});
new ResizeObserver(() => {
  if (data && state.focus) setView(true);
  redraw();
}).observe(canvas);
selectBoard(state.board);

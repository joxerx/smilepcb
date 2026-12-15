// Display coordinates are hundredths of a millimeter. Both faces use the front view.
export const colors = {
  columns: '#ffcb70', rows: '#5ce7c7', rgb: '#f48acf',
  power: '#ff8b67', usb: '#a7ccff', ground: '#7894b4', local: '#8a82bc'
};

function shapes(items) {
  const result = new Path2D();
  for (const [d, coords] of items) {
    const path = new Path2D(d);
    for (let i = 0; i < coords.length; i += 2) {
      result.addPath(path, { e: coords[i], f: coords[i + 1] });
    }
  }
  return result;
}

function circles(coords, diameter) {
  const result = new Path2D();
  for (let i = 0; i < coords.length; i += 2) {
    const x = coords[i], y = coords[i + 1];
    result.moveTo(x + diameter / 2, y);
    result.arc(x, y, diameter / 2, 0, Math.PI * 2);
  }
  return result;
}

// One path may appear in several snapshots. Bit i means it existed at save i.
export function prepare(data) {
  const [left, top, right, bottom] = data.bounds;
  const outline = new Path2D();
  outline.rect(left, top, right - left, bottom - top);
  return {
    ...data, width: right - left, height: bottom - top, outline,
    holes: shapes([...data.holes, ...data.cutouts]),
    pads: { F: shapes(data.pads.F), B: shapes(data.pads.B) },
    traces: data.traces.map(([mask, layer, net, width, path]) =>
      ({ mask, layer, net, width, path: new Path2D(path) })),
    vias: data.vias.map(([mask, net, size, drill, p]) =>
      ({ mask, net, ring: circles(p, size), hole: circles(p, drill) }))
  };
}

function keys(c, data) {
  c.textAlign = 'center';
  c.textBaseline = 'middle';
  for (const [x, y, width, key] of data.keys) {
    const color = key === 'Esc' ? colors.rows : key === 'Enter' ? colors.columns :
      key.length === 1 ? '#d2deeb' : '#354960';
    c.beginPath();
    c.roundRect(x - width / 2 + 74, y - 875, width - 148, 1750, 170);
    c.fillStyle = color;
    c.fill();
    c.font = '600 ' + (key.length === 1 ? 570 : 397) + 'px Arial, sans-serif';
    c.fillStyle = color === '#354960' ? '#fff' : '#11202d';
    c.fillText(key === 'Backslash' ? '\\' : key, x, y + 26, width - 330);
  }
}

export function fit(canvas, data) {
  return Math.min(canvas.clientWidth * .932 / data.width, canvas.clientHeight * .93 / data.height);
}

export function paint(canvas, data, state, detail = false) {
  const w = canvas.clientWidth, h = canvas.clientHeight;
  if (!w || !h) return;
  const ratio = Math.min(3, Math.max(2, window.devicePixelRatio), 5400 / Math.max(w, h));
  canvas.width = Math.round(w * ratio);
  canvas.height = Math.round(h * ratio);
  const c = canvas.getContext('2d');
  const scale = detail ? Math.min(w / 5400, h / 1760) : fit(canvas, data) * state.zoom;
  const [mx, my] = data.mcu;
  const [x, y] = detail ? [mx, my - 140] : state.center;
  c.scale(ratio, ratio);
  c.translate(w / 2, h / 2);
  c.scale(scale, scale);
  c.translate(-x, -y);
  c.fillStyle = '#172535';
  c.fill(data.outline);
  c.strokeStyle = '#47627d';
  c.lineWidth = 1 / scale;
  c.stroke(data.outline);
  if (!state.stage) {
    keys(c, data);
    return;
  }

  const mask = 1 << (state.stage - 1);
  const layers = state.face === 'both' ? ['F', 'B'] : [state.face];
  for (const layer of layers) {
    c.fillStyle = state.net ? '#314255' : layer === 'F' ? '#49617f' : '#587089';
    c.fill(data.pads[layer]);
  }
  c.lineJoin = c.lineCap = 'round';
  for (const layer of layers) {
    for (const { mask: bits, net, width, layer: face, path } of data.traces) {
      if (!(bits & mask) || face !== layer) continue;
      c.globalAlpha = state.net && net !== state.net ? .09 : 1;
      c.strokeStyle = colors[net];
      c.lineWidth = Math.max(width, (width >= 26 ? 1.55 : 1.06) / scale);
      c.stroke(path);
    }
  }
  for (const { mask: bits, net, ring, hole } of data.vias) {
    if (!(bits & mask)) continue;
    c.globalAlpha = state.net && net !== state.net ? .14 : 1;
    c.fillStyle = colors[net];
    c.fill(ring);
    c.fillStyle = '#09111b';
    c.fill(hole);
  }
  c.globalAlpha = 1;
  c.fillStyle = '#070e17';
  c.fill(data.holes);
  c.strokeStyle = '#324860';
  c.lineWidth = .65 / scale;
  c.stroke(data.holes);
  if (layers.includes(data.mcuFace) && scale > .14) {
    c.font = 'bold 116px monospace';
    c.textAlign = 'center';
    c.fillStyle = '#b3c3d6';
    c.fillText('STM32', mx, my + 39);
  }
}

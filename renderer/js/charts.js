/* Graphiques légers sur canvas (aucune dépendance). */

function prepare(canvas) {
  const dpr = window.devicePixelRatio || 1;
  const rect = canvas.getBoundingClientRect();
  const width = Math.max(120, rect.width || 300);
  const height = Math.max(60, rect.height || 120);
  canvas.width = Math.floor(width * dpr);
  canvas.height = Math.floor(height * dpr);
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, width, height);
  return { ctx, width, height };
}

export function drawLineChart(canvas, options) {
  if (!canvas) return;
  const { ctx, width, height } = prepare(canvas);
  const {
    values = [], labels = [], color = "#55c0dd", unit = "",
    yMin, yMax, thresholds = [], fill = true, decimals = 0,
  } = options;

  const pad = { l: 34, r: 8, t: 8, b: 15 };
  const plotW = width - pad.l - pad.r;
  const plotH = height - pad.t - pad.b;

  if (!values || values.length < 2) {
    ctx.fillStyle = "#4b5a67";
    ctx.font = "10px 'Segoe UI', system-ui, sans-serif";
    ctx.textAlign = "center";
    ctx.fillText("Historique en cours de constitution…", width / 2, height / 2);
    return;
  }

  let lo = yMin ?? Math.min(...values);
  let hi = yMax ?? Math.max(...values);
  if (lo === hi) { lo -= 1; hi += 1; }
  const span = hi - lo;
  lo = yMin ?? lo - span * 0.12;
  hi = yMax ?? hi + span * 0.12;

  const x = (i) => pad.l + (i / (values.length - 1)) * plotW;
  const y = (v) => pad.t + plotH - ((v - lo) / (hi - lo)) * plotH;

  // Grille
  ctx.strokeStyle = "rgba(46,63,78,0.65)";
  ctx.lineWidth = 1;
  for (let i = 0; i <= 3; i += 1) {
    const gy = pad.t + (i / 3) * plotH;
    ctx.beginPath();
    ctx.moveTo(pad.l, gy);
    ctx.lineTo(width - pad.r, gy);
    ctx.stroke();
    const value = hi - (i / 3) * (hi - lo);
    ctx.fillStyle = "#5f7382";
    ctx.font = "8.5px 'Cascadia Mono', Consolas, monospace";
    ctx.textAlign = "right";
    ctx.fillText(`${value.toFixed(decimals)}${unit}`, pad.l - 4, gy + 3);
  }

  // Seuils
  for (const threshold of thresholds) {
    if (threshold.value < lo || threshold.value > hi) continue;
    const ty = y(threshold.value);
    ctx.strokeStyle = threshold.color || "rgba(227,169,62,0.45)";
    ctx.setLineDash([3, 3]);
    ctx.beginPath();
    ctx.moveTo(pad.l, ty);
    ctx.lineTo(width - pad.r, ty);
    ctx.stroke();
    ctx.setLineDash([]);
  }

  // Aire
  if (fill) {
    const grad = ctx.createLinearGradient(0, pad.t, 0, pad.t + plotH);
    grad.addColorStop(0, `${color}44`);
    grad.addColorStop(1, `${color}03`);
    ctx.fillStyle = grad;
    ctx.beginPath();
    ctx.moveTo(x(0), pad.t + plotH);
    values.forEach((v, i) => ctx.lineTo(x(i), y(v)));
    ctx.lineTo(x(values.length - 1), pad.t + plotH);
    ctx.closePath();
    ctx.fill();
  }

  // Courbe
  ctx.strokeStyle = color;
  ctx.lineWidth = 1.6;
  ctx.lineJoin = "round";
  ctx.beginPath();
  values.forEach((v, i) => {
    if (i === 0) ctx.moveTo(x(i), y(v));
    else ctx.lineTo(x(i), y(v));
  });
  ctx.stroke();

  // Point final
  const lastX = x(values.length - 1);
  const lastY = y(values[values.length - 1]);
  ctx.fillStyle = color;
  ctx.beginPath();
  ctx.arc(lastX, lastY, 2.2, 0, Math.PI * 2);
  ctx.fill();

  // Libellés d'axe
  if (labels.length) {
    ctx.fillStyle = "#5f7382";
    ctx.font = "8px 'Cascadia Mono', Consolas, monospace";
    ctx.textAlign = "left";
    ctx.fillText(labels[0], pad.l, height - 4);
    ctx.textAlign = "right";
    ctx.fillText(labels[labels.length - 1], width - pad.r, height - 4);
  }
}

export function drawBars(canvas, options) {
  if (!canvas) return;
  const { ctx, width, height } = prepare(canvas);
  const { values = [], labels = [], color = "#55c0dd" } = options;
  if (!values.length) return;
  const pad = { l: 30, r: 8, t: 8, b: 16 };
  const plotW = width - pad.l - pad.r;
  const plotH = height - pad.t - pad.b;
  const hi = Math.max(...values, 1);
  const bw = plotW / values.length;
  ctx.strokeStyle = "rgba(46,63,78,0.65)";
  for (let i = 0; i <= 2; i += 1) {
    const gy = pad.t + (i / 2) * plotH;
    ctx.beginPath(); ctx.moveTo(pad.l, gy); ctx.lineTo(width - pad.r, gy); ctx.stroke();
  }
  values.forEach((v, i) => {
    const h = (v / hi) * plotH;
    const bx = pad.l + i * bw + bw * 0.18;
    ctx.fillStyle = color;
    ctx.globalAlpha = 0.85;
    ctx.fillRect(bx, pad.t + plotH - h, bw * 0.64, h);
    ctx.globalAlpha = 1;
    if (labels[i]) {
      ctx.fillStyle = "#5f7382";
      ctx.font = "8px 'Cascadia Mono', Consolas, monospace";
      ctx.textAlign = "center";
      ctx.fillText(labels[i], bx + bw * 0.32, height - 4);
    }
  });
}

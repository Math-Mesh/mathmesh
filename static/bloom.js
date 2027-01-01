// Scroll-driven geometry adapted from the supplied MathMesh Cyberbloom V2 study.
// Keep this enhancement independent of workspace navigation and network requests.
(() => {
  'use strict';

  const canvas = document.getElementById('bloom');
  const ctx = canvas.getContext('2d');
  if (!ctx) return;

  const landing = document.getElementById('landing');
  const stage = document.getElementById('backdrop');
  const phase = document.getElementById('phase');
  const meter = document.getElementById('meter');
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const tau = Math.PI * 2;
  const clamp = (x) => Math.min(1, Math.max(0, x));
  function smooth(start, end, value) {
    const t = clamp((value - start) / (end - start));
    return t * t * (3 - 2 * t);
  }
  function color(hue, saturation, lightness, alpha, activation) {
    return `hsla(${hue},${saturation * activation}%,${lightness}%,${alpha})`;
  }

  const layers = [
    { count: 8, length: 232, width: 78, base: 15, offset: 0, z: 0, hue: 174 },
    { count: 7, length: 176, width: 57, base: 13, offset: 0.42, z: 20, hue: 220 },
    { count: 5, length: 111, width: 38, base: 8, offset: 0.8, z: 39, hue: 278 },
  ];
  const petals = layers.flatMap((layer, ring) =>
    Array.from({ length: layer.count }, (_, i) => ({
      ...layer,
      ring,
      i,
      angle: (tau * i) / layer.count + layer.offset,
      delay: 0.025 * i + 0.045 * ring,
      hue: layer.hue + 12 * Math.sin(i * 2.4),
    })),
  );

  function stroke(ink, width) {
    ctx.strokeStyle = ink;
    ctx.lineWidth = width;
    ctx.stroke();
  }
  function segment(a, b) {
    ctx.moveTo(a.x, a.y);
    ctx.lineTo(b.x, b.y);
  }
  function circle(x, y, radius, ink, width, dash = []) {
    ctx.beginPath();
    ctx.arc(x, y, radius, 0, tau);
    ctx.setLineDash(dash);
    stroke(ink, width);
    ctx.setLineDash([]);
  }
  function dot(point, radius, ink) {
    ctx.fillStyle = ink;
    ctx.beginPath();
    ctx.arc(point.x, point.y, radius, 0, tau);
    ctx.fill();
  }
  function polar(radius, angle) {
    return { x: radius * Math.cos(angle), y: radius * Math.sin(angle) };
  }
  function instrument(progress, chroma) {
    for (const radius of [88, 154, 220, 253]) {
      circle(0, 0, radius, '#91a3b429', 0.65, radius === 220 ? [2, 5] : []);
    }
    circle(0, 0, 238, '#91a3b445', 0.65, [1, 7]);
    for (let i = 0; i < 72; i++) {
      const angle = (i * tau) / 72;
      const major = i % 6 === 0;
      ctx.beginPath();
      segment(polar(major ? 244 : 249, angle), polar(253, angle));
      stroke(major ? '#79848e70' : '#67738045', major ? 0.85 : 0.55);
    }
    ctx.beginPath();
    for (let i = 0; i < 8; i++) segment({ x: 0, y: 0 }, polar(253, (i * tau) / 8));
    ctx.setLineDash([3, 8]);
    stroke('#8998a020', 0.7);
    ctx.setLineDash([]);
    ctx.beginPath();
    ctx.arc(0, 0, 253, -tau / 4, -tau / 4 + tau * progress);
    stroke(color(172, 75, 70, 0.7, chroma), 1.3);
    ctx.font = '9px ui-monospace,monospace';
    ctx.fillStyle = '#7b8790';
    ctx.textAlign = 'center';
    ctx.fillText('0°', 0, -263);
    ctx.fillText('180°', 0, 270);
    ctx.fillText('90°', 270, 3);
    ctx.fillText('270°', -270, 3);
  }

  // View the curved petal surfaces through a slightly tilted perspective camera.
  const sin = Math.sin(0.19),
    cos = Math.cos(0.19);
  function project(x, y, z) {
    const depth = y * sin + z * cos;
    const scale = 710 / (710 - depth);
    return { x: x * scale, y: (y * cos - z * sin) * scale, depth };
  }
  const rows = 17,
    cols = 8;
  function surface(petal, progress) {
    const open = smooth(petal.delay * 0.6, 0.75 + petal.delay * 0.55, progress);
    const grid = [];
    for (let i = 0; i <= rows; i++) {
      const t = i / rows;
      const curve = Math.sin(Math.PI * t);
      const shape = curve ** 0.83;
      const radius = petal.base + petal.length * t * (0.17 + 0.83 * open);
      const angle = petal.angle + (1 - open) * 0.25 * t + 0.11 * curve;
      const middle = polar(radius, angle);
      const axis = polar(petal.width * shape * (0.36 + 0.64 * open), angle);
      const lift = petal.z + 10 * curve + 23 * t ** 3 + (1 - open) * petal.length * 0.43 * t;
      const row = [];
      for (let j = 0; j <= cols; j++) {
        const u = (2 * j) / cols - 1;
        row.push(project(middle.x - axis.y * u, middle.y + axis.x * u, lift + 18 * u * u * shape));
      }
      grid.push(row);
    }
    return { petal, grid, depth: grid[10][4].depth };
  }
  function drawPetal({ petal, grid }, progress, opening) {
    const { hue, delay } = petal;
    const activation = smooth(0.34 + delay * 0.5, 0.94 + delay * 0.12, progress);
    const alpha = 0.48 + 0.23 * opening;
    // Batch each kind of line across a whole petal instead of stroking every triangle.
    ctx.beginPath();
    for (const row of grid) ctx.lineTo(row[0].x, row[0].y);
    for (let i = rows; i >= 0; i--) ctx.lineTo(grid[i][cols].x, grid[i][cols].y);
    ctx.closePath();
    ctx.fillStyle = color(hue, 82, 46, 0.025 + 0.045 * activation, activation);
    ctx.fill();
    stroke(color(hue, 85, 79, 0.8, activation), 1.1);

    ctx.beginPath();
    for (let i = 0; i < rows; i++) {
      for (let j = 0; j < cols; j++) {
        segment(grid[i][j], grid[i][j + 1]);
        if (j !== 4 && j !== 0) segment(grid[i][j], grid[i + 1][j]);
      }
    }
    stroke(color(hue, 70, 70, alpha * 0.54, activation), 0.55);
    ctx.beginPath();
    for (let i = 0; i < rows; i++) {
      for (let j = 0; j < cols; j++) {
        const turn = (i + j) % 2;
        segment(grid[i][j + turn], grid[i + 1][j + 1 - turn]);
      }
    }
    stroke(color(hue, 60, 68, alpha * 0.31, activation), 0.5);
    ctx.beginPath();
    for (const row of grid) ctx.lineTo(row[4].x, row[4].y);
    stroke(color(hue, 72, 69, alpha, activation), 1.05);
    for (let i = 3; i < rows; i += 3) {
      const t = i / rows;
      const ink = color(hue, 85, 83, 0.77, activation * smooth(t * 0.36, 0.55 + t * 0.4, progress));
      for (const j of [1, 4, 7]) dot(grid[i][j], j === 4 ? 1.5 : 0.85, ink);
    }
    if (petal.i % 2 === 0) {
      const trace = [grid[4][4], grid[6][4], grid[7][6], grid[11][6], grid[13][5]];
      ctx.beginPath();
      for (const p of trace) ctx.lineTo(p.x, p.y);
      stroke(color(hue, 100, 77, 0.32 + 0.55 * activation, activation), 1.25);
      for (const p of [trace[0], trace[4]])
        circle(p.x, p.y, 2.3, color(hue, 100, 83, 0.85, activation), 0.9);
    }
  }
  // Golden-angle seed head. Neighbours 13 and 21 steps apart form the two spirals.
  const seeds = Array.from({ length: 100 }, (_, i) => {
    const radius = 3.7 * Math.sqrt(i);
    const point = polar(radius, i * Math.PI * (3 - Math.sqrt(5)));
    return project(point.x, point.y, 47 + 8 * (1 - radius / 37));
  });
  function drawCore(chroma, opening) {
    const center = project(0, 0, 47);
    const glow = ctx.createRadialGradient(0, center.y, 0, 0, center.y, 65);
    glow.addColorStop(0, color(45, 90, 67, 0.24 * chroma, chroma));
    glow.addColorStop(1, 'transparent');
    ctx.fillStyle = glow;
    ctx.fillRect(-65, center.y - 65, 130, 130);
    ctx.beginPath();
    seeds.forEach((seed, i) => {
      for (const step of [13, 21]) if (seeds[i + step]) segment(seed, seeds[i + step]);
    });
    stroke(color(47, 90, 73, 0.28, 0.9 * chroma), 0.55);
    const ink = color(45, 95, 80, 0.83, chroma);
    seeds.forEach((seed, i) => dot(seed, i % 5 === 0 ? 1.7 : 1.05, ink));
    for (let i = 0; i < 12; i++) {
      const a = polar(13, (i * tau) / 12);
      const b = polar(20 + 31 * opening, (i * tau) / 12);
      const end = project(b.x, b.y, 65);
      ctx.beginPath();
      segment(project(a.x, a.y, 46), end);
      stroke(color(43, 84, 76, 0.6, chroma), 0.75);
      circle(end.x, end.y, 2.1, color(45, 94, 84, 0.9, chroma), 1);
    }
  }
  function draw(progress) {
    const size = canvas.width;
    ctx.setTransform(size / 575, 0, 0, size / 575, size / 2, size / 2);
    ctx.clearRect(-288, -288, 576, 576);
    const opening = smooth(0, 0.82, progress);
    const chroma = smooth(0.32, 0.94, progress);
    instrument(progress, chroma);
    const surfaces = petals.map((petal) => surface(petal, progress));
    surfaces.sort((a, b) => a.petal.ring - b.petal.ring || a.depth - b.depth);
    for (const mesh of surfaces) drawPetal(mesh, progress, opening);
    drawCore(chroma, opening);
  }

  let pending = false,
    lastProgress;
  function update() {
    pending = false;
    if (landing.hidden) return;
    const ratio = Math.min(window.devicePixelRatio || 1, innerWidth < 600 ? 1.25 : 1.75);
    const size = Math.round(stage.getBoundingClientRect().width * ratio);
    if (!size) return;
    if (canvas.width !== size || canvas.height !== size) {
      canvas.width = canvas.height = size;
      lastProgress = undefined;
    }
    const raw = clamp(scrollY / Math.max(1, document.documentElement.scrollHeight - innerHeight));
    const progress = reduced.matches
      ? innerWidth <= 650
        ? 0.18
        : 0.58
      : 0.18 + 0.82 * smooth(0, 0.87, raw);
    if (progress !== lastProgress) draw(progress);
    lastProgress = progress;
    const label = raw < 0.12 ? '01 / Seed' : raw < 0.55 ? '02 / Growth' : '03 / Emergence';
    if (phase.textContent !== label) phase.textContent = label;
    meter.value = raw * 100;
  }
  function request() {
    if (pending || landing.hidden) return;
    pending = true;
    requestAnimationFrame(update);
  }
  addEventListener('scroll', request, { passive: true });
  addEventListener('resize', request);
  reduced.addEventListener('change', request);
  new ResizeObserver(request).observe(landing);
  request();
})();

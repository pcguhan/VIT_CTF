import { useEffect, useRef } from 'react';

const divisions = 19;
const peak = { u: 2 * 8 / divisions - 1, v: 2 * 7 / divisions - 1 };

function elevation(u, v) {
  // A narrow central summit and two lower ridges taper into the level perimeter.
  const du = u - peak.u;
  const dv = v - peak.v;
  const summit = Math.max(0, 1 - Math.hypot(du * 1.13, dv * 1.42));
  const ridge = Math.max(0, 1 - Math.abs(u + .45 * v + .16) * 2.1);
  const edge = Math.max(0, (1 - u ** 4) * (1 - v ** 4));
  return edge * (110 * summit ** 1.6 + ridge * 20 + 4 * Math.sin(8 * u + 3 * v) * Math.cos(6 * v));
}

function project(u, v, h = elevation(u, v)) {
  return [278 + 125 * (u - v), 263 + 46 * (u + v) - h];
}

function draw(canvas) {
  const width = canvas.clientWidth;
  if (!width) return;
  const scale = width / 560 * Math.min(window.devicePixelRatio || 1, 2);
  canvas.width = Math.round(560 * scale);
  canvas.height = Math.round(388 * scale);
  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  ctx.setTransform(scale, 0, 0, scale, 0, 0);
  const styles = getComputedStyle(canvas);
  const color = token => styles.getPropertyValue(token).trim();
  const ink = color('--ca-primary');
  const surface = color('--ca-surface');
  const text = color('--ca-text');
  const shade = n => 'color-mix(in srgb, ' + ink + ' ' + n + '%, ' + surface + ')';

  function shape(points, fill, stroke, weight = 1) {
    ctx.beginPath();
    ctx.moveTo(...points[0]);
    for (const point of points.slice(1)) ctx.lineTo(...point);
    if (fill) {
      ctx.closePath();
      ctx.fillStyle = fill;
      ctx.fill();
    }
    if (stroke) {
      ctx.strokeStyle = stroke;
      ctx.lineWidth = weight;
      ctx.stroke();
    }
  }

  // Draw the exposed sides and strata of the terrain block.
  const left = project(-1, 1, 0);
  const front = project(1, 1, 0);
  const right = project(1, -1, 0);
  const lower = ([x, y], n) => [x, y + n];
  for (const [a, b, tint] of [[left, front, 9], [front, right, 4]]) {
    shape([a, b, lower(b, 14), lower(a, 14)], shade(tint), shade(53), .9);
    shape([lower(a, 7), lower(b, 7)], null, shade(30), .9);
  }

  const samples = Array.from({ length: divisions + 1 }, (_, i) =>
    Array.from({ length: divisions + 1 }, (_, j) => {
      const u = 2 * i / divisions - 1;
      const v = 2 * j / divisions - 1;
      const h = elevation(u, v);
      return { point: project(u, v, h), h };
    })
  );
  for (let i = 0; i < divisions; i++) {
    for (let j = 0; j < divisions; j++) {
      const a = samples[i][j], b = samples[i + 1][j];
      const c = samples[i + 1][j + 1], d = samples[i][j + 1];
      const light = Math.round(Math.max(3, Math.min(48, 9 + (b.h - d.h) * 1.5 + a.h * .13)));
      const line = shade(Math.min(76, light + 26));
      shape([a.point, b.point, c.point, d.point], shade(light), line, .85);
      if (a.h > 15) shape([a.point, c.point], null, line, .55);
    }
  }

  // A radio beacon marks the summit.
  const [x, y] = project(peak.u, peak.v);
  const top = y - 48;
  shape([[x - 6, y + 1], [x, top], [x + 6, y + 1]], shade(54), text, 1.4);
  for (const radius of [11, 21, 32]) {
    for (const angle of [0, Math.PI]) {
      ctx.beginPath();
      ctx.arc(x, top, radius, angle - .76, angle + .76);
      ctx.strokeStyle = ink;
      ctx.lineWidth = 1.6;
      ctx.stroke();
    }
  }
  ctx.beginPath();
  ctx.arc(x, top, 3.5, 0, Math.PI * 2);
  ctx.fillStyle = text;
  ctx.fill();
}

export default function Summit() {
  const ref = useRef(null);
  useEffect(() => {
    const canvas = ref.current;
    const paint = () => draw(canvas);
    const size = new ResizeObserver(paint);
    const palette = new MutationObserver(paint);
    size.observe(canvas);
    palette.observe(document.documentElement, { attributes: true, attributeFilter: ['data-mode', 'data-palette'] });
    return () => { size.disconnect(); palette.disconnect(); };
  }, []);
  return <canvas ref={ref} className="landing-summit" width={560} height={388} aria-hidden="true" />;
}

import { useEffect, useRef } from 'react';

import { labFormats } from './labFormats';

// Keep the terrain and its interactive HTML markers in the same coordinate system.
export function SignalField({ selected, paused }) {
  const ref = useRef(null);
  const clock = useRef(0);
  useEffect(() => {
    const canvas = ref.current;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    let frame, width, height, previous = 0;
    let contours, route, peaks, ink, terrainInk;
    const scene = canvas.parentElement;
    const probe = { x: 0, y: 0, targetX: 0, targetY: 0, strength: 0, inside: false };
    const echoes = [];
    function track(event) {
      if (paused || event.pointerType === 'touch') return;
      const bounds = canvas.getBoundingClientRect();
      probe.targetX = event.clientX - bounds.left;
      probe.targetY = event.clientY - bounds.top;
      if (!probe.inside && probe.strength < .01) {
        probe.x = probe.targetX;
        probe.y = probe.targetY;
      }
      probe.inside = true;
    }
    function release() { probe.inside = false; }
    function ping(event) {
      if (paused || event.button !== 0 || event.pointerType === 'touch') return;
      track(event);
      echoes.push({ x: probe.targetX, y: probe.targetY, start: clock.current });
      if (echoes.length > 4) echoes.shift();
    }
    function resize() {
      const bounds = canvas.getBoundingClientRect();
      width = bounds.width;
      height = bounds.height;
      if (!width || !height) return;
      const ratio = Math.min(devicePixelRatio || 1, 2);
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      const style = getComputedStyle(canvas);
      ink = style.getPropertyValue('--ca-link').trim();
      terrainInk = style.getPropertyValue('--atlas-contour').trim();
      peaks = labFormats.map(({ id }) => {
        const pin = scene.querySelector('.atlas-' + id + ' .atlas-pin').getBoundingClientRect();
        return { x: pin.left + pin.width / 2 - bounds.left, y: pin.top + pin.height / 2 - bounds.top };
      });
      // Continue the terrain behind the introduction as well as the lab markers.
      peaks.push({ x: width * .12, y: height * .52 });
      contours = peaks.map(({ x, y }, station) => Array.from({ length: 49 }, (_, level) => {
        const path = new Path2D();
        const points = new Float32Array(161 * 2);
        const radius = (.023 + level * .018) * Math.max(width * .65, height * .9);
        for (let step = 0; step <= 160; step++) {
          const a = step / 160 * 2 * Math.PI;
          const twist = a + level * .018 + station;
          const relief = 1 + .14 * Math.sin(twist * 3) + .095 * Math.cos(2 * twist + 1) + .045 * Math.sin(7 * a + level * .09);
          const px = x + radius * relief * (1.33 * Math.cos(a) + .46 * Math.sin(a));
          const py = y + radius * relief * .74 * Math.sin(a);
          points[step * 2] = px;
          points[step * 2 + 1] = py;
          if (step) path.lineTo(px, py);
          else path.moveTo(px, py);
        }
        path.closePath();
        return { path, points };
      }));
      const [a, b] = peaks;
      route = new Path2D();
      route.moveTo(a.x, a.y);
      route.bezierCurveTo(a.x, b.y, b.x, a.y, b.x, b.y);
      restart();
    }
    // Displace only vertices inside the survey lens. Outside it the
    // cached contours retain their original shape and station alignment.
    function strokeContour({ path, points }, radius) {
      if (probe.strength < .01) {
        ctx.stroke(path);
        return;
      }
      ctx.beginPath();
      for (let i = 0; i < points.length; i += 2) {
        let x = points[i], y = points[i + 1];
        const dx = x - probe.x, dy = y - probe.y;
        const weight = Math.max(0, 1 - (dx * dx + dy * dy) / (radius * radius));
        const bend = weight * weight * probe.strength;
        x += (dx * .85 - dy * .32) * bend;
        y += (dy * .85 + dx * .32) * bend;
        if (i) ctx.lineTo(x, y);
        else ctx.moveTo(x, y);
      }
      ctx.closePath();
      ctx.stroke();
    }
    function paint(now) {
      if (document.hidden || !contours) return;
      if (!previous || now - previous >= 32 || paused) {
        if (previous && !paused) clock.current += Math.min(now - previous, 80);
        previous = now;
        ctx.clearRect(0, 0, width, height);
        ctx.strokeStyle = ink;
        const active = selected === 'web' ? 0 : 1;
        const radius = Math.min(205, width * .34);
        probe.x += (probe.targetX - probe.x) * .42;
        probe.y += (probe.targetY - probe.y) * .42;
        probe.strength += ((probe.inside ? 1 : 0) - probe.strength) * .24;
        if (probe.strength > .01) {
          scene.style.setProperty('--probe-x', probe.x + 'px');
          scene.style.setProperty('--probe-y', probe.y + 'px');
        }
        scene.style.setProperty('--probe-strength', probe.strength.toFixed(3));
        contours.forEach((paths, station) => {
          const peak = peaks[station];
          const distance = Math.hypot(peak.x - probe.x, peak.y - probe.y);
          const proximity = Math.max(0, 1 - distance / (radius * 1.35)) * probe.strength;
          if (proximity > .015) {
            // A bearing arc wraps around the marker on the approaching side.
            const bearing = Math.atan2(probe.y - peak.y, probe.x - peak.x);
            ctx.globalAlpha = proximity;
            ctx.lineWidth = 2;
            ctx.beginPath();
            ctx.arc(peak.x, peak.y, 35 + (1 - proximity) * 20, bearing - 1.1, bearing + 1.1);
            ctx.stroke();
          }
          ctx.strokeStyle = terrainInk;
          paths.forEach((contour, i) => {
            const crest = (1 + Math.cos(i * .23 - clock.current * .00075)) / 2;
            ctx.globalAlpha = (.13 + crest ** 4 * .48) * (station === active ? 1 : .42 + .58 * proximity) * (1 - i / 66);
            ctx.lineWidth = i % 5 === 0 ? 1.65 : .8;
            strokeContour(contour, radius);
          });
        });
        ctx.strokeStyle = ink;
        ctx.globalAlpha = .65;
        ctx.setLineDash([2, 8]);
        ctx.lineDashOffset = clock.current * .018 * (active ? -1 : 1);
        ctx.lineWidth = 2;
        ctx.stroke(route);
        ctx.setLineDash([]);
        for (let i = echoes.length - 1; i >= 0; i--) {
          const echo = echoes[i];
          const age = (clock.current - echo.start) / 950;
          if (age >= 1) {
            echoes.splice(i, 1);
            continue;
          }
          ctx.beginPath();
          ctx.globalAlpha = (1 - age) ** 2 * .75;
          ctx.lineWidth = 1.5;
          ctx.arc(echo.x, echo.y, 8 + age * radius, 0, 2 * Math.PI);
          ctx.stroke();
        }
        ctx.globalAlpha = 1;
      }
      if (!paused) frame = requestAnimationFrame(paint);
    }
    function restart() {
      cancelAnimationFrame(frame);
      previous = 0;
      paint(performance.now());
    }
    const observer = new ResizeObserver(resize);
    const theme = new MutationObserver(resize);
    observer.observe(canvas);
    theme.observe(document.documentElement, { attributes: true, attributeFilter: ['data-mode', 'data-palette'] });
    document.addEventListener('visibilitychange', restart);
    scene.addEventListener('pointermove', track);
    scene.addEventListener('pointerleave', release);
    scene.addEventListener('pointercancel', release);
    scene.addEventListener('pointerdown', ping);
    resize();
    return () => {
      cancelAnimationFrame(frame);
      scene.removeEventListener('pointermove', track);
      scene.removeEventListener('pointerleave', release);
      scene.removeEventListener('pointercancel', release);
      scene.removeEventListener('pointerdown', ping);
      scene.style.removeProperty('--probe-strength');
      observer.disconnect();
      theme.disconnect();
      document.removeEventListener('visibilitychange', restart);
    };
  }, [selected, paused]);
  return <canvas ref={ref} className="landing-signal-field" aria-hidden="true" />;
}

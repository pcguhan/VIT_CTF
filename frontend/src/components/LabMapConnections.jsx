import { useLayoutEffect, useState } from 'react';

export default function LabMapConnections({ containerRef, environment, selectedType, expanded, topicsKey }) {
  const [drawing, setDrawing] = useState({ width: 1, height: 1, paths: [] });

  useLayoutEffect(() => {
    const host = containerRef.current;
    if (!host) return;
    let frame;
    let disposed = false;

    function measure() {
      if (disposed) return;
      const bounds = host.getBoundingClientRect();
      const rect = element => {
        if (!element?.getClientRects().length) return null;
        const box = element.getBoundingClientRect();
        return { left: box.left - bounds.left, right: box.right - bounds.left,
          top: box.top - bounds.top, bottom: box.bottom - bounds.top,
          x: box.left + box.width / 2 - bounds.left };
      };
      const paths = [];
      const add = (key, d, active = false) => paths.push({ key, d, active });
      const hub = rect(host.querySelector('[data-map-node="directory"]'));
      const modes = ['web', 'local'].map(id => ({ id, box: rect(host.querySelector(`[data-map-node="${id}"]`)) }));
      if (hub && modes.every(mode => mode.box)) {
        const fork = (hub.bottom + Math.min(...modes.map(mode => mode.box.top))) / 2;
        for (const { id, box } of modes) {
          add(`directory-${id}`, `M ${hub.x} ${hub.bottom} V ${fork} H ${box.x} V ${box.top}`, environment === id);
        }
      }

      const topics = [...host.querySelectorAll('[data-map-topic]')]
        .map(element => ({ key: element.dataset.mapTopic, box: rect(element) }))
        .filter(topic => topic.box);
      const topicArea = rect(host.querySelector('.lab-map-topics'));
      const web = modes.find(mode => mode.id === 'web')?.box;
      if (environment === 'web' && web && topics.length && topicArea) {
        const rows = [];
        for (const topic of topics) {
          let row = rows.find(candidate => Math.abs(candidate.top - topic.box.top) < 1);
          if (!row) { row = { top: topic.box.top, topics: [] }; rows.push(row); }
          row.topics.push(topic);
        }
        rows.sort((a, b) => a.top - b.top);
        const rail = topicArea.left - 12;
        const feed = web.bottom + Math.min(16, (rows[0].top - web.bottom) / 2);
        const lastFork = rows[rows.length - 1].top - 10;
        add('web-topic-spine', `M ${web.x} ${web.bottom} V ${feed} H ${rail} V ${lastFork}`, true);
        rows.forEach((row, index) => {
          const fork = row.top - 10;
          add(`topic-row-${index}`, `M ${rail} ${fork} H ${Math.max(...row.topics.map(topic => topic.box.x))}`, true);
          for (const topic of row.topics) {
            add(`topic-${topic.key}`, `M ${topic.box.x} ${fork} V ${topic.box.top}`, true);
          }
        });
      }

      const target = expanded ? rect(host.querySelector('#lab-map-results')) : null;
      const source = environment === 'web'
        ? topics.find(topic => topic.key === selectedType)?.box ?? web
        : environment === 'local' ? modes.find(mode => mode.id === 'local')?.box : null;
      if (source && target) {
        const entry = target.top - 12;
        if (environment === 'web' && topics.length && topicArea) {
          const exit = source.bottom + 10;
          const rail = topicArea.right + 12;
          add('selected-panel', `M ${source.x} ${source.bottom} V ${exit} H ${rail} V ${entry} H ${target.x} V ${target.top}`, true);
        } else {
          const fork = (source.bottom + target.top) / 2;
          add('selected-panel', `M ${source.x} ${source.bottom} V ${fork} H ${target.x} V ${target.top}`, true);
        }
      }
      const next = { width: Math.max(1, bounds.width), height: Math.max(1, bounds.height), paths };
      setDrawing(previous => JSON.stringify(previous) === JSON.stringify(next) ? previous : next);
    }

    function schedule() { cancelAnimationFrame(frame); frame = requestAnimationFrame(measure); }
    const observer = new ResizeObserver(schedule);
    observer.observe(host);
    host.querySelectorAll('[data-map-node], [data-map-topic], #lab-map-results').forEach(node => observer.observe(node));
    document.fonts?.ready.then(schedule);
    schedule();
    return () => { disposed = true; cancelAnimationFrame(frame); observer.disconnect(); };
  }, [containerRef, environment, selectedType, expanded, topicsKey]);

  return <svg className="lab-map-connectors" viewBox={`0 0 ${drawing.width} ${drawing.height}`}
    preserveAspectRatio="none" aria-hidden="true" focusable="false">
    {drawing.paths.map(path => <path key={path.key} data-map-edge={path.key} d={path.d}
      data-active={path.active || undefined} vectorEffect="non-scaling-stroke" />)}
  </svg>;
}

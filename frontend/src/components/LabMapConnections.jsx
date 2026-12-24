import { useLayoutEffect, useState } from 'react';

export default function LabMapConnections({ containerRef, environment, selectedType, expanded, topicsKey }) {
  const [drawing, setDrawing] = useState({ width: 1, height: 1, paths: [], dots: [] });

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
        return {
          left: box.left - bounds.left,
          right: box.right - bounds.left,
          width: box.width,
          top: box.top - bounds.top,
          bottom: box.bottom - bounds.top,
          x: box.left + box.width / 2 - bounds.left,
        };
      };
      const paths = [];
      const dots = [];
      const add = (key, d, active = false) => paths.push({ key, d, active });
      const dot = (key, x, y, active = false) => dots.push({ key, x, y, active });

      const hub = rect(host.querySelector('[data-map-node="directory"]'));
      const modes = ['web', 'local'].map(id => ({
        id,
        box: rect(host.querySelector(`[data-map-node="${id}"]`)),
      }));

      if (hub && modes.every(mode => mode.box)) {
        const busY = hub.bottom + Math.max(10, (Math.min(...modes.map(mode => mode.box.top)) - hub.bottom) * 0.42);
        modes.forEach(({ id, box }) => {
          const active = environment === id;
          const portX = box.x;
          add(`directory-${id}`, `M ${hub.x} ${hub.bottom} V ${busY} H ${portX} V ${box.top}`, active);
          dot(`${id}-socket`, portX, box.top, active);
        });
        dot('directory-root', hub.x, hub.bottom, true);
      }

      const web = modes.find(mode => mode.id === 'web')?.box;
      const topics = [...host.querySelectorAll('[data-map-topic]')]
        .map(element => ({ key: element.dataset.mapTopic, box: rect(element) }))
        .filter(topic => topic.box);

      if (environment === 'web' && web && topics.length) {
        const topicArea = rect(host.querySelector('.lab-map-topics'));
        if (topicArea) {
          const rowMap = [];
          topics.forEach(topic => {
            let row = rowMap.find(candidate => Math.abs(candidate.top - topic.box.top) < 2);
            if (!row) {
              row = { top: topic.box.top, bottom: topic.box.bottom, topics: [] };
              rowMap.push(row);
            }
            row.bottom = Math.max(row.bottom, topic.box.bottom);
            row.topics.push(topic);
          });
          rowMap.sort((a, b) => a.top - b.top);

          const spineX = topicArea.x;
          const firstRowBusY = web.bottom + Math.max(12, (rowMap[0].top - web.bottom) * 0.38);

          rowMap.forEach((row, rowIndex) => {
            const previousRow = rowMap[rowIndex - 1];
            const rowGapY = previousRow
              ? previousRow.bottom + (row.top - previousRow.bottom) * 0.5
              : firstRowBusY;
            // The desktop spine runs in the centre gutter; a single-column
            // layout uses an outside rail so paths never cross topic cards.
            const singleColumn = rowMap[0].topics.length === 1;
            const routeX = singleColumn ? topicArea.left - 12 : spineX;

            row.topics.forEach(({ key, box }) => {
              const active = selectedType === key;
              const route = rowIndex === 0
                ? `M ${web.x} ${web.bottom} V ${firstRowBusY} H ${box.x} V ${box.top}`
                : `M ${web.x} ${web.bottom} V ${firstRowBusY} H ${routeX} V ${rowGapY} H ${box.x} V ${box.top}`;
              add(`topic-${key}`, route, active);
              dot(`topic-${key}-socket`, box.x, box.top, active);
            });
          });
        }
      }

      const target = expanded ? rect(host.querySelector('#lab-map-results')) : null;
      const source = environment === 'web'
        ? topics.find(topic => topic.key === selectedType)?.box ?? null
        : environment === 'local'
          ? modes.find(mode => mode.id === 'local')?.box
          : null;

      if (source && target) {
        const topicArea = rect(host.querySelector('.lab-map-topics'));
        const targetX = target.x;
        const map = rect(host.querySelector('.lab-map'));
        const gapY = map ? map.bottom + (target.top - map.bottom) * 0.5 : target.top - 12;
        if (environment === 'local') {
          add('selected-panel', `M ${source.x} ${source.bottom} V ${gapY} H ${targetX} V ${target.top}`, true);
          dot('selected-panel-source', source.x, source.bottom, true);
        } else {
          const leftCard = source.x < (topicArea?.x ?? target.x);
          const outerX = leftCard
            ? (topicArea?.left ?? target.left) - 12
            : (topicArea?.right ?? target.right) + 12;
          const portX = leftCard ? source.left : source.right;
          const portY = (source.top + source.bottom) / 2;
          add('selected-panel', `M ${portX} ${portY} H ${outerX} V ${gapY} H ${targetX} V ${target.top}`, true);
          dot('selected-panel-source', portX, portY, true);
        }
        dot('selected-panel-socket', targetX, target.top, true);
      }

      const next = { width: Math.max(1, bounds.width), height: Math.max(1, bounds.height), paths, dots };
      setDrawing(previous => JSON.stringify(previous) === JSON.stringify(next) ? previous : next);
    }

    function schedule() {
      if (disposed) return;
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(measure);
    }

    const observer = new ResizeObserver(schedule);
    observer.observe(host);
    host.querySelectorAll('[data-map-node], [data-map-topic], #lab-map-results').forEach(node => observer.observe(node));
    document.fonts?.ready.then(schedule);
    schedule();

    return () => {
      disposed = true;
      cancelAnimationFrame(frame);
      observer.disconnect();
    };
  }, [containerRef, environment, selectedType, expanded, topicsKey]);

  return <svg className="lab-map-connectors" viewBox={`0 0 ${drawing.width} ${drawing.height}`}
    preserveAspectRatio="none" aria-hidden="true" focusable="false">
    {drawing.paths.map(path => <path key={path.key} d={path.d}
      data-active={path.active || undefined} vectorEffect="non-scaling-stroke" />)}
    {drawing.dots.map(socket => <circle key={socket.key} cx={socket.x} cy={socket.y} r={socket.active ? 3.5 : 2.5}
      data-active={socket.active || undefined} vectorEffect="non-scaling-stroke" />)}
  </svg>;
}

import { ArrowDown, Globe, Monitor } from 'lucide-react';
import './LabMetroMap.css';

export default function LabMetroMap({ tree, matchingIds, environment, selectedType, onEnvironmentChange, onTypeChange }) {
  const modes = [
    { id: 'web', name: tree.labels?.web || 'Web labs', items: tree.web, Icon: Globe },
    { id: 'local', name: tree.labels?.local || 'Local labs', items: tree.local, Icon: Monitor },
  ];

  return <section className="lab-map" aria-label="Lab directory">
    <div className="lab-map-hub" data-map-node="directory">Lab directory</div>
    <div className="lab-map-modes" role="group" aria-label="Lab environment">
      {modes.map(({ id, name, items, Icon }) => {
        const matching = items.filter(lab => matchingIds.has(lab.id)).length;
        const solved = items.filter(lab => lab.solved).length;
        return <div className="lab-map-mode-track" key={id}>
          <button type="button" className="lab-map-mode" data-map-node={id} aria-label={name}
            aria-pressed={environment === id} aria-expanded={environment === id}
            aria-controls={id === 'web' ? 'lab-map-types' : 'lab-map-results'}
            onClick={() => onEnvironmentChange(id)}>
            <span className="lab-map-station" aria-hidden="true"><Icon size={19} /></span>
            <span className="lab-map-mode-body">
              <strong>{name}</strong>
              <span className="lab-map-mode-meta">{matching} {matching === 1 ? 'lab' : 'labs'} <span aria-hidden="true">/</span> {solved} solved</span>
            </span>
            <span className="lab-map-mode-direction" aria-hidden="true"><ArrowDown size={18} /></span>
          </button>
        </div>;
      })}
    </div>

    <div className="lab-map-web-line" id="lab-map-types" hidden={environment !== 'web'}>
      <div className="lab-map-topics" role="group" aria-label="Web lab types">
        {tree.types.map(type => {
          const matching = type.items.filter(lab => matchingIds.has(lab.id)).length;
          const solved = type.items.filter(lab => lab.solved).length;
          const active = selectedType === type.key;
          return <div className="lab-map-topic-track" key={type.key}>
            <button className="lab-map-topic" type="button" data-map-topic={type.key} aria-label={type.name}
            aria-pressed={active} aria-expanded={active} aria-controls="lab-map-results"
            onClick={() => onTypeChange(active ? null : type.key)}>
              <span className="lab-map-topic-station" aria-hidden="true" />
              <span className="lab-map-topic-info"><strong>{type.name}</strong><span>{matching} {matching === 1 ? 'lab' : 'labs'} · {solved} solved</span></span>
              <span className="lab-map-topic-action" aria-hidden="true"><ArrowDown size={16} /></span>
            </button>
          </div>;
        })}
      </div>
      {tree.types.length === 0 && <p className="lab-map-empty-types">No {tree.labels?.web || 'Web labs'} have been published yet.</p>}
    </div>
  </section>;
}

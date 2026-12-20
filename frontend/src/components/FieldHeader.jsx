import './FieldHeader.css';

export default function FieldHeader({ index, label, title, children, actions, className = '' }) {
  return (
    <header className={`field-header ${className}`}>
      <div className="field-header-copy">
        {label && <p className="field-label"><span aria-hidden="true">{index} /</span> {label}</p>}
        <h1>{title}</h1>
        {children && <div className="field-header-description">{children}</div>}
      </div>
      {actions && <div className="field-header-actions">{actions}</div>}
    </header>
  );
}

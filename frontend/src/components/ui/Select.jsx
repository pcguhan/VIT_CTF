export function Select({ label, hideLabel = false, className = '', children, ...props }) {
  return (
    <label className={`ca-select-label ${className}`.trim()}>
      <span className={hideLabel ? 'sr-only' : undefined}>{label}</span>
      <select aria-label={label} {...props} className="ca-control ca-select">{children}</select>
    </label>
  );
}

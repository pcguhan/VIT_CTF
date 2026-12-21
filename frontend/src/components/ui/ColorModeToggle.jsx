import { useId } from 'react';
import { Monitor, Moon, Sun } from 'lucide-react';
import { useColorMode } from '../../lib/colorMode';
import { Button } from './Button';

const options = [
  { value: 'system', label: 'System', icon: Monitor },
  { value: 'light', label: 'Light', icon: Sun },
  { value: 'dark', label: 'Dark', icon: Moon },
];

export function ColorModeToggle({ compact = false }) {
  const name = useId();
  const { preference, mode, setPreference } = useColorMode();

  if (compact) {
    const next = mode === 'dark' ? 'light' : 'dark';
    const Icon = mode === 'dark' ? Sun : Moon;
    const text = `Switch to ${next} mode`;

    return (
      <Button className="ca-mode-switch" variant="icon" title={text} aria-label={text} onClick={(event) => setPreference(next, event.currentTarget)}>
        <Icon size={16} aria-hidden="true" />
      </Button>
    );
  }

  return (
    <fieldset className="ca-mode-toggle" role="radiogroup" aria-labelledby={`${name}-legend`}>
      <legend id={`${name}-legend`} className="sr-only">Color mode</legend>
      {options.map(({ value, label, icon: Icon }) => (
        <label key={value} className="ca-mode-option">
          <input
            className="sr-only"
            type="radio"
            name={name}
            value={value}
            checked={preference === value}
            onChange={(event) => setPreference(value, event.currentTarget.closest('label'))}
          />
          <span><Icon size={16} aria-hidden="true" />{label}</span>
        </label>
      ))}
    </fieldset>
  );
}

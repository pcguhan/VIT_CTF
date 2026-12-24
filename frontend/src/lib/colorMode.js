import { useSyncExternalStore } from 'react';
import { flushSync } from 'react-dom';

const storageKey = 'ca-mode';
const systemColorScheme = window.matchMedia('(prefers-color-scheme: dark)');
const listeners = new Set();
let activeTransition;

function normalizePreference(value) {
  return value === 'light' || value === 'dark' ? value : 'system';
}

function readPreference() {
  try {
    return normalizePreference(window.localStorage.getItem(storageKey) ?? 'light');
  } catch {
    return 'light';
  }
}

function resolveMode(preference) {
  if (preference !== 'system') return preference;
  return systemColorScheme.matches ? 'dark' : 'light';
}

const initialPreference = readPreference();
let snapshot = { preference: initialPreference, mode: resolveMode(initialPreference) };

function applyPreference(preference) {
  const mode = resolveMode(preference);
  const root = document.documentElement;
  root.dataset.mode = mode;
  root.style.colorScheme = mode;

  if (snapshot.preference === preference && snapshot.mode === mode) return;
  snapshot = { preference, mode };
  listeners.forEach((listener) => listener());
}

function onSystemChange() {
  if (snapshot.preference === 'system') applyPreference('system');
}

function subscribe(listener) {
  listeners.add(listener);
  if (listeners.size === 1) {
    systemColorScheme.addEventListener('change', onSystemChange);
    applyPreference(snapshot.preference);
  }

  return () => {
    listeners.delete(listener);
    if (listeners.size === 0) {
      systemColorScheme.removeEventListener('change', onSystemChange);
    }
  };
}

function getSnapshot() {
  return snapshot;
}

function setPreference(preference, control) {
  const next = normalizePreference(preference);
  try {
    window.localStorage.setItem(storageKey, next);
  } catch {
    // The preference still applies in memory when storage is unavailable.
  }
  activeTransition?.skipTransition();
  if (
    resolveMode(next) === snapshot.mode ||
    !document.startViewTransition ||
    window.matchMedia('(prefers-reduced-motion: reduce)').matches
  ) {
    applyPreference(next);
    return;
  }

  const root = document.documentElement;
  const bounds = control?.getBoundingClientRect();
  const x = bounds ? bounds.left + bounds.width / 2 : window.innerWidth / 2;
  const y = bounds ? bounds.top + bounds.height / 2 : window.innerHeight / 2;
  const radius = Math.hypot(
    Math.max(x, window.innerWidth - x),
    Math.max(y, window.innerHeight - y),
  );
  root.style.setProperty('--ca-wipe-x', `${x}px`);
  root.style.setProperty('--ca-wipe-y', `${y}px`);
  root.style.setProperty('--ca-wipe-radius', `${radius}px`);
  root.dataset.themeTransition = 'wipe';

  const transition = document.startViewTransition(() => {
    flushSync(() => applyPreference(next));
  });
  activeTransition = transition;
  // A skipped transition still applies its preference; its snapshots may be unavailable.
  transition.ready.catch(() => {});
  transition.finished.catch(() => {}).finally(() => {
    if (activeTransition !== transition) return;
    activeTransition = undefined;
    delete root.dataset.themeTransition;
    root.style.removeProperty('--ca-wipe-x');
    root.style.removeProperty('--ca-wipe-y');
    root.style.removeProperty('--ca-wipe-radius');
  });
}

export function useColorMode() {
  return { ...useSyncExternalStore(subscribe, getSnapshot), setPreference };
}

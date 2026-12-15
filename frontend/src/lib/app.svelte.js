// What every page shares: session, language, location and the calls to the server.
import { texts } from './i18n.js';

const browser = navigator.language?.startsWith('es') ? 'es' : 'en';
export const app = $state({
  project: '', user: null, setup: false, ready: false, version: '', language: browser,
  path: location.hash.slice(1) || '/hosts', hosts: null, runs: [],
});

addEventListener('hashchange', () => (app.path = location.hash.slice(1) || '/hosts'));
export const go = (path) => (location.hash = path);

export function t(key, ...values) {
  const text = texts[key]?.[app.language === 'es' ? 1 : 0] ?? key;
  return text.replace(/\{(\d)\}/g, (_, i) => values[i]);
}

export async function api(method, path, body) {
  let reply;
  try {
    reply = await fetch('/api' + path, {
      method,
      headers: { 'X-Requested-With': 'app', ...(body ? { 'Content-Type': 'application/json' } : {}) },
      body: body && JSON.stringify(body),
    });
  } catch {
    throw { code: 'offline', text: t('e_offline') };
  }
  const data = await reply.json().catch(() => null);
  if (reply.ok) return data;
  if (reply.status === 401) app.user = null;
  const code = data?.code ?? 'error';
  const text = code === 'invalid' ? t('e_invalid', texts['f_' + data.field] ? t('f_' + data.field) : data.field)
    : texts['e_' + code] ? t('e_' + code) : data?.message || `Error ${reply.status}`;
  throw { code, text };
}

export async function loadSession() {
  Object.assign(app, await api('GET', '/session'), { ready: true });
  if (app.user) await refresh();
}
export async function refresh() {
  [app.hosts, app.runs] = await Promise.all([api('GET', '/hosts'), api('GET', '/runs')]);
}
export async function start(kind, hosts) {
  const { id } = await api('POST', '/runs', { kind, hosts });
  refresh().catch(() => {});
  go('/runs/' + id);
}

// Some browsers block storage: the preference is then kept only while the page is open.
let chosen = 'auto';
export function theme() {
  try { return localStorage.getItem('theme') ?? chosen; } catch { return chosen; }
}
export function setTheme(value) {
  chosen = value;
  try { localStorage.setItem('theme', value); } catch { /* see above */ }
  if (value === 'auto') delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = value;
}

// A run is started by a person or by a schedule.
export const who = (user) => user.startsWith('schedule:') ? t('by_schedule', user.slice(9)) : user;

export function duration(seconds) {
  const s = Math.max(0, Math.floor(seconds));
  return s < 60 ? `${s} s` : s < 3600 ? `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, '0')} s`
    : `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min`;
}
export function when(time) {
  if (!time) return t('never');
  const date = new Date(time * 1000), days = (Date.now() - date) / 864e5;
  return date.toLocaleString(app.language, days < 1 && date.getDate() === new Date().getDate()
    ? { hour: '2-digit', minute: '2-digit' } : { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
}

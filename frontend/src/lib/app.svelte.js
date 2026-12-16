// What every page shares: session, language, location and the calls to the server.
import { fr } from './fr.js';
import { texts } from './i18n.js';

export const languages = { en: 'English', es: 'Español', fr: 'Français' };
const browser = Object.keys(languages).find((code) => navigator.language?.startsWith(code)) ?? 'en';
export const app = $state({
  project: '', environment: '', user: null, role: 'viewer', tags: [], external: false, held_back: false, sso: '', setup: false, ready: false, version: '', license: '', url: '', platforms: [], language: browser, second_factor: false, passkeys: false, touch: false, phone: false, narrow: false, recovery_left: 0, newer: '',
  path: location.hash.slice(1) || '/hosts', hosts: null, runs: [], confirming: null,
});

// Fingers need another interface, and a small window gets it too. The styles are in touch.css.
for (const [name, query] of Object.entries({ touch: '(max-width:1080px), (hover:none) and (pointer:coarse)', phone: '(max-width:700px)', narrow: '(max-width:1080px)' })) {
  const media = matchMedia(query);
  const set = () => { app[name] = media.matches; document.documentElement.classList.toggle(name, media.matches); };
  media.addEventListener('change', set);
  set();
}

addEventListener('hashchange', () => (app.path = location.hash.slice(1) || '/hosts'));
export const go = (path) => (location.hash = path);

export function t(key, ...values) {
  const text = (app.language === 'fr' ? fr[key] : texts[key]?.[app.language === 'es' ? 1 : 0]) ?? key;
  return text.replace(/\{(\d)\}/g, (_, i) => values[i]);
}

// The server writes its messages in English. This is translate(), in messages.py.
let phrases = $state.raw([]);
const literal = (text) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
export function tr(text) {
  const number = Object.keys(languages).indexOf(app.language);
  if (!text || !number) return text;
  for (const [pattern, others] of phrases) {
    const match = pattern.exec(text);
    if (match) return others[number - 1].replace(/\{(\d)\}/g, (_, i) => match[+i + 1].split('; ').map(tr).join('; '));
  }
  return text;
}

// `file`: true to receive one; with one as the body, its headers.
export async function api(method, path, body, file = false) {
  let reply;
  const more = body instanceof Blob ? { body, headers: { 'X-Requested-With': 'app', ...file } } : {};
  try {
    reply = await fetch('/api' + path, {
      method,
      headers: { 'X-Requested-With': 'app', ...(body ? { 'Content-Type': 'application/json' } : {}) },
      body: body && JSON.stringify(body),
      ...more,
    });
  } catch {
    throw { code: 'offline', text: t('e_offline') };
  }
  if (file === true && reply.ok) return reply.blob();
  const data = await reply.json().catch(() => null);
  if (reply.ok) return data;
  if (reply.status === 401) app.user = null;
  const code = data?.code ?? 'error';
  const text = code === 'invalid' ? t('e_invalid', texts['f_' + data.field] ? t('f_' + data.field) : data.field)
    : code === 'invalid_step' ? t('e_invalid_step', data.step, t(texts['f_' + data.field] ? 'f_' + data.field : 'f_step'))
    : texts['e_' + code] ? t('e_' + code) : tr(data?.message) || `Error ${reply.status}`;
  throw { code, text, data };
}

export async function loadSession() {
  Object.assign(app, await api('GET', '/session'), { ready: true });
  if (!phrases.length) phrases = (await api('GET', '/phrases')).map(([english, ...others]) =>
    [new RegExp(`^${literal(english).replace(/\\\{\d\\\}/g, '(.*?)')}$`, 's'), others]);
  if (app.user && !app.held_back) await refresh();
}
// The server decides; this is only not to show what it would refuse.
const roles = ['viewer', 'operator', 'admin'];
export const can = (role) => roles.indexOf(app.role) >= roles.indexOf(role);
export async function refresh() {
  [app.hosts, app.runs] = await Promise.all([api('GET', '/hosts'), api('GET', '/runs')]);
}
// Of the hosts of a run: the ones it left waiting for a reboot, and those of them that can be rebooted now, as it may be an old run.
export const toReboot = (hosts) => hosts.filter((h) => h.steps.reboot?.data.reboot_required ?? h.steps.restart?.data.reboot_required ?? h.steps.check_before?.data.reboot_required);
export const stale = (h) => h.steps.restart?.data.not_restarted ?? [];
export function canReboot(hosts) {
  if (!can('operator')) return [];
  const needed = toReboot(hosts).map((h) => h.name);
  // A reboot also restarts the services that were left, unless there has been one since.
  const since = Object.fromEntries(hosts.filter((h) => stale(h).length).map((h) => [h.name, h.steps.restart.started]));
  return (app.hosts ?? []).filter((h) => !h.busy && !h.is_self && ((h.reboot && needed.includes(h.name)) || (since[h.name] && !(h.rebooted > since[h.name]))));
}
// `force`: outside the hours of the policies too. Nobody gets there without being asked.
export async function start(kind, hosts, force = false) {
  let id;
  try { ({ id } = await api('POST', '/runs', { kind, hosts, force })); } catch (e) {
    if (e.code !== 'outside_hours' || force || !can('admin')) throw e;
    const names = e.data.hosts.join(', ');
    // After the dialog that asked for it has gone.
    setTimeout(() => (app.confirming = { title: t('outside_title'), text: t('outside_text', names), action: t('do_anyway'), run: () => start(kind, hosts, true) }));
    return;
  }
  refresh().catch(() => {});
  go('/runs/' + id);
}

// From places where the hosts are not in front, so it says which ones.
export function confirmRun(kind, hosts) {
  const names = hosts.map((h) => h.name).join(', ');
  const bare = kind === 'update' ? hosts.filter((h) => !h.integration_id).map((h) => h.name) : [];
  app.confirming = { title: hosts.length === 1 ? t(kind === 'reboot' ? 'confirm_reboot_1' : 'confirm_update_1', names) : t(kind === 'reboot' ? 'confirm_reboot' : 'confirm_update', hosts.length), text: `${hosts.length === 1 ? '' : names + '. '}${t(kind === 'reboot' ? 'reboot_text' : 'confirm_text')}`,
    warning: bare.length ? t('no_way_back', bare.join(', ')) : '', action: t(kind === 'reboot' ? 'reboot' : 'update'), run: () => start(kind, hosts.map((h) => h.id)) };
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
export const who = (user) => user.startsWith('schedule:') ? t('by_schedule', user.slice(9)) : user.startsWith('key:') ? t('by_key', user.slice(4)) : user;

// 12 or 24 hours: what the person chose or, if nothing, what their language uses.
let clock = $state('auto');
try { clock = localStorage.getItem('clock') ?? 'auto'; } catch { /* blocked */ }
export const getClock = () => clock;
export function setClock(value) {
  clock = value;
  try { localStorage.setItem('clock', value); } catch { /* see above */ }
}
export const hour12 = () => clock === 'auto'
  ? new Intl.DateTimeFormat(app.language, { hour: 'numeric' }).resolvedOptions().hour12 : clock === '12';
const cycle = () => ({ hourCycle: hour12() ? 'h12' : 'h23' });
export const fullDate = (time) => new Date(time * 1000).toLocaleString(app.language, { dateStyle: 'medium', timeStyle: 'short', ...cycle() });
export const clockTime = (text) => new Date(`2024-01-01T${text}:00Z`).toLocaleTimeString(app.language,
  { hour: '2-digit', minute: '2-digit', timeZone: 'UTC', ...cycle() });

export function duration(seconds) {
  const s = Math.max(0, Math.floor(seconds));
  return s < 60 ? `${s} s` : s < 3600 ? `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, '0')} s`
    : `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min`;
}
export function when(time) {
  if (!time) return t('never');
  const date = new Date(time * 1000), days = (Date.now() - date) / 864e5;
  return date.toLocaleString(app.language, Math.abs(days) < 1 && date.getDate() === new Date().getDate()
    ? { hour: '2-digit', minute: '2-digit', ...cycle() } : { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', ...cycle() });
}

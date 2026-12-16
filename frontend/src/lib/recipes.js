// Steps of the playbooks made here: how each one starts, how it is called if the person does not say, and examples to start from.
import { t } from './app.svelte.js';

const common = { title: '', only: '', after_change: false, go_on: false };
const blank = {
  packages: { state: 'present', names: '' },
  service: { name: '', state: 'restarted', enabled: '' },
  file: { action: 'write', path: '', content: '', line: '', starts: '', owner: '', mode: '' },
  user: { name: '', state: 'present', shell: '/bin/bash', sudo: false, keys: '', remove_home: false },
  cron: { name: '', state: 'present', when: '0 4 * * *', command: '', user: 'root' },
  reboot: { always: false },
  check: { what: 'service', service: '', port: 80, url: '', status: 200 },
  command: { command: '', folder: '', user: '', codes: '0', bad_text: '', only_reads: false },
};
export const kinds = Object.keys(blank);
export const create = (kind, values = {}) => ({ kind, ...common, ...blank[kind], ...values });

const words = (text) => text.split(/[\s,]+/).filter(Boolean);
const rows = (text) => text.split('\n').map((x) => x.trim()).filter(Boolean);
const short = (text) => (text.length > 40 ? text.slice(0, 39) + '…' : text);

export function name(s) {
  if (s.kind === 'packages') return t('do_packages_' + s.state, short(words(s.names).join(', ')));
  if (s.kind === 'service') return t('do_service_' + (s.state || (s.enabled === 'no' ? 'disabled' : 'enabled')), s.name);
  if (s.kind === 'file') return t('do_file_' + s.action, short(s.path));
  if (s.kind === 'user') return t('do_user_' + s.state, s.name);
  if (s.kind === 'cron') return t('do_cron_' + s.state, short(s.name));
  if (s.kind === 'reboot') return t(s.always ? 'do_reboot_always' : 'do_reboot');
  if (s.kind === 'check') return t('do_check', String({ service: s.service, port: t('port_n', s.port ?? ''), url: short(s.url) }[s.what]));
  return short(rows(s.command)[0] ?? '').replace(/\{(?=[{%#])/g, '(') || t('step_command');
}

// Between what is written in the form and what the server takes.
export function pack(s) {
  const step = { ...s, title: s.title.trim() || name(s).slice(0, 80) };
  if (s.kind === 'packages') step.names = words(s.names);
  if (s.kind === 'user') { step.keys = s.state === 'present' ? rows(s.keys) : []; }
  if (s.kind === 'service') step.enabled = { yes: true, no: false }[s.enabled] ?? null;
  if (s.kind === 'command') step.codes = words(s.codes || '0').map(Number);
  if (s.kind === 'cron' && s.state === 'absent') step.when = step.command = '';
  return step;
}
export function unpack(s) {
  const step = { ...s };
  if (s.kind === 'packages') step.names = s.names.join(' ');
  if (s.kind === 'user') step.keys = s.keys.join('\n');
  if (s.kind === 'service') step.enabled = s.enabled === null ? '' : s.enabled ? 'yes' : 'no';
  if (s.kind === 'command') step.codes = s.codes.join(', ');
  if (step.title === name(step).slice(0, 80)) step.title = '';
  return step;
}

export const examples = {
  clean: () => [
    create('command', { title: t('ex_clean_apt'), only: 'Debian', command: 'apt-get -y autoremove --purge\napt-get clean' }),
    create('command', { title: t('ex_clean_dnf'), only: 'RedHat', command: 'dnf -y autoremove\ndnf clean packages' }),
    create('command', { title: t('ex_clean_journal'), command: 'journalctl --vacuum-time=14d' }),
    create('command', { title: t('ex_space'), command: 'df -h /', only_reads: true }),
  ],
  person: () => [create('user', { sudo: true })],
  agent: () => [
    create('packages'), create('file', { path: '/etc/agent/agent.conf', mode: '0640' }),
    create('service', { state: 'restarted', enabled: 'yes', after_change: true }), create('check'),
  ],
  setting: () => [create('file', { action: 'line' }), create('service', { state: 'restarted', after_change: true }), create('check')],
};

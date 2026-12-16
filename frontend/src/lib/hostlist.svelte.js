// How the list of hosts is looked at. It stays while going to other pages; the order, also the next day.
const KEY = 'hosts-order';
let saved = {};
try { saved = JSON.parse(localStorage.getItem(KEY)) ?? {}; } catch { /* not important */ }

export const none = { state: 'all', text: '', system: '', tag: '', updated: '' };
export const list = $state({ ...none, sort: saved.sort ?? 'name', down: saved.down ?? false });

export function order(by) {
  // Amounts and dates are asked for from the top; a name, from the A.
  list.down = list.sort === by ? !list.down : by === 'pending' || by === 'risk' || by === 'checked' || by === 'updated';
  list.sort = by;
  try { localStorage.setItem(KEY, JSON.stringify({ sort: list.sort, down: list.down })); } catch { /* private window */ }
}

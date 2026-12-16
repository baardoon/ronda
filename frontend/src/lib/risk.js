// How urgent what is pending on a host is.
export const levels = ['exploited', 'critical', 'high', 'medium', 'low', 'unknown'];
export const worst = (risk) => levels.find((x) => risk?.[x]);
export const serious = (risk) => !!(risk?.exploited || risk?.critical);
// To put them in order: one more serious counts more than many of the next level.
export const weight = (risk) => (worst(risk) ? (levels.length - levels.indexOf(worst(risk))) * 1e5 + risk[worst(risk)] : null);

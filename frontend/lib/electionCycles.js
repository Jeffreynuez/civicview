// CivicView. Copyright (c) 2026 Jeffrey De La Nuez. All rights reserved.
// Proprietary and confidential. See LICENSE at the repository root.

/**
 * Which election comes next for a state (2026-12-30).
 *
 * GET /api/elections/{state} sends the current cycle and, in
 * `later_elections`, any later one the state has a file for. The home
 * page used to read only the first, so after November 3, 2026 it kept
 * saying "It's election season" over dates that had passed.
 */

const PHASES = ['primary', 'primary_runoff', 'general'];

export const PHASE_NAMES = {
  primary: 'primary',
  primary_runoff: 'primary runoff',
  general: 'general election',
};

/** A YYYY-MM-DD day that is over where the visitor is. */
export function isPastDay(iso, now = new Date()) {
  const d = new Date(`${String(iso || '').slice(0, 10)}T00:00:00`);
  if (isNaN(d.getTime())) return false;
  const today = new Date(now);
  today.setHours(0, 0, 0, 0);
  return d < today;
}

/**
 * The soonest election still ahead: { view, cycle, phase, date }, where
 * `view` is the cycle's payload. null when every date has passed.
 */
export function nextElection(payload, now = new Date()) {
  if (!payload) return null;
  let best = null;
  for (const view of [payload, ...(payload.later_elections || [])]) {
    for (const phase of PHASES) {
      const date = view?.key_dates?.[phase];
      if (!/^\d{4}-\d{2}-\d{2}$/.test(date || '') || isPastDay(date, now)) continue;
      if (!best || date < best.date) best = { view, cycle: view.cycle || date.slice(0, 4), phase, date };
    }
  }
  return best;
}

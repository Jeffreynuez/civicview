'use client';

// CivicView — Copyright (c) 2026 Jeffrey De La Nuez. All rights reserved.
// Proprietary and confidential. See LICENSE at the repository root.

import { useEffect, useMemo, useRef, useState } from 'react';
import { fetchElections, fetchBallotForAddress, fetchMeasurePlainEnglish, generateMeasurePlainEnglish } from '@/lib/api';
import { explainerParts, inlineRuns } from '@/lib/summaryText';
import { COVERAGE_TITLE, coverageSentences } from '@/lib/ballotCoverage';
import useVoterInfo from '@/lib/useVoterInfo';
import { getLean, setLean, subscribe as subscribeLean } from '@/lib/leaningPrefs';
import { useIsMobile } from '@/lib/useViewport';
import { fileSuffix, hostLabel } from '@/lib/externalLink';
import { useDisclosure } from '@/lib/disclosureState';
import { FileLink, LoadError } from './ui';
import { activateOnKey } from '@/lib/a11y';
import FollowButton from './FollowButton';
import CompareButton from './CompareButton';
import TrackElectionButton from './TrackElectionButton';
import {
  EmptyState as UIEmptyState,
  Skeleton,
  CalendarCheck,
  CheckCircle,
  WarningCircle,
  MapPin,
} from './ui';
import { formatDistrict, yourDistrictLine } from '@/lib/usStates';

// Phase 4C: party colors resolve through canonical --cl-* tokens. NP
// (non-partisan races, common at the local level) keeps a neutral grey
// since there's no token-mapped party color for it.
const PARTY_COLORS = {
  R: 'var(--cl-republican)',
  D: 'var(--cl-democrat)',
  I: 'var(--cl-independent)',
  NP: 'var(--cl-text-light)',
};
// Darker shades for party-colored text, 4.5:1 or better on white and on
// the tints below (audit F6). R and D get the same contrast.
const PARTY_TEXT = {
  R: 'var(--cl-republican-text)',
  D: 'var(--cl-democrat-text)',
  I: 'var(--cl-independent-text)',
  NP: 'var(--cl-text-light)',
};
const PARTY_BG = {
  R: 'var(--cl-republican-soft)',
  D: 'var(--cl-democrat-soft)',
  I: 'var(--cl-independent-soft)',
  NP: 'var(--cl-bg-soft)',
};

/**
 * Elections tab — structured as a list of upcoming elections (Primary,
 * General, and any others). Each election is an expandable card whose
 * body contains Races and Ballot Measures as separate dropdowns. Races
 * are filtered per-phase (primary shows primary candidates only, general
 * shows general-election candidates). Ballot measures sit on the general
 * ballot unless explicitly tagged otherwise. If no upcoming elections are
 * in the data, shows a friendly "None upcoming" state.
 */
export default function BallotTab({
  stateCode,
  stateName,
  activeDistrict,
  onCandidateSelect,
  onCompareToggle,
  compareIds,
  onNotify,
  // Phase 4C structural: when a citizen is signed in, render the
  // verified-voter status banner at the top. When null, falls back to
  // the prior layout (no banner — visitors browsing a state's ballot
  // out of curiosity don't need a "you're not registered" treatment).
  citizen,
  // When set, BallotTab auto-opens the containing election + race and
  // scrolls/pulses the candidate row. Used by:
  //   - clicking the "On ballot" badge on a rep profile (focusCandidateId)
  //   - returning from a candidate profile via Back (highlightCandidateId)
  // Each is cleared by the corresponding `onConsumed` callback.
  focusCandidateId,
  onFocusCandidateConsumed,
  highlightCandidateId,
  onHighlightConsumed,
}) {
  const [full, setFull] = useState(null);
  const [personalized, setPersonalized] = useState(null);
  const [loading, setLoading] = useState(false);
  const [notSeeded, setNotSeeded] = useState(false);
  // Outage or timeout, kept apart from "no data for this state" so an
  // empty ballot is never shown as fact (audit B7).
  const [fullError, setFullError] = useState(null);
  const [personalError, setPersonalError] = useState(null);
  const [retryKey, setRetryKey] = useState(0);
  const [mode, setMode] = useState('full'); // 'full' | 'personal'

  const hasPersonalGeo = Boolean(
    activeDistrict && (
      activeDistrict.district ||
      activeDistrict.countyFips ||
      activeDistrict.stateSenateDistrict ||
      activeDistrict.stateHouseDistrict
    )
  );

  useEffect(() => {
    if (hasPersonalGeo) setMode('personal');
    else setMode('full');
  }, [hasPersonalGeo, stateCode]);

  // Load full elections payload once per state
  useEffect(() => {
    if (!stateCode) return;
    let cancelled = false;
    setLoading(true);
    setNotSeeded(false);
    setFullError(null);
    (async () => {
      const res = await fetchElections(stateCode);
      if (cancelled) return;
      if (res.notSeeded) {
        setNotSeeded(true);
        setFull(null);
      } else {
        setFull(res.data);
        setFullError(res.error || null);
      }
      setLoading(false);
    })();
    return () => { cancelled = true; };
  }, [stateCode, retryKey]);

  // Personalized ballot for the current geography
  useEffect(() => {
    if (!stateCode || !hasPersonalGeo) { setPersonalized(null); setPersonalError(null); return; }
    let cancelled = false;
    setPersonalError(null);
    (async () => {
      const res = await fetchBallotForAddress(stateCode, {
        countyFips: activeDistrict.countyFips,
        countyName: activeDistrict.countyName,
        district: activeDistrict.district,
        stateSenateDistrict: activeDistrict.stateSenateDistrict,
        stateHouseDistrict: activeDistrict.stateHouseDistrict,
        citySlug: activeDistrict.citySlug,
      });
      if (!cancelled) {
        setPersonalized(res.data);
        setPersonalError(res.notSeeded ? null : res.error || null);
      }
    })();
    return () => { cancelled = true; };
  }, [stateCode, hasPersonalGeo, activeDistrict, retryKey]);

  const view = mode === 'personal' ? personalized : full;

  // The current cycle, then any later one the state has a file for
  // (later_elections, 2026-12-30). A finished cycle drops out by itself.
  const elections = useMemo(
    () => [view, ...(view?.later_elections || [])].flatMap((v) => buildElections(v, mode, stateCode)),
    [view, mode, stateCode]
  );

  // Google Civic voterInfoQuery — populated only when we have the user's
  // full street address (from AddressLookup). Gives us polling places,
  // early-vote sites, and drop-off locations keyed to the next upcoming
  // election. The hook debounces and returns { data, loading, disabled }.
  const voterInfoAddress = mode === 'personal' ? (activeDistrict?.address || '') : '';
  const voterInfo = useVoterInfo(voterInfoAddress);

  // If an on-ballot candidate is focused/highlighted, find which election +
  // race owns them so we can open those cards automatically. Either prop is
  // a simple candidate id; focus takes priority (explicit click) over
  // highlight (passive return-to-list).
  const targetCandidateId = focusCandidateId || highlightCandidateId || null;
  const targetLocation = useMemo(() => {
    if (!targetCandidateId) return null;
    for (const el of elections) {
      for (const r of el.races || []) {
        const found = (r._displayCandidates || []).some((c) => c.id === targetCandidateId);
        if (found) return { electionId: el.id, raceId: r.id };
      }
    }
    return null;
  }, [targetCandidateId, elections]);

  if (loading) return <Loading>Loading elections…</Loading>;
  if (notSeeded) {
    return (
      <EmptyState>
        <div style={{ fontWeight: 600, color: 'var(--cl-text)' }}>
          Election information for {stateName || stateCode} isn&apos;t listed yet.
        </div>
      </EmptyState>
    );
  }
  const viewError = mode === 'personal' ? personalError : fullError;
  if (!view && viewError) {
    return (
      <LoadError
        message={`Could not load ${mode === 'personal' ? 'your ballot' : 'elections'} for ${stateName || stateCode}.`}
        detail={viewError}
        onRetry={() => setRetryKey((k) => k + 1)}
      />
    );
  }
  if (!view) return null;

  // Voter status — derived from citizen prop. When the citizen is
  // signed in and their state matches stateCode, treat as registered.
  // When their state differs, this is the out-of-state-visitor case
  // from the design (banner explaining they're browsing FL's ballot
  // while their account is in a different district). When citizen is
  // null, we omit the banner entirely.
  const voterStatus = citizen
    ? (citizen.state === stateCode
        ? { kind: 'registered',  district: citizen.congressional_district, state: citizen.state, city: citizen.city }
        : { kind: 'out-of-state', district: citizen.congressional_district, state: citizen.state, browsing: stateCode })
    : null;

  return (
    <div>
      {voterStatus && <VoterStatusBanner status={voterStatus} />}

      {/* Mode toggle */}
      {hasPersonalGeo && (
        <div data-tutorial="ballot-mode" style={{
          display: 'flex', gap: '6px', padding: '8px 10px', marginBottom: '12px',
          background: 'var(--cl-bg)', border: '1px solid var(--cl-border)', borderRadius: '12px',
        }}>
          <ModeChip active={mode === 'personal'} onClick={() => setMode('personal')}>
            📍 Your Ballot
          </ModeChip>
          <ModeChip active={mode === 'full'} onClick={() => setMode('full')}>
            All {stateCode} Races
          </ModeChip>
        </div>
      )}

      {/* Geography context, if personal */}
      {mode === 'personal' && view.geography && (
        <div style={{
          padding: '8px 12px', marginBottom: '12px', background: 'white',
          border: '1px solid var(--cl-border)', borderRadius: '10px',
          fontSize: '0.76rem', color: 'var(--cl-text-light)',
        }}>
          Matched to:
          {view.geography.congressional_district && <Tag>CD-{view.geography.congressional_district}</Tag>}
          {view.geography.state_senate_district && <Tag>SD-{view.geography.state_senate_district}</Tag>}
          {view.geography.state_house_district && <Tag>HD-{view.geography.state_house_district}</Tag>}
          {view.geography.county_fips && view.geography.county_name && <Tag>{view.geography.county_name} Co.</Tag>}
        </div>
      )}

      {/* Voter info (polling places / early vote / drop-off) — only when
          we're in personal mode with a full address. Quiet on disabled so
          users without a Google Civic key don't see a broken-looking panel. */}
      {mode === 'personal' && voterInfoAddress && (
        <VoterInfoBlock
          loading={voterInfo.loading}
          data={voterInfo.data}
          error={voterInfo.error}
          disabled={voterInfo.disabled}
        />
      )}

      {/* Elections list */}
      {elections.length === 0 ? (
        <EmptyState>
          <div style={{ fontWeight: 600, marginBottom: '6px', color: 'var(--cl-text)' }}>
            No upcoming elections
          </div>
          <div>Check back as primary and general election dates approach.</div>
        </EmptyState>
      ) : (
        elections.map((el, idx) => (
          <ElectionCard
            key={el.id}
            election={el}
            defaultOpen={
              idx === firstUpcomingIdx(elections)
              || Boolean(targetLocation && targetLocation.electionId === el.id)
            }
            tourAnchor={idx === firstUpcomingIdx(elections)}
            onCandidateSelect={onCandidateSelect}
            onCompareToggle={onCompareToggle}
            compareIds={compareIds}
            mode={mode}
            stateCode={stateCode}
            stateName={stateName}
            onNotify={onNotify}
            forceOpenRaceId={targetLocation && targetLocation.electionId === el.id ? targetLocation.raceId : null}
            focusCandidateId={focusCandidateId}
            highlightCandidateId={highlightCandidateId}
            onFocusCandidateConsumed={onFocusCandidateConsumed}
            onHighlightConsumed={onHighlightConsumed}
            primaryResultsUrl={el.primaryResultsUrl || null}
          />
        ))
      )}
    </div>
  );
}

// ─── Elections builder ───────────────────────────────────────────────
// Derive an elections list from the ballot payload. Currently splits on
// primary/general; both can carry races + measures.
function buildElections(view, mode, stateCode) {
  if (!view) return [];
  const cycle = view.cycle || '2026';
  const races = view.races || [];
  const primaryDate = view.key_dates?.primary || null;
  const generalDate = view.key_dates?.general || null;

  // Collect measures. Personal mode: flat array. Full mode: {state, counties}.
  let allMeasures = [];
  if (mode === 'personal') {
    allMeasures = view.ballot_measures || [];
  } else if (view.ballot_measures) {
    allMeasures = [
      ...(view.ballot_measures.state || []),
      ...Object.values(view.ballot_measures.counties || {}).flatMap((a) => a || []),
    ];
  }

  // A measure's phase: unless tagged, assume general ballot.
  const primaryMeasures = allMeasures.filter((m) => m.phase === 'primary');
  const generalMeasures = allMeasures.filter((m) => m.phase !== 'primary');

  // Race phases
  const primaryRaces = races
    .map((r) => {
      const cands = Object.values(r.primary_candidates || {}).flat().filter(Boolean);
      // Without candidates a race shows on the primary only when its
      // file says when they file (candidates_note: a coming election).
      if (!cands.length && !(primaryDate && r.candidates_note)) return null;
      return { ...r, _displayCandidates: cands, _phase: 'primary' };
    })
    .filter(Boolean);

  // A general race with no candidates listed stays: its card says the
  // candidates aren't listed yet and points to the official sample
  // ballot, instead of the race silently disappearing.
  const generalRaces = races
    .map((r) => {
      const cands = (r.general_candidates || []).filter(Boolean);
      return { ...r, _displayCandidates: cands, _phase: 'general' };
    });

  // Closed-primary state? Backend returns this on the elections payload
  // (see ElectionsService); we stamp it onto the primary election so the
  // ElectionCard can gate the disclosure banner. Open-primary states
  // (CA, GA, etc.) leave it false and the banner doesn't render.
  const closedPrimary = Boolean(view.closed_primary);

  const out = [];
  if (primaryDate || primaryRaces.length > 0 || primaryMeasures.length > 0) {
    out.push({
      id: `${cycle}-primary`,
      title: `${cycle} ${stateCode || ''} Primary Election`.replace(/\s+/g, ' ').trim(),
      phase: 'primary',
      closed_primary: closedPrimary,
      closed_primary_note: view.closed_primary_note || null,
      primaryResultsUrl: view.primary_status?.results_source_url || null,
      date: primaryDate,
      races: primaryRaces,
      measures: primaryMeasures,
      coverage: view.coverage || null,
      keyDates: buildKeyDates(view, 'primary'),
      sources: buildSources(view, 'primary'),
    });
  }
  if (generalDate || generalRaces.length > 0 || generalMeasures.length > 0) {
    out.push({
      id: `${cycle}-general`,
      title: `${cycle} ${stateCode || ''} General Election`.replace(/\s+/g, ' ').trim(),
      phase: 'general',
      date: generalDate,
      races: generalRaces,
      measures: generalMeasures,
      measuresNote: view._measures_note || null,
      coverage: view.coverage || null,
      keyDates: buildKeyDates(view, 'general'),
      sources: buildSources(view, 'general'),
      links: buildOfficialLinks(view),
    });
  }

  // Keep the whole cycle's phases as long as the cycle still has an upcoming
  // (or undated) election — so a past primary stays visible next to an
  // upcoming general (e.g. TX: the March primary already ran, Nov general is
  // ahead). Once every phase is in the past, drop the cycle entirely.
  // isPastIso reads the date as a local calendar day; new Date(el.date)
  // read it as midnight UTC, which counted Election Day itself as past
  // in every U.S. time zone.
  const isUpcoming = (el) => !isPastIso(el.date);
  return out.some(isUpcoming) ? out : [];
}

// ─── Key dates, sources and official links ───────────────────────────
// The same rows, in the same order and wording, for every state
// (2026-10-16). A row shows only when the state's data has that key, so
// nothing is ever filled in by the app. Keys and their values are
// documented in docs/election-reminders.md.
const KEY_DATE_ROWS = {
  primary: [
    { key: 'party_change_deadline_primary', label: 'Change parties by' },
    { key: 'voter_registration_deadline_primary', label: 'Voter registration', unlessAny: [
      'voter_registration_online_primary', 'voter_registration_mail_primary', 'voter_registration_in_person_primary',
    ] },
    { key: 'voter_registration_online_primary', label: 'Register online' },
    { key: 'voter_registration_mail_primary', label: 'Register by mail' },
    { key: 'voter_registration_in_person_primary', label: 'Register in person' },
    { key: 'vote_by_mail_request_deadline_primary', label: 'Mail ballot request' },
    { key: 'mail_ballot_return_deadline_primary', label: 'Mail ballot return' },
    { key: 'early_voting_window_primary', label: 'Early voting' },
    { key: 'primary_runoff', label: 'Runoff, if needed' },
  ],
  general: [
    // The reminder date. Shown only when the by-method rows are absent,
    // since it repeats one of them.
    { key: 'voter_registration_deadline_general', label: 'Voter registration', unlessAny: [
      'voter_registration_online_general', 'voter_registration_mail_general', 'voter_registration_in_person_general',
    ] },
    { key: 'voter_registration_online_general', label: 'Register online' },
    { key: 'voter_registration_mail_general', label: 'Register by mail' },
    { key: 'voter_registration_in_person_general', label: 'Register in person' },
    { key: 'same_day_registration_general', label: 'Same-day registration' },
    { key: 'all_mail_general', label: 'Every voter mailed a ballot' },
    { key: 'vote_by_mail_request_deadline_general', label: 'Mail ballot request' },
    { key: 'mail_ballot_return_deadline_general', label: 'Mail ballot return' },
    { key: 'early_voting_window_general', label: 'Early voting' },
    { key: 'early_voting_rule_general', label: 'Early voting' },
    { key: 'early_voting_optional_general', label: 'Optional early voting', small: true },
  ],
};

function buildKeyDates(view, phase) {
  const kd = view.key_dates || {};
  const rows = KEY_DATE_ROWS[phase]
    .filter((r) => kd[r.key] && !(r.unlessAny || []).some((k) => kd[k]))
    .map((r) => ({ key: r.key, label: r.label, value: kd[r.key], small: r.small }));
  if (phase === 'general') {
    const hours = pollHoursText(view.voter_info);
    if (hours) rows.push({ key: 'poll_hours', label: 'Poll hours', value: hours });
  }
  return rows;
}

// "07:00" -> "7 a.m.", "19:30" -> "7:30 p.m." (the reminders' wording).
function clock(hhmm) {
  const m = /^(\d{2}):(\d{2})$/.exec(hhmm || '');
  if (!m) return '';
  const h = Number(m[1]);
  const suffix = h < 12 ? 'a.m.' : 'p.m.';
  const h12 = h % 12 === 0 ? 12 : h % 12;
  return m[2] === '00' ? `${h12} ${suffix}` : `${h12}:${m[2]} ${suffix}`;
}

function pollHoursText(info) {
  if (info?.poll_hours?.open && info?.poll_hours?.close) {
    return `${clock(info.poll_hours.open)} to ${clock(info.poll_hours.close)} local time`;
  }
  return info?.poll_hours_vary?.text || '';
}

// One entry per official page, naming the dates it backs. Tidier than a
// link beside every date (Jeffrey, 2026-10-16: one small "Sources"
// dropdown per election).
function buildSources(view, phase) {
  const sources = view.key_date_sources || {};
  const labels = [
    { key: phase, label: 'Election date' },
    ...KEY_DATE_ROWS[phase],
  ];
  const byUrl = new Map();
  const add = (url, label, retrieved) => {
    if (!url) return;
    const entry = byUrl.get(url) || { url, labels: [], retrieved: null };
    if (!entry.labels.includes(label)) entry.labels.push(label);
    if (retrieved && (!entry.retrieved || retrieved > entry.retrieved)) entry.retrieved = retrieved;
    byUrl.set(url, entry);
  };
  for (const { key, label } of labels) {
    if (!view.key_dates?.[key] || !sources[key]) continue;
    add(sources[key].url, label, sources[key].retrieved);
    for (const more of sources[key].more || []) add(more.url, label, more.retrieved);
  }
  if (phase === 'general') {
    const info = view.voter_info || {};
    const hours = info.poll_hours || info.poll_hours_vary;
    if (hours?.source_url) add(hours.source_url, 'Poll hours', hours.retrieved);
  }
  return [...byUrl.values()];
}

const OFFICIAL_LINK_ROWS = [
  { key: 'check_registration', label: 'Check your registration' },
  { key: 'polling_place', label: 'Find your polling place' },
  { key: 'sample_ballot', label: 'Sample ballot' },
  { key: 'track_ballot', label: 'Track your ballot' },
];

function buildOfficialLinks(view) {
  const links = view.voter_info?.links || {};
  return OFFICIAL_LINK_ROWS.filter((r) => links[r.key]).map((r) => ({ ...r, url: links[r.key] }));
}

// A key date's value as shown: bare dates get "(passed)" once past, and
// any date inside a longer value ("2026-10-24 to 2026-10-31",
// "Received by 2026-11-03, 7 p.m.") is written out.
function formatKeyDateValue(value) {
  const v = String(value || '');
  const dates = v.match(/\d{4}-\d{2}-\d{2}/g) || [];
  // "(passed)" once the row's last date is behind us: a deadline, a
  // postmarked-by date, or an early voting window that has ended.
  const passed = dates.length > 0 && isPastIso(dates[dates.length - 1]) ? ' (passed)' : '';
  return `${v.replace(/(\d{4})-(\d{2})-(\d{2})/g, (m) => formatDate(m))}${passed}`;
}

// Index of the first election whose date has not passed. A completed
// primary used to open by default (it is first in the list), which put
// last month's closed-primary instructions in front of every voter.
function isPastIso(iso) {
  if (!iso) return false;
  const d = new Date(`${String(iso).slice(0, 10)}T00:00:00`);
  if (isNaN(d.getTime())) return false;
  const t = new Date();
  t.setHours(0, 0, 0, 0);
  return d < t;
}
// More than 60 days ahead.
function isFarOff(iso) {
  if (!iso) return false;
  const d = new Date(`${String(iso).slice(0, 10)}T00:00:00`);
  if (isNaN(d.getTime())) return false;
  return d.getTime() - Date.now() > 60 * 24 * 60 * 60 * 1000;
}
function firstUpcomingIdx(elections) {
  const i = (elections || []).findIndex((el) => !isPastIso(el.date));
  return i === -1 ? 0 : i;
}

// ─── Election card ───────────────────────────────────────────────────
function ElectionCard({
  election, defaultOpen, tourAnchor = false, onCandidateSelect, onCompareToggle, compareIds,
  mode, stateCode, stateName, onNotify,
  forceOpenRaceId, focusCandidateId, highlightCandidateId,
  onFocusCandidateConsumed, onHighlightConsumed, primaryResultsUrl = null,
}) {
  // Persisted: closing the primary dropdown used to last exactly as long
  // as the component stayed mounted. Keyed on the election id, never on
  // list position — `idx === 0` is what forced this open on every visit.
  const [open, setOpen] = useDisclosure(`election:${election.id}`, defaultOpen);
  // If a race inside this election becomes the focus target after initial
  // mount (e.g. user switches candidates), make sure we expand ourselves.
  // This is a deep-link override and deliberately DOES persist — the user
  // asked to be taken here, so leaving it open is the honest result.
  useEffect(() => {
    if (forceOpenRaceId) setOpen(true);
  }, [forceOpenRaceId, setOpen]);
  const raceCount = election.races.length;
  const measureCount = election.measures.length;
  const sampleBallotUrl = (election.links || []).find((l) => l.key === 'sample_ballot')?.url || null;
  // Sample ballots come out weeks before an election, not months.
  const sampleBallotOut = !isFarOff(election.date);
  const isPrimary = election.phase === 'primary';
  // A local calendar day (see isPastIso), so Election Day is not
  // labeled Completed while the polls are open.
  const isPast = isPastIso(election.date);

  // Snapshot shape expected by trackedElections.trackElection()
  const trackSnapshot = {
    id: election.id,
    name: election.title,
    office: null,
    date: election.date || null,
    state: stateCode || null,
    type: election.phase, // 'primary' | 'general'
    level: 'state',
    candidates_count: (election.races || []).reduce(
      (n, r) => n + ((r._displayCandidates || []).length), 0
    ),
  };

  return (
    <div style={{
      marginBottom: '12px', border: '1px solid var(--cl-border)', borderRadius: '12px',
      background: 'white', overflow: 'hidden',
    }}>
      <div
        data-tutorial={tourAnchor ? 'election-card' : undefined}
        style={{
          display: 'flex', alignItems: 'center', gap: '8px',
          padding: '14px 16px',
          background: open ? 'var(--cl-bg)' : 'white',
          borderBottom: open ? '1px solid var(--cl-border)' : 'none',
        }}
      >
        <button
          onClick={() => setOpen((v) => !v)}
          aria-expanded={open}
          style={{
            flex: 1, minWidth: 0,
            display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '12px',
            background: 'transparent', border: 'none', padding: 0,
            cursor: 'pointer', textAlign: 'left',
          }}
        >
          <div style={{ flex: 1, minWidth: 0 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '4px', flexWrap: 'wrap' }}>
              <span style={{
                fontSize: '0.64rem', fontWeight: 800, padding: '2px 8px', borderRadius: '9px',
                background: isPrimary ? '#ffe8cc' : '#d6eadf',
                color: isPrimary ? '#a0530b' : '#1d5a2c',
                textTransform: 'uppercase', letterSpacing: '0.5px',
              }}>
                {isPrimary ? 'Primary' : 'General'}
              </span>
              {election.date && (
                <span style={{ fontSize: '0.74rem', color: 'var(--cl-text-light)', fontWeight: 600 }}>
                  {formatDate(election.date)}
                </span>
              )}
              {isPast && (
                <span style={{
                  fontSize: '0.62rem', fontWeight: 800, padding: '2px 7px', borderRadius: '9px',
                  background: 'var(--cl-bg)', color: 'var(--cl-text-light)',
                  textTransform: 'uppercase', letterSpacing: '0.5px',
                }}>
                  Completed
                </span>
              )}
            </div>
            <div style={{ fontSize: '0.96rem', fontWeight: 700, lineHeight: 1.3 }}>
              {election.title}
            </div>
            <div style={{ fontSize: '0.72rem', color: 'var(--cl-text-light)', marginTop: '4px' }}>
              {raceCount === 0 && measureCount === 0 && !isPast ? (
                'Key dates and official links'
              ) : isPrimary && isPast && raceCount === 0 && primaryResultsUrl ? (
                'Official results'
              ) : (
                <>
                  {raceCount} race{raceCount === 1 ? '' : 's'}
                  {measureCount > 0 && ` · ${measureCount} measure${measureCount === 1 ? '' : 's'}`}
                </>
              )}
            </div>
          </div>
          <span aria-hidden style={{
            fontSize: '1rem', color: 'var(--cl-text-light)',
            transform: open ? 'rotate(90deg)' : 'none', transition: 'transform 0.15s',
          }}>
            ›
          </span>
        </button>
        <div onClick={(e) => e.stopPropagation()}>
          <TrackElectionButton election={trackSnapshot} size="md" onNotify={onNotify} />
        </div>
      </div>

      {open && (
        <div style={{ padding: '12px 12px 10px' }}>
          {/* A completed primary links to the state's official results,
              the same line for every state. */}
          {isPrimary && isPast && primaryResultsUrl && (
            <div style={{ fontSize: '0.78rem', color: 'var(--cl-text)', marginBottom: '10px', lineHeight: 1.45 }}>
              This primary is over.{' '}
              <a href={primaryResultsUrl} target="_blank" rel="noopener noreferrer" style={{ color: 'var(--cl-accent)', fontWeight: 600 }}>
                See the official results
              </a>
              .
            </div>
          )}
          {/* Closed-primary disclosure — load-bearing per the design
              system (BallotTab review §2). Closed-primary states (FL,
              NY, etc.) only let registered partisans vote in their
              party's primary; voters not registered with a party see
              a different ballot. The disclosure is non-removable and
              always visible when a closed-primary card is open. Open-
              primary states (CA, GA, etc.) skip the banner entirely
              since the warning would be misleading. Backend gates this
              via election.closed_primary (see ElectionsService). */}
          {isPrimary && election.closed_primary && !isPast && (
            <div
              style={{
                marginBottom: 12,
                padding: '10px 12px',
                background: 'var(--cl-up-soft)',
                border: '1px solid var(--cl-up-border)',
                borderRadius: 'var(--cl-radius-lg)',
                display: 'flex',
                alignItems: 'flex-start',
                gap: 10,
              }}
            >
              <span style={{ flexShrink: 0, color: 'var(--cl-up-text)', display: 'inline-flex' }}>
                <CheckCircle size={16} color="up" />
              </span>
              <div
                style={{
                  flex: 1,
                  minWidth: 0,
                  fontSize: 'var(--cl-text-xs)',
                  lineHeight: 'var(--cl-leading-snug)',
                  color: 'var(--cl-up-text)',
                }}
              >
                <strong>Closed primary.</strong>{' '}
                {election.closed_primary_note || (
                  <>
                    Most states only let
                    registered partisans vote in their party&rsquo;s primary.
                    If you&rsquo;re not registered with a party in
                    {stateCode ? ` ${stateCode}` : ' your state'}, you may
                    not see all races. Update your registration to switch
                    parties before the deadline.
                  </>
                )}
              </div>
            </div>
          )}

          {/* Key dates for this election */}
          {election.keyDates && election.keyDates.length > 0 && (
            <div style={{
              padding: '10px 12px', marginBottom: '12px',
              background: '#fff8e6', border: '1px solid #f4d35e', borderRadius: '10px',
            }}>
              <div style={{ fontSize: '0.7rem', color: '#7a5a00', fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.4px', marginBottom: '4px' }}>
                Key dates
              </div>
              {election.keyDates.map((kd) => (
                <DateLine
                  key={kd.key}
                  label={kd.label}
                  small={kd.small}
                  value={formatKeyDateValue(kd.value)}
                />
              ))}
              {election.sources && election.sources.length > 0 && (
                <SourcesList electionId={election.id} sources={election.sources} />
              )}
            </div>
          )}

          {/* Official links: the same four, in the same order, for every
              state that has them (2026-10-16). Every one is on the
              state's own election site. */}
          {!isPast && election.links && election.links.length > 0 && (
            <OfficialLinks links={election.links} />
          )}

          {/* A state with dates but no races yet: one line, the same for
              every state, instead of an empty Races dropdown. */}
          {raceCount === 0 && !isPast && (
            <div data-tutorial="sample-ballot-line" style={{
              padding: '10px 12px', marginBottom: '12px', background: 'var(--cl-bg)',
              border: '1px solid var(--cl-border)', borderRadius: '10px',
              fontSize: '0.8rem', lineHeight: 1.5, color: 'var(--cl-text)',
            }}>
              Races and candidates for {stateName || stateCode} aren&apos;t listed yet.{' '}
              {sampleBallotUrl ? (
                <>
                  Your{' '}
                  <FileLink href={sampleBallotUrl} style={{ color: 'var(--cl-accent)', fontWeight: 600 }}>
                    official sample ballot{fileSuffix(sampleBallotUrl)}
                  </FileLink>
                  {' '}shows every race on your ballot.
                </>
              ) : (
                'Your official sample ballot shows every race on your ballot.'
              )}
            </div>
          )}

          {/* A state with some races listed: what the list doesn't cover
              yet, the same sentences for every state (2026-10-24; see
              lib/ballotCoverage.js). Without it, a partial list read as
              the whole ballot. */}
          {raceCount > 0 && !isPast && coverageSentences(election.coverage) && (
            <div data-testid="ballot-coverage-line" style={{
              padding: '10px 12px', marginBottom: '12px', background: 'var(--cl-bg)',
              border: '1px solid var(--cl-border)', borderRadius: '10px',
              fontSize: '0.8rem', lineHeight: 1.5, color: 'var(--cl-text)',
            }}>
              <strong>{COVERAGE_TITLE}</strong>{' '}
              {coverageSentences(election.coverage)}{' '}
              {!sampleBallotOut ? (
                'Your official sample ballot will show everything on your ballot closer to the election.'
              ) : sampleBallotUrl ? (
                <>
                  Your{' '}
                  <FileLink href={sampleBallotUrl} style={{ color: 'var(--cl-accent)', fontWeight: 600 }}>
                    official sample ballot{fileSuffix(sampleBallotUrl)}
                  </FileLink>
                  {' '}shows everything on your ballot.
                </>
              ) : (
                'Your official sample ballot shows everything on your ballot.'
              )}
            </div>
          )}

          {/* Races — grouped by office category so long state-leg slates
              collapse into their own dropdowns instead of elongating the page
              (large groups default closed; see groupRaces). */}
          {raceCount > 0 ? (
            groupRaces(election.races).map((grp) => (
              <Collapsible
                key={grp.key}
                title={grp.label}
                count={grp.races.length}
                defaultOpen={grp.defaultOpen || grp.races.some((r) => r.id === forceOpenRaceId)}
                storageKey={`racegroup:${election.id}:${grp.key}`}
              >
                {grp.races.map((r) => (
                  <RaceCard
                    key={r.id}
                    race={r}
                    displayCandidates={r._displayCandidates}
                    phase={r._phase}
                    onCandidateSelect={onCandidateSelect}
                    onCompareToggle={onCompareToggle}
                    compareIds={compareIds}
                    stateCode={stateCode}
                    electionPhase={election.phase}
                    onNotify={onNotify}
                    forceExpanded={forceOpenRaceId === r.id}
                    electionLinks={election.links}
                    focusCandidateId={focusCandidateId}
                    highlightCandidateId={highlightCandidateId}
                    onFocusCandidateConsumed={onFocusCandidateConsumed}
                    onHighlightConsumed={onHighlightConsumed}
                  />
                ))}
              </Collapsible>
            ))
          ) : isPast ? (
            <Collapsible title="Races" count={0}>
              <div style={{ padding: '8px 4px', fontSize: '0.82rem', color: 'var(--cl-text-light)', fontStyle: 'italic' }}>
                No races on this ballot yet.
              </div>
            </Collapsible>
          ) : null}

          {/* Measures dropdown. Show the measures when present; otherwise, if
              the payload carries an explanatory note (e.g. TX has no statewide
              propositions in even years), surface that instead of hiding the
              section entirely. */}
          {measureCount > 0 ? (
            <Collapsible title="Ballot Measures" count={measureCount} storageKey={`measures:${election.id}`}>
              {election.measures.map((m) => (
                <MeasureCard key={m.id || `${m.level}-${m.number || m.title}`} measure={m} />
              ))}
            </Collapsible>
          ) : election.measuresNote ? (
            <Collapsible title="Ballot Measures" count={0} defaultOpen>
              <div style={{ padding: '8px 4px', fontSize: '0.82rem', color: 'var(--cl-text-light)', lineHeight: 'var(--cl-leading-snug)' }}>
                {election.measuresNote}
              </div>
            </Collapsible>
          ) : null}
        </div>
      )}
    </div>
  );
}

// ─── Race grouping ───────────────────────────────────────────────────
// Bucket an election's races by office category so the ballot renders as a few
// labeled dropdowns instead of one long flat list. Large groups (US House,
// State Senate, State House) default to collapsed so the page doesn't elongate;
// small groups (US Senate, Statewide, Local) default open. Order is fixed;
// anything unmatched falls into "Other races" so nothing ever disappears.
function groupRaces(races) {
  const defs = [
    { key: 'us-senate', label: 'U.S. Senate', match: (r) => r.level === 'federal' && /senate/i.test(r.office || '') },
    { key: 'us-house', label: 'U.S. House', match: (r) => r.level === 'federal' && /house/i.test(r.office || '') },
    { key: 'federal-other', label: 'Federal', match: (r) => r.level === 'federal' },
    { key: 'statewide', label: 'Statewide', match: (r) => r.level === 'state' && !/^state (senate|house|assembly)/i.test(r.chamber || '') },
    { key: 'state-senate', label: 'State Senate', match: (r) => /^state senate/i.test(r.chamber || '') },
    { key: 'state-assembly', label: 'State Assembly', match: (r) => /^state assembly/i.test(r.chamber || '') },
    { key: 'state-house', label: 'State House', match: (r) => /^state house/i.test(r.chamber || '') },
    { key: 'local', label: 'Local', match: (r) => r.level === 'local' },
  ];
  const buckets = defs.map((d) => ({ key: d.key, label: d.label, match: d.match, races: [] }));
  const other = { key: 'other', label: 'Other races', races: [] };
  for (const r of races) {
    const b = buckets.find((bk) => bk.match(r));
    (b ? b.races : other.races).push(r);
  }
  const COLLAPSE_OVER = 12;
  return [...buckets, other]
    .filter((b) => b.races.length > 0)
    .map((b) => ({ key: b.key, label: b.label, races: b.races, defaultOpen: b.races.length <= COLLAPSE_OVER }));
}

// ─── Collapsible primitive ───────────────────────────────────────────
function Collapsible({ title, count, children, defaultOpen = false, storageKey = null }) {
  const [open, setOpen] = useDisclosure(storageKey, defaultOpen);
  return (
    <div style={{
      marginBottom: '8px', border: '1px solid var(--cl-border)', borderRadius: '10px',
      background: 'white', overflow: 'hidden',
    }}>
      <button
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        style={{
          width: '100%', display: 'flex', alignItems: 'center', justifyContent: 'space-between',
          gap: '10px', padding: '9px 12px',
          background: open ? 'var(--cl-bg)' : 'white',
          border: 'none', borderBottom: open ? '1px solid var(--cl-border)' : 'none',
          cursor: 'pointer', textAlign: 'left',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          <span style={{
            fontSize: '0.76rem', color: 'var(--cl-primary)', fontWeight: 700,
            textTransform: 'uppercase', letterSpacing: '0.5px',
          }}>
            {title}
          </span>
          {typeof count === 'number' && (
            <span style={{
              fontSize: '0.66rem', fontWeight: 700, padding: '1px 7px',
              background: 'var(--cl-bg)', color: 'var(--cl-text-light)', borderRadius: '10px',
            }}>
              {count}
            </span>
          )}
        </div>
        <span aria-hidden style={{
          fontSize: '0.9rem', color: 'var(--cl-text-light)',
          transform: open ? 'rotate(90deg)' : 'none', transition: 'transform 0.15s',
        }}>
          ›
        </span>
      </button>
      {open && <div style={{ padding: '10px 10px 8px' }}>{children}</div>}
    </div>
  );
}

// ─── Race card ───────────────────────────────────────────────────────
function RaceCard({
  race, displayCandidates, phase, onCandidateSelect, onCompareToggle,
  compareIds, stateCode, electionPhase, onNotify,
  forceExpanded, focusCandidateId, highlightCandidateId,
  onFocusCandidateConsumed, onHighlightConsumed, electionLinks,
}) {
  const isMobile = useIsMobile();
  const [expanded, setExpanded] = useDisclosure(
    race?.id ? `race:${race.id}` : null,
    Boolean(forceExpanded),
  );
  // Results collapse independently of the candidate list, and remember
  // their own state — someone who wants the numbers every time should
  // only have to say so once.
  const [resultsOpen, setResultsOpen] = useDisclosure(
    race?.id ? `results:${race.id}` : null,
    false,
  );
  useEffect(() => {
    if (forceExpanded) setExpanded(true);
  }, [forceExpanded]);
  const incumbent = race.incumbent || null;
  const candidates = displayCandidates || [];
  const noneListed = candidates.length === 0 && (phase === 'general' || Boolean(race.candidates_note));
  const raceSampleBallotUrl = (electionLinks || []).find((l) => l.key === 'sample_ballot')?.url || null;
  // Every verified race says the same thing about write-ins, with a link
  // to the state's own list (house rule: write-ins are left out).
  const writeInListUrl = race.write_in_list_url || race.roster_source_url || null;
  const badgeColor = race.level === 'federal' ? '#6c3ec1' : (race.level === 'local' ? '#e76f51' : '#457b9d');

  // "Choose N" voting instruction. Per the BallotTab design review:
  // every race row should display this so voters know how many to pick.
  // Default to 1 (the vast majority of US races); curators can override
  // via race.seats_to_fill on the seed (rare — at-large multi-seat
  // council races, judicial slates, etc.).
  const seatsToFill = Math.max(1, Number(race.seats_to_fill) || 1);
  const chooseLabel = `Choose ${seatsToFill}`;
  // A ranked choice general election (Alaska; Maine for federal offices,
  // race.ranked_choice from the state's own page) is not "Choose 1".
  const generalLabel = race.ranked_choice ? 'Rank the candidates' : chooseLabel;

  // Group primary candidates by party for visual clarity
  const groupedPrimary = useMemo(() => {
    if (phase !== 'primary' || !race.primary_candidates) return null;
    const entries = Object.entries(race.primary_candidates)
      .filter(([, arr]) => (arr || []).length > 0);
    return entries.length ? entries : null;
  }, [phase, race.primary_candidates]);

  return (
    <div data-tutorial="race-card" style={{
      marginBottom: '8px', padding: '11px 13px',
      background: 'white', border: '1px solid var(--cl-border)', borderRadius: '10px',
    }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '10px' }}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{ fontSize: '0.9rem', fontWeight: 700, lineHeight: 1.3 }}>{race.office}</div>
          {/* "Choose N" voting instruction — applies to general-election
              races only. Primaries get per-party "Choose N" treatment
              inside each grouped section below (so a voter sees
              "Republican primary · Choose 1" / "Democratic primary ·
              Choose 1" rather than a single ambiguous instruction at
              the race level). */}
          {phase !== 'primary' && (
            <div
              style={{
                fontSize: 'var(--cl-text-2xs)',
                fontWeight: 700,
                color: 'var(--cl-text-light)',
                textTransform: 'uppercase',
                letterSpacing: 'var(--cl-tracking-wide)',
                marginTop: 4,
              }}
            >
              {generalLabel}
            </div>
          )}
          <div style={{ display: 'flex', gap: '6px', marginTop: '5px', flexWrap: 'wrap' }}>
            <span style={{
              fontSize: '0.64rem', fontWeight: 800, padding: '2px 7px',
              borderRadius: '9px', background: `${badgeColor}22`, color: badgeColor,
              textTransform: 'uppercase', letterSpacing: '0.4px',
            }}>
              {race.level || 'state'}
            </span>
            {race.open_seat && (
              <span style={{
                fontSize: '0.64rem', fontWeight: 800, padding: '2px 7px',
                borderRadius: '9px', background: '#f4a261', color: 'white',
              }}>
                OPEN SEAT
              </span>
            )}
            {incumbent && (
              <span style={{
                fontSize: '0.64rem', fontWeight: 700, padding: '2px 7px',
                borderRadius: '9px', background: 'var(--cl-bg)', color: 'var(--cl-text-light)',
              }}>
                Incumbent: {incumbent.name}
              </span>
            )}
          </div>
        </div>
        {!noneListed && (
        <button
          onClick={() => setExpanded((v) => !v)}
          style={{
            padding: isMobile ? '12px 16px' : '5px 10px',
            background: 'var(--cl-bg)', border: '1px solid var(--cl-border)',
            borderRadius: '8px',
            fontSize: isMobile ? '0.84rem' : '0.72rem',
            fontWeight: 600,
            cursor: 'pointer', color: 'var(--cl-text-light)', whiteSpace: 'nowrap',
            minHeight: isMobile ? 44 : undefined,
          }}
        >
          {expanded ? 'Hide' : `${candidates.length} candidate${candidates.length === 1 ? '' : 's'}`}
        </button>
        )}
      </div>

      {race.notes && (
        <div style={{ fontSize: '0.76rem', color: 'var(--cl-text-light)', fontStyle: 'italic', marginTop: '6px' }}>
          {race.notes}
        </div>
      )}

      {noneListed && (
        <div data-tutorial="race-none-listed" style={{ fontSize: '0.78rem', color: 'var(--cl-text)', marginTop: '6px', lineHeight: 1.45 }}>
          Candidates for this race aren&apos;t listed yet.{' '}
          {race.candidates_note ? (
            `${race.candidates_note} CivicView adds them from the state's official list.`
          ) : raceSampleBallotUrl ? (
            <>
              Your{' '}
              <a href={raceSampleBallotUrl} target="_blank" rel="noopener noreferrer" style={{ color: 'var(--cl-accent)', fontWeight: 600 }}>
                official sample ballot
              </a>
              {' '}shows them.
            </>
          ) : (
            'Your official sample ballot shows them.'
          )}
        </div>
      )}

      {/* THE GUARD. A general ballot can carry at most one nominee per
          party, so a roster still listing two or more Republicans (or
          Democrats) was never narrowed after the primary — it is the
          pre-primary field wearing a ballot's label. Rendering it as
          final would tell a voter that nine Republicans are running
          against each other in November. We say what we actually know
          instead, and the candidate list below is explicitly framed as
          "who ran", not "who is on the ballot". */}
      {phase === 'general' && race.general_roster_unresolved && (
        <div
          role="status"
          style={{
            marginTop: '8px', padding: '9px 11px', borderRadius: '8px',
            background: 'var(--cl-warning-soft, #fff4e5)',
            border: '1px solid var(--cl-warning, #f4a261)',
            fontSize: '0.76rem', lineHeight: 1.45, color: 'var(--cl-text)',
          }}
        >
          <strong>Nominees not confirmed yet.</strong> The list below still shows
          everyone who ran in the primary, not the November ballot. We haven&apos;t
          verified this race&apos;s results, so we&apos;re not going to guess at who
          advanced.
        </div>
      )}

      {/* GUARD 2. The primary is over but nobody has checked this roster
          against the official candidate list. It can look like a ballot
          (one candidate per party) and still name someone who lost,
          withdrew, or never qualified, so it is labeled for what it is. */}
      {phase === 'general' && race.general_roster_unverified && (
        <div
          role="status"
          style={{
            marginTop: '8px', padding: '9px 11px', borderRadius: '8px',
            background: 'var(--cl-warning-soft, #fff4e5)',
            border: '1px solid var(--cl-warning, #f4a261)',
            fontSize: '0.76rem', lineHeight: 1.45, color: 'var(--cl-text)',
          }}
        >
          <strong>Not the confirmed ballot.</strong> The primary is over, but we
          haven&apos;t checked this list against the official candidate list yet.
          It was built from filings made before the primary, so it may include
          people who lost, withdrew or never qualified, and may leave out people
          who did.
        </div>
      )}

      {phase === 'general' && race.uncontested_general && (
        <div
          role="status"
          style={{
            marginTop: '8px', padding: '9px 11px', borderRadius: '8px',
            background: 'var(--cl-bg)', border: '1px solid var(--cl-border)',
            fontSize: '0.76rem', lineHeight: 1.45, color: 'var(--cl-text)',
          }}
        >
          <strong>Not on the November ballot.</strong> Only one candidate
          qualified, so this contest will not appear on your ballot.
        </div>
      )}

      {/* Primary results. Only rendered when a human has recorded them —
          never derived from the calendar, because "the date passed" is
          not the same fact as "we know who won". */}
      {race.result?.winners && (
        <div style={{ marginTop: '8px' }}>
          {/* One label for the block instead of "won the primary with" on
              every row — same information, and it buys back the width the
              vote counts need. */}
          {/* Collapsed by default: expanded, this block runs ~10 lines on a
              phone and pushes the actual ballot below the fold. The header
              still names the winners, so the question most people came
              with — who won — is answered without a tap, and the counts,
              turnout and sourcing are one tap away. */}
          <button
            type="button"
            onClick={() => setResultsOpen((v) => !v)}
            aria-expanded={resultsOpen}
            style={{
              display: 'flex', alignItems: 'center', gap: 6, width: '100%',
              padding: '4px 0', background: 'none', border: 'none',
              cursor: 'pointer', textAlign: 'left', fontFamily: 'var(--cl-font-sans)',
            }}
          >
            <span
              aria-hidden
              style={{
                fontSize: '0.6rem', color: 'var(--cl-text-light)',
                transform: resultsOpen ? 'rotate(90deg)' : 'none',
                transition: 'transform 0.15s',
              }}
            >
              ▶
            </span>
            <span
              style={{
                fontSize: 'var(--cl-text-2xs)', fontWeight: 800,
                color: 'var(--cl-text-light)', textTransform: 'uppercase',
                letterSpacing: 'var(--cl-tracking-wide)',
              }}
            >
              {race.result.status === 'unopposed' ? 'Primary — not contested' : 'Primary result'}
              {race.result.date && ` · ${prettyResultDate(race.result.date)}`}
            </span>
            {!resultsOpen && (
              <span
                style={{
                  fontSize: '0.72rem', color: 'var(--cl-text)', fontWeight: 600,
                  overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
                  minWidth: 0, flex: 1,
                }}
              >
                {Object.entries(race.result.winners)
                  .map(([party, w]) => `${winnerName(race, w)} (${party})`)
                  .join(' · ')}
              </span>
            )}
          </button>
          {resultsOpen && (
          <div>
          {Object.entries(race.result.winners).map(([party, w]) => (
            <div
              key={party}
              style={{
                display: 'flex', alignItems: 'baseline', gap: '7px',
                fontSize: '0.78rem', padding: '2px 0',
              }}
            >
              <span
                style={{
                  fontSize: '0.62rem', fontWeight: 800, padding: '2px 6px',
                  borderRadius: '9px', color: 'white',
                  background: PARTY_TEXT[party] || 'var(--cl-text-light)',
                }}
              >
                {party}
              </span>
              <span style={{ fontWeight: 700 }}>{winnerName(race, w)}</span>
              <span style={{ color: 'var(--cl-text-light)' }}>
                {w.unopposed ? (
                  'unopposed — no primary held'
                ) : (
                  <>
                    {tally(w.votes, w.party_total_votes, w.pct)}
                    {w.runner_up && (
                      <>
                        {' · over '}{w.runner_up}{' '}
                        {tally(w.runner_up_votes, w.party_total_votes, w.runner_up_pct)}
                      </>
                    )}
                  </>
                )}
              </span>
            </div>
          ))}
          {race.result.note && (
            <div style={{ fontSize: '0.72rem', color: 'var(--cl-text-light)', marginTop: '3px', lineHeight: 1.45 }}>
              {race.result.note}
            </div>
          )}
          {/* Unofficial until the canvassing boards certify. Saying so is
              the difference between reporting a result and calling one. */}
          {/* Turnout, counties reporting and the unofficial-returns
              caveat share ONE line. They are one thought — here is the
              scale of this result and here is how much to trust it — and
              splitting them across three rows was the difference between
              a compact result block and a paragraph. */}
          {(race.result.turnout?.total != null
            || race.result.turnout_note
            || race.result.certified != null) && (
            <div style={{ fontSize: '0.7rem', color: 'var(--cl-text-light)', marginTop: '4px', lineHeight: 1.5 }}>
              {race.result.turnout?.total != null && (
                <>
                  <strong style={{ color: 'var(--cl-text)' }}>
                    {race.result.turnout.total.toLocaleString()}
                  </strong>
                  {' ballots cast'}
                  {race.result.turnout.by_party && (
                    <>
                      {' ('}
                      {Object.entries(race.result.turnout.by_party)
                        .map(([party, n]) => `${n.toLocaleString()} ${party}`)
                        .join(' · ')}
                      {')'}
                    </>
                  )}
                  {race.result.counties_reporting && `, ${race.result.counties_reporting} counties`}
                  {' · '}
                </>
              )}
              {race.result.turnout_note && <>{race.result.turnout_note}{' '}</>}
              {race.result.certified === true && (
                <>
                  {race.result.certification_note || 'Official results.'}
                  {race.result.source_url && (
                    <>
                      {' '}
                      <FileLink href={race.result.source_url} style={{ color: 'var(--cl-accent)' }}>
                        Source{fileSuffix(race.result.source_url)}
                      </FileLink>
                    </>
                  )}
                </>
              )}
              {race.result.certified === false && (
                <>
                  {race.result.certification_note || 'Unofficial returns.'}
                  {race.result.source_url && (
                    <>
                      {' '}
                      <FileLink
                        href={race.result.source_url}
                        style={{ color: 'var(--cl-accent)' }}
                      >
                        Source{fileSuffix(race.result.source_url)}
                      </FileLink>
                    </>
                  )}
                  {/* The raw data file we actually summed, offered
                      SEPARATELY and labeled as a download. A citation
                      should land on a page a person can read; the
                      machine-readable file is a second, opt-in link for
                      anyone who wants to check the arithmetic. */}
                  {race.result.data_file_url && (
                    <>
                      {' · '}
                      <FileLink
                        href={race.result.data_file_url}
                        description={race.result.data_file_note}
                        style={{ color: 'var(--cl-accent)' }}
                      >
                        Raw results{fileSuffix(race.result.data_file_url)}
                      </FileLink>
                    </>
                  )}
                </>
              )}
            </div>
          )}
          </div>
          )}
        </div>
      )}

      {expanded && (
        <div style={{ marginTop: '10px' }}>
          {groupedPrimary ? (
            groupedPrimary.map(([party, arr]) => (
              <div key={party} style={{ marginBottom: '6px' }}>
                <div
                  style={{
                    fontSize: 'var(--cl-text-2xs)',
                    color: PARTY_TEXT[party] || 'var(--cl-text-light)',
                    fontWeight: 800,
                    textTransform: 'uppercase',
                    letterSpacing: 'var(--cl-tracking-wide)',
                    padding: '2px 0 4px',
                  }}
                >
                  {party === 'R' ? 'Republican primary' : party === 'D' ? 'Democratic primary' : `${party} primary`}
                  {' · '}
                  <span style={{ color: 'var(--cl-text-light)' }}>{chooseLabel}</span>
                </div>
                {(arr || []).map((c) => (
                  <CandidateRow
                    key={c.id}
                    candidate={c}
                    isIncumbent={incumbent?.id === c.id}
                    onSelect={onCandidateSelect}
                    onCompareToggle={onCompareToggle}
                    isComparing={compareIds?.has(c.id)}
                    race={race}
                    stateCode={stateCode}
                    electionPhase={electionPhase}
                    onNotify={onNotify}
                    isFocused={focusCandidateId === c.id}
                    isHighlighted={highlightCandidateId === c.id}
                    onFocusCandidateConsumed={onFocusCandidateConsumed}
                    onHighlightConsumed={onHighlightConsumed}
                  />
                ))}
              </div>
            ))
          ) : (
            candidates.map((c) => (
              <CandidateRow
                key={c.id}
                candidate={c}
                isIncumbent={incumbent?.id === c.id}
                onSelect={onCandidateSelect}
                onCompareToggle={onCompareToggle}
                isComparing={compareIds?.has(c.id)}
                race={race}
                stateCode={stateCode}
                electionPhase={electionPhase}
                onNotify={onNotify}
                isFocused={focusCandidateId === c.id}
                isHighlighted={highlightCandidateId === c.id}
                onFocusCandidateConsumed={onFocusCandidateConsumed}
                onHighlightConsumed={onHighlightConsumed}
              />
            ))
          )}
          {/* Qualified write-ins are real candidates, but their names are
              not printed on the ballot: voters write them on a blank line.
              Listing them as ordinary rows would describe a ballot that
              does not exist, so they get one plain line instead. */}
          {phase !== 'primary' && race.roster_status === 'verified_nominees' && (
            <div style={{ fontSize: '0.74rem', color: 'var(--cl-text-light)', marginTop: '6px', lineHeight: 1.45 }}>
              Write-in candidates aren&apos;t listed.
              {writeInListUrl && (
                <>
                  {' '}
                  <a href={writeInListUrl} target="_blank" rel="noopener noreferrer" style={{ color: 'var(--cl-accent)', fontWeight: 600 }}>
                    Official candidate list
                  </a>
                </>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function CandidateRow({
  candidate, isIncumbent, onSelect, onCompareToggle, isComparing,
  race, stateCode, electionPhase, onNotify,
  isFocused, isHighlighted, onFocusCandidateConsumed, onHighlightConsumed,
}) {
  const party = candidate.party || 'NP';
  const partyColor = PARTY_TEXT[party] || '#666';
  const partyBg = PARTY_BG[party] || '#eef';
  const partyText = candidate.party_label != null ? candidate.party_label : party;
  const followTarget = toCandidateMember(candidate, race, stateCode, electionPhase);

  // Scroll + pulse when this row is the focus/highlight target. We run once
  // after mount with a small delay so the enclosing Election / Race cards
  // have finished expanding first.
  const rowRef = useRef(null);
  useEffect(() => {
    if (!isFocused && !isHighlighted) return;
    const t = setTimeout(() => {
      const node = rowRef.current;
      if (!node) return;
      try { node.scrollIntoView({ behavior: 'smooth', block: 'center' }); } catch {}
      node.classList.add('civicview-pulse');
      setTimeout(() => {
        node.classList.remove('civicview-pulse');
        if (isFocused && onFocusCandidateConsumed) onFocusCandidateConsumed();
        if (isHighlighted && onHighlightConsumed) onHighlightConsumed();
      }, 1500);
    }, 80);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isFocused, isHighlighted]);

  return (
    <div
      ref={rowRef}
      style={{
        display: 'flex', alignItems: 'center', gap: '10px', padding: '8px 10px',
        background: 'var(--cl-bg)', borderRadius: '8px', marginBottom: '6px',
        border: isIncumbent ? '1px solid #f4a261' : '1px solid transparent',
      }}
    >
      <div
        onClick={() => onSelect && onSelect(candidate)}
        onKeyDown={activateOnKey(() => onSelect && onSelect(candidate))}
        role="button"
        tabIndex={0}
        style={{
          flex: 1, minWidth: 0, cursor: 'pointer', display: 'flex', gap: '10px', alignItems: 'center',
        }}
      >
        {/* Ballot rows never read photo_url at all, so every candidate
            here rendered as initials even when a portrait existed.
            Backgrounded rather than <img> so a 404 falls through to the
            party-tinted circle and the initials underneath with no
            error handler and no layout shift. */}
        <div style={{
          width: '34px', height: '34px', borderRadius: '50%',
          background: candidate.photo_url
            ? `${partyBg} url(${candidate.photo_url}) center/cover`
            : partyBg,
          color: partyColor, flexShrink: 0,
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          fontWeight: 700, fontSize: '0.78rem',
        }}>
          {!candidate.photo_url && ballotInitials(candidate.name)}
        </div>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{ fontSize: '0.85rem', fontWeight: 700, lineHeight: 1.2 }}>
            {candidate.name}
            {isIncumbent && (
              <span style={{
                marginLeft: '6px', fontSize: '0.62rem', fontWeight: 800,
                padding: '1px 6px', borderRadius: '8px', background: '#f4a261', color: 'white',
                whiteSpace: 'nowrap',
              }}>
                INCUMBENT
              </span>
            )}
          </div>
          {/* The party exactly as the state's list prints it; the code only
              picks the color. Printed labels run long (Minnesota's
              "Democratic-Farmer-Labor", Alaska's "Registered Democrat /
              Nonpartisan"), so the chip sits under the name rather than
              beside it. A list that prints no party for a candidate
              (party_label "") gets no chip. */}
          {partyText && (
            <span style={{
              display: 'inline-block', marginTop: '3px',
              padding: '1px 8px', borderRadius: '9px', fontSize: '0.66rem', fontWeight: 800,
              background: partyBg, color: partyColor, lineHeight: 1.3, maxWidth: '100%',
            }}>
              {partyText}
            </span>
          )}
          <div style={{ fontSize: '0.72rem', color: 'var(--cl-text-light)', marginTop: '2px' }}>
            {candidate.running_mate
              ? `Running mate: ${candidate.running_mate}`
              : (candidate.current_office || candidate.hometown || '')}
          </div>
        </div>
      </div>
      <div style={{ display: 'flex', alignItems: 'center', gap: '6px', flexShrink: 0 }}>
        <FollowButton member={followTarget} size="sm" onNotify={onNotify} />
        <CompareButton
          member={followTarget}
          size="sm"
          isComparing={isComparing}
          onCompareToggle={() => onCompareToggle && onCompareToggle(candidate)}
        />
      </div>
    </div>
  );
}

/**
 * Map a candidate dict from the ballot payload to a member-shaped object
 * suitable for the shared FollowButton / CompareButton. We use role_type
 * 'candidate' so the notification-prefs schema picks the candidate shape.
 */
function toCandidateMember(candidate, race, stateCode, electionPhase) {
  if (!candidate) return null;
  return {
    id: candidate.id,
    bioguide_id: candidate.bioguide_id || null,
    name: candidate.name,
    party: candidate.party || null,
    title: race?.office || 'Candidate',
    role: 'candidate',
    role_type: 'candidate',
    chamber: race?.level === 'federal' ? (race?.chamber || null) : null,
    state: stateCode || race?.state || null,
    district: race?.district || null,
    // Candidate records are snake_case (photo_url); the member shape
    // this maps into is camelCase. Reading only the camelCase keys meant
    // this was always null for candidates.
    photoUrl: candidate.photo_url || candidate.photoUrl || candidate.image || null,
    // Extras carried for downstream use
    race_id: race?.id || null,
    race_office: race?.office || null,
    election_phase: electionPhase || null,
  };
}

// "2026-08-18" -> "Aug 18". Parsed as UTC so a bare date string doesn't
// render as the previous day west of Greenwich.
function prettyResultDate(raw) {
  const d = new Date(`${raw}T00:00:00Z`);
  if (Number.isNaN(d.getTime())) return raw;
  return d.toLocaleDateString('en-US', { timeZone: 'UTC', month: 'short', day: 'numeric' });
}

// Render "810,675 (47.8%)" from a raw count and its denominator.
//
// The percentage is DERIVED, never stored. We previously carried rounded
// press figures (48%, 61%) alongside the counts, and the two disagreed:
// those came from AP election-night numbers, while the state's later
// refresh runs 200-300 votes higher per contest. Deriving from the count
// we actually display means the two can never drift apart. `fallbackPct`
// covers races where a percentage is known but the raw count is not.
function tally(votes, total, fallbackPct) {
  if (votes == null) {
    return fallbackPct != null ? `${fallbackPct}%` : '';
  }
  const n = votes.toLocaleString();
  if (!total) return n;
  return `${n} (${((votes / total) * 100).toFixed(1)}%)`;
}

// Resolve a result winner to a display name. The result block stores a
// candidate_id, and the roster it points into is right here on the race,
// so we look it up rather than duplicating the name into the data where
// it could drift out of sync with the candidate record.
function winnerName(race, winner) {
  const pools = [
    ...(race.general_candidates || []),
    ...Object.values(race.primary_candidates || {}).flat(),
  ];
  const hit = pools.find((c) => c && c.id === winner.candidate_id);
  return hit?.name || winner.name || winner.candidate_id;
}

// First + LAST initial — matches CandidateProfile.candidateInitials.
// The previous inline version took the first two tokens, which is wrong
// for anyone with a middle name on the ballot.
function ballotInitials(name) {
  // First letter of the first and last word, skipping quotes, brackets
  // and suffixes: Louisiana prints nicknames first ('"Jamie" Davis',
  // which read '"D' before), and "Larry Davis III" is LD.
  const parts = String(name || '').trim().split(/\s+/)
    .filter((w) => !/^(jr|sr|ii|iii|iv)\.?,?$/i.test(w))
    .map((w) => (w.match(/\p{L}/u) || [''])[0])
    .filter(Boolean);
  if (parts.length === 0) return '?';
  if (parts.length === 1) return parts[0].toUpperCase();
  return (parts[0] + parts[parts.length - 1]).toUpperCase();
}

// ─── Ballot-measure card ─────────────────────────────────────────────
function MeasureCard({ measure }) {
  const isMobile = useIsMobile();
  const [expanded, setExpanded] = useState(false);
  const levelColor = measure.level === 'state' ? '#2a9d8f' : '#e76f51';
  // Leaning preference — read once on mount, then subscribe so cross-tab
  // and same-tab updates stay synced. Stored in localStorage by
  // lib/leaningPrefs; backend never sees these.
  const measureId = measure.id || `${measure.level}-${measure.number || measure.title}`;
  const [lean, setLeanState] = useState(null);
  useEffect(() => {
    setLeanState(getLean(measureId));
    const unsub = subscribeLean(() => setLeanState(getLean(measureId)));
    return unsub;
  }, [measureId]);
  const handleLean = (next) => {
    const result = setLean(measureId, next);
    setLeanState(result);
  };
  return (
    <div
      style={{
        marginBottom: '8px', padding: '11px 13px',
        background: 'white', border: '1px solid var(--cl-border)', borderRadius: '10px',
      }}
    >
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '10px' }}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{ display: 'flex', gap: '6px', alignItems: 'center', marginBottom: '3px', flexWrap: 'wrap' }}>
            <span style={{
              fontSize: '0.64rem', fontWeight: 800, padding: '2px 7px',
              borderRadius: '9px', background: `${levelColor}22`, color: levelColor,
              textTransform: 'uppercase', letterSpacing: '0.4px',
            }}>
              {measure.level === 'state' ? 'Statewide' : (measure.county ? `${measure.county} Co.` : 'Local')}
            </span>
            {measure.threshold && (
              <span style={{ fontSize: '0.66rem', fontWeight: 700, color: 'var(--cl-text-light)' }}>
                Needs {measure.threshold}
              </span>
            )}
          </div>
          <div style={{ fontSize: '0.84rem', fontWeight: 700 }}>
            {measure.number && <span style={{ color: 'var(--cl-accent)' }}>{measure.number}: </span>}
            {measure.title}
          </div>
          {/* Leaning chip — only shown when the user has actively leaned.
              Per design system: "LEANING YES · PRIVATE TO YOU" + the
              microcopy below the chip make clear this is private to the
              device and never recorded as a real vote. */}
          {lean && (
            <div
              style={{
                marginTop: 6,
                display: 'inline-flex',
                alignItems: 'center',
                gap: 6,
                padding: '2px 8px',
                fontSize: 'var(--cl-text-2xs)',
                fontWeight: 700,
                borderRadius: 'var(--cl-radius-pill)',
                background: lean === 'yes' ? 'var(--cl-accent-soft)' : 'var(--cl-warning-soft)',
                color: lean === 'yes' ? 'var(--cl-accent)' : 'var(--cl-warning-text)',
                border: `1px solid ${lean === 'yes' ? 'var(--cl-accent)' : 'var(--cl-warning-border)'}`,
                textTransform: 'uppercase',
                letterSpacing: 'var(--cl-tracking-wide)',
              }}
            >
              {lean === 'yes' ? 'Leaning yes' : 'Leaning no'} · Private to you
            </div>
          )}
        </div>
        <button
          onClick={() => setExpanded((v) => !v)}
          style={{
            padding: isMobile ? '12px 16px' : '5px 10px',
            background: 'var(--cl-bg)', border: '1px solid var(--cl-border)',
            borderRadius: '8px',
            fontSize: isMobile ? '0.84rem' : '0.72rem',
            fontWeight: 600, cursor: 'pointer',
            color: 'var(--cl-text-light)',
            minHeight: isMobile ? 44 : undefined,
          }}
        >
          {expanded ? 'Hide' : 'Details'}
        </button>
      </div>

      {/* "How would you vote?" — the private leaning toggle. Two-button
          row sits below the title in the always-visible portion of the
          card so users can lean without expanding details. Click the
          same option again to clear. */}
      <div
        style={{
          marginTop: 10,
          display: 'flex',
          flexDirection: 'column',
          gap: 8,
        }}
      >
        <span
          style={{
            fontSize: 'var(--cl-text-2xs)',
            color: 'var(--cl-text-muted)',
            fontWeight: 600,
            textTransform: 'uppercase',
            letterSpacing: 'var(--cl-tracking-wide)',
          }}
        >
          How would you vote?
        </span>
        <div style={{ display: 'flex', gap: 8, maxWidth: 340 }}>
          <LeanButton
            active={lean === 'yes'}
            tone="accent"
            onClick={() => handleLean('yes')}
            style={{ flex: 1 }}
          >
            Lean Yes
          </LeanButton>
          <LeanButton
            active={lean === 'no'}
            tone="warning"
            onClick={() => handleLean('no')}
            style={{ flex: 1 }}
          >
            Lean No
          </LeanButton>
        </div>
        <span
          style={{
            fontSize: 'var(--cl-text-2xs)',
            color: 'var(--cl-text-muted)',
            fontStyle: 'italic',
          }}
        >
          Private to your device · never sent
        </span>
      </div>

      {expanded && (
        <div style={{ marginTop: '10px' }}>
          {measure.summary_label && (
            <div style={{ fontSize: '0.68rem', fontWeight: 800, textTransform: 'uppercase', letterSpacing: '0.4px', color: 'var(--cl-text-light)', marginBottom: '4px' }}>
              {measure.summary_label}
            </div>
          )}
          {measure.summary && (
            <p style={{ fontSize: '0.82rem', lineHeight: 1.5, color: 'var(--cl-text)', marginBottom: '10px', whiteSpace: 'pre-line' }}>
              {measure.summary}
            </p>
          )}
          {/* The AI plain-English version (2026-10-24), under the official
              wording so that always comes first. Written on the server
              from the official text only, saved, the same for everyone. */}
          {measure.id && measure.summary && <MeasurePlainEnglish measureId={measure.id} />}
          {measure.origin && (
            <p style={{ fontSize: '0.76rem', lineHeight: 1.45, color: 'var(--cl-text-light)', marginBottom: '8px' }}>
              {measure.origin}
            </p>
          )}
          {/* Support/oppose arguments render only when they exist AND are
              sourced in the data. Empty boxes read as "nobody supports or
              opposes this", which is a claim we cannot make. */}
          {((measure.support?.arguments || []).length > 0 || (measure.opposition?.arguments || []).length > 0) && (
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '8px' }}>
              <SupportOppose label="Support" items={measure.support?.arguments} color="#1d5a2c" />
              <SupportOppose label="Oppose" items={measure.opposition?.arguments} color="#8a2424" />
            </div>
          )}
          {measure.financial_impact_note && !measure.fiscal_impact && (
            <div style={{ marginTop: '8px', fontSize: '0.74rem', color: 'var(--cl-text-light)' }}>
              {measure.financial_impact_note}
            </div>
          )}
          {measure.source_url && (
            <div style={{ marginTop: '8px', fontSize: '0.74rem' }}>
              <FileLink href={measure.source_url} style={{ color: 'var(--cl-accent)' }}>
                {measure.source || 'Source'}{fileSuffix(measure.source_url)}
              </FileLink>
            </div>
          )}
          {measure.fiscal_impact && (
            <div style={{
              marginTop: '8px', padding: '8px 10px', background: 'var(--cl-bg)',
              borderRadius: '8px', fontSize: '0.76rem', color: 'var(--cl-text)',
            }}>
              <strong>Fiscal impact:</strong> {measure.fiscal_impact}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

// One line of the AI text, its **bold** runs as <strong>.
function InlineMd({ text }) {
  return inlineRuns(text).map((r, i) => (r.bold ? <strong key={i}>{r.text}</strong> : <span key={i}>{r.text}</span>));
}

// "Explain in plain English" for a ballot measure (2026-10-24): people
// found some official ballot wording hard to follow. Shows the saved
// explanation when there is one; otherwise a button that has the server
// write it from the measure's official text (the same text for everyone
// after). It never replaces the official summary above it.
function MeasurePlainEnglish({ measureId }) {
  const [state, setState] = useState({ loading: true, text: null, error: null, busy: false });
  useEffect(() => {
    let alive = true;
    setState({ loading: true, text: null, error: null, busy: false });
    fetchMeasurePlainEnglish(measureId).then(({ data }) => {
      if (alive) setState({ loading: false, text: data?.plain_english || null, error: null, busy: false });
    });
    return () => { alive = false; };
  }, [measureId]);

  const explain = async () => {
    setState((s) => ({ ...s, busy: true, error: null }));
    const { data, error } = await generateMeasurePlainEnglish(measureId);
    if (data?.plain_english) {
      setState({ loading: false, text: data.plain_english, error: null, busy: false });
    } else {
      setState((s) => ({ ...s, busy: false, error: error || "The explanation couldn't be written. Please try again." }));
    }
  };

  if (state.loading) return null;
  if (!state.text) {
    return (
      <div style={{ marginBottom: '10px' }}>
        <button
          type="button"
          onClick={explain}
          disabled={state.busy}
          style={{
            padding: '4px 11px',
            fontSize: '0.72rem',
            fontWeight: 700,
            background: state.busy ? 'var(--cl-bg-soft)' : 'var(--cl-warning)',
            color: 'var(--cl-text)',
            border: '1px solid var(--cl-warning-border)',
            borderRadius: 999,
            cursor: state.busy ? 'wait' : 'pointer',
            fontFamily: 'inherit',
          }}
        >
          {state.busy ? 'Explaining…' : '✨ Explain in plain English'}
        </button>
        {state.error && (
          <div role="alert" style={{ marginTop: 6, fontSize: '0.72rem', color: 'var(--cl-danger-text)' }}>
            {state.error}
          </div>
        )}
      </div>
    );
  }

  const { paras, bullets, votes } = explainerParts(state.text);
  return (
    <div
      aria-live="polite"
      style={{
        marginBottom: '10px', padding: '10px 12px',
        background: 'var(--cl-bg)', border: '1px solid var(--cl-border)', borderRadius: '8px',
        fontSize: '0.8rem', lineHeight: 1.5, color: 'var(--cl-text)',
      }}
    >
      <div
        style={{
          display: 'inline-flex', alignItems: 'center', gap: 6,
          fontSize: '0.66rem', fontWeight: 800, textTransform: 'uppercase', letterSpacing: '0.06em',
          color: 'var(--cl-warning-deep)', marginBottom: 6,
        }}
      >
        <span style={{ width: 6, height: 6, borderRadius: '50%', background: 'var(--cl-warning)' }} />
        Plain English · AI-generated
      </div>
      {paras.map((p, i) => (
        <p key={`p-${i}`} style={{ margin: '0 0 8px' }}><InlineMd text={p} /></p>
      ))}
      {bullets.length > 0 && (
        <ul style={{ margin: '0 0 8px', paddingLeft: 18, listStyle: 'disc' }}>
          {bullets.map((b, i) => (
            <li key={`b-${i}`} style={{ marginBottom: 3 }}><InlineMd text={b} /></li>
          ))}
        </ul>
      )}
      {votes.map((v, i) => (
        <p key={`v-${i}`} style={{ margin: '0 0 4px' }}>
          <strong>{v.label}:</strong> <InlineMd text={v.text} />
        </p>
      ))}
      <div style={{ fontSize: '0.7rem', color: 'var(--cl-text-muted)', fontStyle: 'italic', marginTop: 8 }}>
        Written by AI from the official ballot text, and it can make mistakes. The official summary above is the wording on your ballot.
      </div>
    </div>
  );
}

function SupportOppose({ label, items, color }) {
  if (!items || items.length === 0) return (
    <div style={{
      padding: '8px 10px', background: 'var(--cl-bg)', borderRadius: '8px',
      fontSize: '0.74rem', color: 'var(--cl-text-light)', fontStyle: 'italic',
    }}>
      {label}: —
    </div>
  );
  return (
    <div style={{
      padding: '8px 10px', background: 'var(--cl-bg)', borderRadius: '8px',
      fontSize: '0.76rem', color: 'var(--cl-text)',
    }}>
      <div style={{ fontSize: '0.68rem', fontWeight: 800, textTransform: 'uppercase', letterSpacing: '0.4px', color, marginBottom: '4px' }}>
        {label}
      </div>
      <ul style={{ margin: 0, paddingLeft: '14px', lineHeight: 1.4 }}>
        {items.slice(0, 3).map((arg, idx) => (
          <li key={idx} style={{ marginBottom: '2px' }}>{arg}</li>
        ))}
      </ul>
    </div>
  );
}

// ─── Bits ────────────────────────────────────────────────────────────
// ─── Voter status banner ────────────────────────────────────────────
// Sits at the top of BallotTab when a citizen is signed in. Two
// variants from the design:
//   - kind: 'registered'   — accent-soft tinted card, check-circle
//                            icon, "Your district: FL-19" (the kind name
//                            is historical: CivicView can't know voter
//                            registration, so the banner never claims it)
//   - kind: 'out-of-state' — warning-soft tinted card, warning-circle,
//                            "You're viewing FL's ballot". The account's
//                            district is self-entered for demo accounts,
//                            so it is never called "verified" (2026-10-16).
function VoterStatusBanner({ status }) {
  if (status.kind === 'out-of-state') {
    return (
      <div
        style={{
          marginBottom: 12,
          padding: '12px 14px',
          background: 'var(--cl-warning-soft)',
          border: '1px solid var(--cl-warning-border)',
          borderRadius: 'var(--cl-radius-xl)',
          display: 'flex',
          alignItems: 'flex-start',
          gap: 10,
        }}
      >
        <span style={{ flexShrink: 0, color: 'var(--cl-warning-text)', display: 'inline-flex' }}>
          <WarningCircle size={20} color="warning" />
        </span>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div
            style={{
              fontSize: 'var(--cl-text-sm)',
              fontWeight: 700,
              color: 'var(--cl-warning-text)',
            }}
          >
            You&rsquo;re viewing {status.browsing}&rsquo;s ballot
          </div>
          <div
            style={{
              fontSize: 'var(--cl-text-xs)',
              color: 'var(--cl-warning-text)',
              marginTop: 2,
              lineHeight: 'var(--cl-leading-snug)',
            }}
          >
            Your account&rsquo;s district is{' '}
            {formatDistrict(status.district) || status.state}, in another state.
          </div>
        </div>
      </div>
    );
  }
  // registered
  return (
    <div
      style={{
        marginBottom: 12,
        padding: '12px 14px',
        background: 'var(--cl-accent-soft)',
        border: '1px solid var(--cl-success-border)',
        borderRadius: 'var(--cl-radius-xl)',
        display: 'flex',
        alignItems: 'flex-start',
        gap: 10,
      }}
    >
      <span style={{ flexShrink: 0, color: 'var(--cl-accent)', display: 'inline-flex' }}>
        <CheckCircle size={20} color="accent" />
      </span>
      <div style={{ flex: 1, minWidth: 0 }}>
        <div
          style={{
            fontSize: 'var(--cl-text-sm)',
            fontWeight: 700,
            color: 'var(--cl-text)',
          }}
        >
          {yourDistrictLine(status.district, status.state)}
        </div>
        <div
          style={{
            fontSize: 'var(--cl-text-xs)',
            color: 'var(--cl-text-light)',
            marginTop: 2,
            lineHeight: 'var(--cl-leading-snug)',
          }}
        >
          {[status.city, status.state].filter(Boolean).join(', ')}
        </div>
      </div>
    </div>
  );
}

function LeanButton({ active, tone, onClick, children, style }) {
  // Toggle button for ballot-measure leaning preferences. tone='accent'
  // for Yes (accent-green palette), tone='warning' for No (yellow
  // palette — neutral, not destructive). Active flips to filled,
  // inactive shows hairline outline. Mobile bumps height to 44px so
  // the Yes / No pair clears the touch target minimum — hitting the
  // wrong one when recording a leaning would be especially irritating.
  const isMobile = useIsMobile();
  const palette = tone === 'warning'
    ? {
        active: { bg: 'var(--cl-warning-soft)', color: 'var(--cl-warning-text)', border: 'var(--cl-warning-border)' },
        idle:   { bg: 'transparent', color: 'var(--cl-text-light)', border: 'var(--cl-border)' },
      }
    : {
        active: { bg: 'var(--cl-accent-soft)', color: 'var(--cl-accent)', border: 'var(--cl-accent)' },
        idle:   { bg: 'transparent', color: 'var(--cl-text-light)', border: 'var(--cl-border)' },
      };
  const p = active ? palette.active : palette.idle;
  return (
    <button
      type="button"
      onClick={onClick}
      style={{
        height: isMobile ? 44 : 26,
        padding: isMobile ? '0 18px' : '0 12px',
        borderRadius: 'var(--cl-radius-pill)',
        background: p.bg,
        color: p.color,
        border: `1px solid ${p.border}`,
        fontSize: isMobile ? 'var(--cl-text-sm)' : 'var(--cl-text-xs)',
        fontWeight: 700,
        fontFamily: 'var(--cl-font-sans)',
        cursor: 'pointer',
        transition: 'background var(--cl-duration-fast) var(--cl-ease-standard), border-color var(--cl-duration-fast) var(--cl-ease-standard), color var(--cl-duration-fast) var(--cl-ease-standard)',
        ...style,
      }}
    >
      {active && '✓ '}
      {children}
    </button>
  );
}

function ModeChip({ active, onClick, children }) {
  return (
    <button
      onClick={onClick}
      style={{
        flex: 1, padding: '7px 10px', fontSize: '0.76rem', fontWeight: 700,
        background: active ? 'white' : 'transparent',
        color: active ? 'var(--cl-primary)' : 'var(--cl-text-light)',
        border: active ? '1px solid var(--cl-border)' : '1px solid transparent',
        borderRadius: '8px', cursor: 'pointer',
      }}
    >
      {children}
    </button>
  );
}

function DateLine({ label, value, small }) {
  // Phase 4C: hardcoded #7a5a00 (warning-deep) replaced with the canonical
  // --cl-warning-text token. Used inside countdown / election-window
  // panels where the warning palette signals "time-sensitive."
  return (
    <div
      style={{
        display: 'flex',
        justifyContent: 'space-between',
        alignItems: 'baseline',
        gap: 8,
        marginTop: 3,
      }}
    >
      <span
        style={{
          fontSize: small ? 'var(--cl-text-xs)' : 'var(--cl-text-sm)',
          color: 'var(--cl-warning-text)',
          fontWeight: small ? 500 : 700,
          whiteSpace: 'nowrap',
          flexShrink: 0,
        }}
      >
        {label}
      </span>
      <span
        className="cl-num"
        style={{
          fontSize: small ? 'var(--cl-text-xs)' : 'var(--cl-text-sm)',
          color: 'var(--cl-warning-text)',
          fontWeight: 700,
          // Values can be a phrase ("During early voting and on Election
          // Day"), so they wrap on the right instead of pushing the label.
          textAlign: 'right',
        }}
      >
        {value}
      </span>
    </div>
  );
}

// One small "Sources" dropdown per election: each official page once,
// with the dates it backs and the day it was read. Closed by default and
// remembered per election, like the other dropdowns here.
function SourcesList({ electionId, sources }) {
  const [open, setOpen] = useDisclosure(`sources:${electionId}`, false);
  return (
    <div style={{ marginTop: 8, borderTop: '1px solid #f4d35e', paddingTop: 6 }}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        style={{
          display: 'flex', alignItems: 'center', gap: 6, padding: 0,
          background: 'none', border: 'none', cursor: 'pointer',
          fontSize: 'var(--cl-text-xs)', fontWeight: 700, color: 'var(--cl-warning-text)',
          fontFamily: 'var(--cl-font-sans)',
        }}
      >
        <span aria-hidden style={{ fontSize: '0.6rem', transform: open ? 'rotate(90deg)' : 'none', transition: 'transform 0.15s' }}>
          ▶
        </span>
        Sources ({sources.length})
      </button>
      {open && (
        <ul style={{ listStyle: 'none', margin: '6px 0 0', padding: 0 }}>
          {sources.map((s) => (
            <li key={s.url} style={{ fontSize: 'var(--cl-text-xs)', lineHeight: 1.45, marginBottom: 6, color: 'var(--cl-warning-text)' }}>
              <FileLink href={s.url} style={{ color: 'var(--cl-accent)', fontWeight: 600, wordBreak: 'break-word' }}>
                {sourceLabel(s.url)}{fileSuffix(s.url)}
              </FileLink>
              <div>
                {s.labels.join(', ')}.
                {s.retrieved && ` Checked ${formatDate(s.retrieved)}.`}
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

// Host and page, so two pages on one site read differently in the list:
// "sos.ok.gov/elections/register" rather than "sos.ok.gov" twice. Long
// paths keep their first and last parts.
function sourceLabel(url) {
  try {
    const u = new URL(url);
    const parts = u.pathname.split('/').filter(Boolean).map((p) => decodeURIComponent(p));
    const host = hostLabel(url);
    if (!parts.length) return host;
    const full = `${host}/${parts.join('/')}`;
    if (full.length <= 60) return full;
    return parts.length > 1 ? `${host}/${parts[0]}/.../${parts[parts.length - 1]}` : full.slice(0, 60);
  } catch {
    return url;
  }
}

// The official links row: plain links to the state's own election site.
function OfficialLinks({ links }) {
  return (
    <div style={{
      padding: '10px 12px', marginBottom: '12px', background: 'white',
      border: '1px solid var(--cl-border)', borderRadius: '10px',
    }}>
      <div style={{
        fontSize: '0.7rem', color: 'var(--cl-text-light)', fontWeight: 700,
        textTransform: 'uppercase', letterSpacing: '0.4px', marginBottom: '6px',
      }}>
        Official links
      </div>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px' }}>
        {links.map((l) => (
          <FileLink
            key={l.key}
            href={l.url}
            style={{
              display: 'inline-block', padding: '5px 10px', borderRadius: '14px',
              background: 'var(--cl-bg)', border: '1px solid var(--cl-border)',
              fontSize: '0.76rem', fontWeight: 600, color: 'var(--cl-accent)',
              textDecoration: 'none',
            }}
          >
            {l.label}{fileSuffix(l.url)}
          </FileLink>
        ))}
      </div>
    </div>
  );
}

function Tag({ children }) {
  return (
    <span
      style={{
        display: 'inline-block',
        marginLeft: 6,
        padding: '1px 7px',
        borderRadius: 'var(--cl-radius-md)',
        fontSize: 'var(--cl-text-2xs)',
        fontWeight: 800,
        background: 'var(--cl-bg-soft)',
        color: 'var(--cl-primary)',
        fontFamily: 'var(--cl-font-sans)',
      }}
    >
      {children}
    </span>
  );
}

function Loading({ children }) {
  // Centered loading text — used inside dense BallotTab sections where a
  // full skeleton card would be out of scale. Tokenized in Phase 4C.
  return (
    <div
      style={{
        textAlign: 'center',
        padding: '40px 20px',
        color: 'var(--cl-text-light)',
        fontFamily: 'var(--cl-font-sans)',
        fontSize: 'var(--cl-text-sm)',
      }}
    >
      {children}
    </div>
  );
}

function EmptyState({ children }) {
  // Tab-internal "no data seeded" placeholder. Dashed border is
  // intentional — communicates "intentional empty state, not error."
  return (
    <div
      style={{
        margin: '20px 10px',
        padding: '18px 16px',
        textAlign: 'center',
        background: 'var(--cl-bg)',
        border: '1px dashed var(--cl-border)',
        borderRadius: 'var(--cl-radius-xl)',
        color: 'var(--cl-text-light)',
        fontSize: 'var(--cl-text-sm)',
        fontFamily: 'var(--cl-font-sans)',
        lineHeight: 'var(--cl-leading-normal)',
      }}
    >
      {children}
    </div>
  );
}

function formatDate(iso) {
  if (!iso) return '';
  try {
    // A bare YYYY-MM-DD is a calendar date, not midnight UTC. Parsed as
    // UTC and shown in local time it read one day early everywhere in
    // the U.S. ("Nov 2" for a November 3 election), so it is shown in
    // UTC, where it means exactly the day written.
    if (/^\d{4}-\d{2}-\d{2}$/.test(String(iso))) {
      const d = new Date(`${iso}T00:00:00Z`);
      if (isNaN(d.getTime())) return iso;
      return d.toLocaleDateString(undefined, { timeZone: 'UTC', month: 'short', day: 'numeric', year: 'numeric' });
    }
    const d = new Date(iso);
    if (isNaN(d.getTime())) return iso;
    return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
  } catch {
    return iso;
  }
}

// ── Voter info (Google Civic voterInfoQuery) ──────────────────────────
// Renders the election header + up to 3 collapsible groups: polling
// location(s), early-vote sites, drop-off locations. When there's no
// data yet (off-season, or Google hasn't published polling places for
// the upcoming election yet — typically < 30–60 days out) we show a
// gentle empty state so users know the feature is alive and will
// populate as election day approaches.
function VoterInfoBlock({ loading, data, error, disabled }) {
  // Debug breadcrumbs so you can diagnose from devtools without reading the code.
  useEffect(() => {
    if (disabled) {
      console.debug('[CivicView] voterInfo: disabled (GOOGLE_CIVIC_API_KEY not set on backend)');
    } else if (error) {
      console.debug('[CivicView] voterInfo: error', error);
    } else if (!loading && data) {
      const sizes = {
        polling: (data.polling_locations || []).length,
        early:   (data.early_vote_sites  || []).length,
        dropoff: (data.drop_off_locations || []).length,
        contests: (data.contests || []).length,
        election: data.election?.name || null,
      };
      console.debug('[CivicView] voterInfo payload:', sizes);
    }
  }, [loading, data, error, disabled]);

  if (disabled) {
    return null; // server has no key — stay quiet, this is the opt-out path
  }

  if (loading) {
    return (
      <div style={{
        padding: '10px 14px', marginBottom: '12px', background: 'white',
        border: '1px solid var(--cl-border)', borderRadius: '10px',
        fontSize: '0.78rem', color: 'var(--cl-text-light)',
      }}>
        Looking up your polling place…
      </div>
    );
  }

  const polling = (data && data.polling_locations) || [];
  const early   = (data && data.early_vote_sites)  || [];
  const dropoff = (data && data.drop_off_locations) || [];
  const election = data && data.election;
  const hasAnyLocations = polling.length || early.length || dropoff.length;

  // Network / parse failure — distinct from "off-season, no data yet".
  if (error && !hasAnyLocations) {
    return (
      <div style={{
        padding: '10px 14px', marginBottom: '12px', background: 'white',
        border: '1px solid var(--cl-border)', borderRadius: '10px',
        fontSize: '0.78rem', color: 'var(--cl-text-light)',
      }}>
        Couldn&apos;t load polling-place info right now. Check again later.
      </div>
    );
  }

  // Off-season / no election currently keyed to this address. Show a
  // subtle placeholder rather than hiding, so users know the block exists.
  if (!election && !hasAnyLocations) {
    return (
      <div style={{
        padding: '12px 14px', marginBottom: '14px', background: 'white',
        border: '1px solid var(--cl-border)', borderRadius: '12px',
      }}>
        <div style={{
          fontSize: '0.72rem', fontWeight: 700, letterSpacing: '0.5px',
          textTransform: 'uppercase', color: 'var(--cl-primary)', marginBottom: '6px',
        }}>
          Where to vote
        </div>
        <div style={{ fontSize: '0.82rem', color: 'var(--cl-text-light)' }}>
          Polling places and early-vote sites will appear here as election day approaches.
          Google publishes this ~30–60 days before a state&apos;s next election.
        </div>
        <div style={{ marginTop: '8px', fontSize: '0.68rem', color: 'var(--cl-text-light)' }}>
          Source: Google Civic Information
        </div>
      </div>
    );
  }

  return (
    <div style={{
      padding: '12px 14px', marginBottom: '14px', background: 'white',
      border: '1px solid var(--cl-border)', borderRadius: '12px',
    }}>
      <div style={{
        fontSize: '0.72rem', fontWeight: 700, letterSpacing: '0.5px',
        textTransform: 'uppercase', color: 'var(--cl-primary)', marginBottom: '4px',
      }}>
        Where to vote
      </div>
      {election && (
        <div style={{ fontSize: '0.85rem', fontWeight: 600, color: 'var(--cl-text)', marginBottom: '10px' }}>
          {election.name}
          {election.day && (
            <span style={{ color: 'var(--cl-text-light)', fontWeight: 400, marginLeft: '6px' }}>
              · {formatDate(election.day)}
            </span>
          )}
        </div>
      )}

      {polling.length > 0 && (
        <LocationGroup label="Polling place" locations={polling} />
      )}
      {early.length > 0 && (
        <LocationGroup label="Early voting" locations={early} />
      )}
      {dropoff.length > 0 && (
        <LocationGroup label="Ballot drop-off" locations={dropoff} />
      )}

      <div style={{ marginTop: '8px', fontSize: '0.68rem', color: 'var(--cl-text-light)' }}>
        Source: Google Civic Information
      </div>
    </div>
  );
}

function LocationGroup({ label, locations }) {
  // Collapsed by default past the first location to keep the block small.
  const [expanded, setExpanded] = useState(false);
  const first = locations[0];
  const rest = locations.slice(1);
  return (
    <div style={{ marginBottom: '8px' }}>
      <div style={{
        fontSize: '0.72rem', fontWeight: 700, color: 'var(--cl-text-light)',
        textTransform: 'uppercase', letterSpacing: '0.3px', marginBottom: '4px',
      }}>
        {label}
      </div>
      <LocationRow loc={first} />
      {rest.length > 0 && (
        <>
          {expanded && rest.map((loc, i) => <LocationRow key={i} loc={loc} />)}
          <button
            type="button"
            onClick={() => setExpanded((v) => !v)}
            style={{
              marginTop: '4px', background: 'none', border: 'none',
              padding: 0, fontSize: '0.74rem', color: 'var(--cl-primary)',
              fontWeight: 600, cursor: 'pointer',
            }}
          >
            {expanded ? 'Show less' : `Show ${rest.length} more`}
          </button>
        </>
      )}
    </div>
  );
}

function LocationRow({ loc }) {
  if (!loc) return null;
  const mapsHref = loc.address
    ? `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(loc.address)}`
    : null;
  return (
    <div style={{ padding: '6px 0', borderTop: '1px solid var(--cl-border)' }}>
      {loc.name && (
        <div style={{ fontSize: '0.82rem', fontWeight: 600, color: 'var(--cl-text)' }}>
          {loc.name}
        </div>
      )}
      {loc.address && (
        mapsHref ? (
          <a
            href={mapsHref}
            target="_blank"
            rel="noopener noreferrer"
            style={{ fontSize: '0.78rem', color: 'var(--cl-primary)', textDecoration: 'none' }}
          >
            {loc.address}
          </a>
        ) : (
          <div style={{ fontSize: '0.78rem', color: 'var(--cl-text)' }}>{loc.address}</div>
        )
      )}
      {loc.hours && (
        <div style={{ fontSize: '0.74rem', color: 'var(--cl-text-light)', marginTop: '2px', whiteSpace: 'pre-wrap' }}>
          {loc.hours}
        </div>
      )}
      {(loc.start_date || loc.end_date) && (
        <div style={{ fontSize: '0.72rem', color: 'var(--cl-text-light)', marginTop: '2px' }}>
          {loc.start_date && formatDate(loc.start_date)}
          {loc.start_date && loc.end_date && ' – '}
          {loc.end_date && formatDate(loc.end_date)}
        </div>
      )}
    </div>
  );
}

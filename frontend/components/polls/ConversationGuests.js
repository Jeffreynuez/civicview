// CivicView. Copyright (c) 2026 Jeffrey De La Nuez. All rights reserved.
// Proprietary and confidential. See LICENSE at the repository root.

/*
 * Guests in a conversation (guest replies, 2026-12-28): what sits at the
 * end of the replies under a comment.
 *
 *   • Someone outside: who is talking, and "Ask to join".
 *   • Someone who asked: "Asked to join", with Withdraw. They are never
 *     told about a no.
 *   • Someone invited: Join or No thanks. The bell shows the same two.
 *   • A guest: how they got in, with Leave.
 *   • One of the two sides: requests, its own seat count and guests, and
 *     who to invite: people who commented here, one line each, a search
 *     by name, and a link to send anyone else (2026-12-29).
 *
 * WhoIsIn, above the replies, names everyone in it for any reader, so
 * people are told their name will be listed before they join.
 *
 * Everything shown comes from the comment's `conversation` (backend
 * services/conversations.py describe()); every change answers with the
 * new one, handed up through onChange. This file decides nothing about
 * who may do what.
 */

import { Fragment, useCallback, useEffect, useRef, useState } from 'react';
import { conversationAction, fetchPeopleToInvite } from '../../lib/pagesApi';
import { conversationUrl } from '../../lib/deepLinks';
import { PostingAsPicker } from '../IdentityPicker';
import CitizenName from '../CitizenCard';
import './ConversationGuests.css';

/** "Invited by X" or "Asked to join, accepted by X", on a guest's reply. */
export function guestHow(guest) {
  if (!guest) return null;
  if (guest.how === 'invited') return guest.by ? `Invited by ${guest.by}` : 'Invited';
  return guest.by ? `Asked to join, accepted by ${guest.by}` : 'Asked to join';
}

function namesLine(names) {
  if (names.length <= 1) return names.join('');
  return `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`;
}

/**
 * Everyone in a conversation (2026-12-29): its two sides, then its
 * guests, the ones who have not replied yet included. plain leaves the
 * names as text, for use inside a link.
 */
export function WhoIsIn({ people = [], plain = false }) {
  const names = (list) => list.map((p, i) => (
    <Fragment key={`${p.kind}-${p.citizen_id || p.name}`}>
      {i > 0 && (i === list.length - 1 ? ' and ' : ', ')}
      <CitizenName className="convo-who__name" citizenId={plain ? null : p.citizen_id} name={p.name || 'Citizen'} />
    </Fragment>
  ));
  const sides = people.filter((p) => !p.guest);
  const guests = people.filter((p) => p.guest);
  if (people.length === 0) return null;
  return (
    <div className="convo-who">
      In this conversation: {names(sides)}.
      {guests.length > 0 && <> {guests.length === 1 ? 'Guest' : 'Guests'}: {names(guests)}.</>}
    </div>
  );
}

/** True when the block shows even while the replies are folded away. */
export function needsAnswer(conversation) {
  return !!conversation && (conversation.my_state === 'invited'
    || (conversation.hosting || []).some((h) => h.requests.length > 0));
}

/** "2 requests to join", for the "Show replies" line of a side. */
export function requestCount(conversation) {
  const ids = new Set((conversation?.hosting || []).flatMap((h) => h.requests.map((r) => r.id)));
  return ids.size;
}

export default function ConversationGuests({
  surface,            // 'post' | 'poll'
  commentId,
  conversation,
  identities = [],    // useActiveIdentities(): [{ kind, label }]
  onLoginRequired,
  onChange,           // (conversation) => void
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [confirming, setConfirming] = useState(false);

  const act = useCallback(async (action, body) => {
    setBusy(true);
    setError(null);
    const { data, error: err } = await conversationAction(surface, commentId, action, body);
    setBusy(false);
    if (err) {
      setError(typeof err === 'string' ? err : 'That did not work. Please try again.');
      return false;
    }
    onChange?.(data);
    return true;
  }, [surface, commentId, onChange]);

  if (!conversation) return null;
  const c = conversation;
  const total = 2 * c.seats_per_side;
  const hosting = c.hosting || [];

  let strip = null;
  if (c.my_state === 'in') {
    strip = (
      <Strip
        text={<><b>You&apos;re a guest in this conversation.</b> {guestHow({ how: c.my_how, by: c.my_by })}.</>}
      >
        <button
          type="button"
          className="convo-link"
          disabled={busy}
          onClick={() => {
            if (window.confirm('Leave this conversation? What you wrote stays up, and you can’t reply here anymore.')) {
              act('leave');
            }
          }}
        >
          Leave
        </button>
      </Strip>
    );
  } else if (c.my_state === 'invited') {
    strip = (
      <Strip text={<><b>{c.my_by || 'Someone'} invited you to this conversation.</b> If you join, your name is listed in it, and everyone can read what you write.</>}>
        <button type="button" className="convo-btn is-primary" disabled={busy} onClick={() => act('join')}>Join</button>
        <button type="button" className="convo-btn" disabled={busy} onClick={() => act('decline')}>No thanks</button>
      </Strip>
    );
  } else if (c.my_state === 'asked') {
    strip = (
      <Strip text={<><b>Asked to join.</b> You&apos;ll hear if one of the two sides says yes.</>}>
        <button
          type="button"
          className="convo-link"
          disabled={busy}
          onClick={() => {
            if (window.confirm('Withdraw your request? You can ask to join a conversation once.')) act('withdraw');
          }}
        >
          Withdraw
        </button>
      </Strip>
    );
  } else if (c.ask === 'full') {
    strip = <Strip text={`All ${total} guest seats are taken.`} />;
  } else if (c.ask && c.talking?.length) {
    const talking = <b>{namesLine(c.talking)} are talking.</b>;
    if (confirming && c.ask === 'yes') {
      strip = (
        <Strip text="Asking shows your name to both sides, and nothing else. If one of them says yes, your name is listed in the conversation for everyone, and you can reply here.">
          <button
            type="button"
            className="convo-btn is-primary"
            disabled={busy}
            onClick={async () => { if (await act('ask')) setConfirming(false); }}
          >
            {busy ? 'Asking…' : 'Ask to join'}
          </button>
          <button type="button" className="convo-btn" disabled={busy} onClick={() => setConfirming(false)}>Cancel</button>
        </Strip>
      );
    } else if (c.ask === 'yes' || c.ask === 'sign_in') {
      strip = (
        <Strip text={<>{talking} Up to {total} guests can join in.</>}>
          <button
            type="button"
            className="convo-btn is-primary"
            onClick={() => (c.ask === 'sign_in' ? onLoginRequired?.() : setConfirming(true))}
          >
            Ask to join
          </button>
        </Strip>
      );
    } else {
      const why = {
        used: 'You can ask to join a conversation once.',
        busy: 'Many people are already waiting to join. Try again later.',
        citizens_only: 'Guests join with a citizen account.',
      }[c.ask];
      strip = <Strip text={<>{talking} {why}</>} />;
    }
  }

  if (!strip && hosting.length === 0) return null;
  return (
    <div className="convo">
      {strip}
      {hosting.length > 0 && (
        <HostBox
          surface={surface}
          commentId={commentId}
          hosting={hosting}
          seats={c.seats_per_side}
          open={c.open}
          identities={identities}
          busy={busy}
          act={act}
        />
      )}
      {error && <div className="convo-error" role="alert">{error}</div>}
    </div>
  );
}

function Strip({ text, children }) {
  return (
    <div className="convo-strip">
      <div className="convo-strip__text">{text}</div>
      {children && <div className="convo-actions">{children}</div>}
    </div>
  );
}

/** One side's box. Signed in as two sides at once (a rep whose citizen
 *  account wrote the comment), the picker says which one is acting. */
function HostBox({ surface, commentId, hosting, seats, open, identities, busy, act }) {
  const [chosen, setChosen] = useState(null);
  const [inviting, setInviting] = useState(false);
  const mine = hosting.find((h) => h.as_identity === chosen) || hosting[0];
  const as = { as_identity: mine.as_identity };
  const full = mine.seats_used >= seats;
  const n = mine.requests.length;

  return (
    <div className="convo-box" data-testid="convo-host">
      {hosting.length > 1 && (
        <PostingAsPicker
          identities={identities.filter((i) => hosting.some((h) => h.as_identity === i.kind))}
          value={mine.as_identity}
          onChange={(kind) => { setChosen(kind); setInviting(false); }}
        />
      )}
      <div className="convo-box__head">
        <span>{n > 0 ? `${n} ${n === 1 ? 'request' : 'requests'} to join` : 'Guests'}</span>
        <span className="convo-box__seats">Your guests: {mine.seats_used} of {seats}</span>
      </div>
      {mine.requests.map((r) => (
        <Person
          key={r.id}
          person={r}
          comment={r.comment}
          note={full ? `Your ${seats} seats are taken`
            : r.comment ? 'Uses 1 of your seats' : `Has not commented on this ${surface}`}
        >
          <button
            type="button"
            className="convo-btn is-primary"
            disabled={busy || full}
            onClick={() => act(`guests/${r.id}/accept`, as)}
          >
            Accept
          </button>
          <button type="button" className="convo-btn" disabled={busy} onClick={() => act(`guests/${r.id}/not-now`, as)}>
            Not now
          </button>
        </Person>
      ))}
      {mine.guests.map((g) => (
        <Person key={g.id} person={g} note="Guest">
          <button
            type="button"
            className="convo-link"
            disabled={busy}
            onClick={() => {
              if (window.confirm(
                `Remove ${g.name || 'this guest'}? They can’t reply here anymore. What they wrote stays up, `
                + 'and if they replied, the seat stays used.',
              )) act(`guests/${g.id}/remove`, as);
            }}
          >
            Remove
          </button>
        </Person>
      ))}
      {mine.invited.map((g) => (
        <Person key={g.id} person={g} note="Invited, waiting for an answer">
          <button type="button" className="convo-link" disabled={busy} onClick={() => act(`guests/${g.id}/cancel`, as)}>
            Cancel
          </button>
        </Person>
      ))}
      {open && (inviting ? (
        <InviteList
          surface={surface}
          commentId={commentId}
          as={as}
          busy={busy}
          act={act}
          full={full}
          seats={seats}
          onClose={() => setInviting(false)}
        />
      ) : (
        <button type="button" className="convo-link is-block" onClick={() => setInviting(true)}>
          + Invite someone
        </button>
      ))}
    </div>
  );
}

/** One person on one line: the name, an arrow that opens the comment
 *  they wrote here, and what can be done. */
function Person({ person, note, comment, children }) {
  const [open, setOpen] = useState(false);
  const name = person.name || 'Citizen';
  return (
    <div className="convo-row">
      <div className="convo-row__line">
        <div className="convo-row__who">
          <div className="convo-row__names">
            <CitizenName className="convo-row__name" citizenId={person.citizen_id} name={name} />
            {comment && (
              <button
                type="button"
                className="convo-row__more"
                aria-expanded={open}
                aria-label={`${open ? 'Hide' : 'Show'} what ${name} wrote`}
                onClick={() => setOpen((v) => !v)}
              >
                <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
                  <path d="M3 4.5 6 7.5 9 4.5" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
              </button>
            )}
          </div>
          {note && <div className="convo-sub">{note}</div>}
        </div>
        <div className="convo-actions">{children}</div>
      </div>
      {open && comment && <div className="convo-row__comment">{comment}</div>}
    </div>
  );
}

const SHOWN_AT_FIRST = 8;

function InviteList({ surface, commentId, as, busy, act, full, seats, onClose }) {
  const identity = as.as_identity;
  const [query, setQuery] = useState('');
  const [found, setFound] = useState(null); // the server's last answer
  const [problem, setProblem] = useState(null);
  const [all, setAll] = useState(false);
  const asked = useRef(0);
  const noun = surface === 'poll' ? 'poll' : 'post';

  const load = useCallback(async (q) => {
    asked.current += 1;
    const turn = asked.current;
    const { data, error } = await fetchPeopleToInvite(surface, commentId, identity, q);
    if (turn !== asked.current) return; // a newer search is on its way
    if (error) {
      setProblem(typeof error === 'string' ? error : 'Could not load the list.');
      return;
    }
    setProblem(null);
    setFound({ ...data, q });
  }, [surface, commentId, identity]);

  // Two letters or more search, a moment after the last key; less shows
  // everyone who commented.
  const wanted = query.trim().length >= 2 ? query.trim() : '';
  const first = useRef(true);
  useEffect(() => {
    const wait = first.current ? 0 : 250;
    first.current = false;
    const t = setTimeout(() => load(wanted), wait);
    return () => clearTimeout(t);
  }, [wanted, load]);

  const run = async (action, body) => { await act(action, body); await load(wanted); };

  const people = found?.people || [];
  const others = found?.others || [];
  const searching = !!found?.q;
  const shown = all || searching ? people : people.slice(0, SHOWN_AT_FIRST);
  const hidden = people.length - shown.length;
  const beyond = (found?.total || 0) - people.length;

  const row = (p) => (
    <Person key={p.citizen_id} person={p} comment={p.comment} note={p.place}>
      {p.invited ? (
        <span className="convo-sub">Invited</span>
      ) : p.used ? (
        <span className="convo-sub">Invited before</span>
      ) : (
        <button
          type="button"
          className="convo-btn is-primary"
          disabled={busy || full}
          aria-label={`Invite ${p.name}`}
          onClick={() => run('invite', { ...as, citizen_id: p.citizen_id })}
        >
          Invite
        </button>
      )}
    </Person>
  );

  return (
    <div className="convo-invite">
      <div className="convo-invite__head">
        <b>Invite to this conversation</b>
        <button type="button" className="convo-link" onClick={onClose}>Done</button>
      </div>
      <input
        type="search"
        className="convo-search"
        placeholder="Search by name"
        aria-label="Search by name"
        autoComplete="off"
        maxLength={80}
        value={query}
        onChange={(e) => { setQuery(e.target.value); setAll(false); }}
      />
      {full && <div className="convo-sub convo-invite__note">Your {seats} seats are taken.</div>}
      {problem && <div className="convo-error" role="alert">{problem}</div>}
      {!found && !problem && <div className="convo-sub convo-invite__note">Loading…</div>}
      <div aria-live="polite">
        {people.length > 0 && <div className="convo-invite__group">Commented on this {noun}</div>}
        {shown.map(row)}
        {hidden > 0 && (
          <button type="button" className="convo-link is-block" onClick={() => setAll(true)}>
            Show {hidden} more
          </button>
        )}
        {hidden === 0 && beyond > 0 && (
          <div className="convo-sub convo-invite__note">{beyond} more. Search by name to find them.</div>
        )}
        {others.length > 0 && <div className="convo-invite__group">Others on CivicView</div>}
        {others.map(row)}
        {found && people.length === 0 && others.length === 0 && (
          <div className="convo-sub convo-invite__note">
            {searching
              ? 'No one found. A search finds people who have posted on CivicView. You can send anyone the link below.'
              : `Nobody else has commented on this ${noun} yet. Search by name, or send someone the link below.`}
          </div>
        )}
      </div>
      <CopyLink found={found} commentId={commentId} />
      <div className="convo-sub convo-invite__foot">
        They choose whether to join. Everyone can read the conversation either way.
      </div>
    </div>
  );
}

/** For anyone the search can't find: a link that opens this conversation
 *  with Ask to join. */
function CopyLink({ found, commentId }) {
  const [state, setState] = useState('idle'); // idle | copied | manual
  if (!found) return null;
  const url = conversationUrl(
    { official_id: found.official_id, post_id: found.post_id, poll_id: found.poll_id }, commentId,
  );
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(url);
      setState('copied');
      setTimeout(() => setState((s) => (s === 'copied' ? 'idle' : s)), 2500);
    } catch {
      setState('manual'); // no clipboard here: show it to copy by hand
    }
  };
  return (
    <div className="convo-share">
      <div className="convo-row__line">
        <div className="convo-sub">Not listed? Send them a link. They can ask to join from there.</div>
        <button type="button" className="convo-btn" onClick={copy}>{state === 'copied' ? 'Copied' : 'Copy link'}</button>
      </div>
      {state === 'manual' && (
        <input className="convo-search" readOnly value={url} aria-label="Link to this conversation" onFocus={(e) => e.target.select()} />
      )}
    </div>
  );
}

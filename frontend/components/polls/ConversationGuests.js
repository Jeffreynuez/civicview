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
 *     the list of people who commented here to invite.
 *
 * Everything shown comes from the comment's `conversation` (backend
 * services/conversations.py describe()); every change answers with the
 * new one, handed up through onChange. This file decides nothing about
 * who may do what.
 */

import { useCallback, useEffect, useState } from 'react';
import { conversationAction, fetchInviteList } from '../../lib/pagesApi';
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
      <Strip text={<><b>{c.my_by || 'Someone'} invited you to this conversation.</b> Everyone can read what you write.</>}>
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
        <Strip text="Asking shows your name to both sides, and nothing else. If one of them says yes, you can reply here.">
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
        <Person key={r.id} person={r} note={full ? `Your ${seats} seats are taken` : 'Uses 1 of your seats'}>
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
      {!inviting && mine.invited.map((g) => (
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
          + Invite someone who commented
        </button>
      ))}
    </div>
  );
}

function Person({ person, note, quote, children }) {
  return (
    <div className="convo-row">
      <div className="convo-row__who">
        <CitizenName className="convo-row__name" citizenId={person.citizen_id} name={person.name || 'Citizen'} />
        <div className="convo-sub">{quote ? `“${quote}”` : note}</div>
      </div>
      <div className="convo-actions">{children}</div>
    </div>
  );
}

function InviteList({ surface, commentId, as, busy, act, full, seats, onClose }) {
  const [people, setPeople] = useState(null);
  const [problem, setProblem] = useState(null);
  const identity = as.as_identity;

  const load = useCallback(async () => {
    const { data, error } = await fetchInviteList(surface, commentId, identity);
    if (error) {
      setProblem(typeof error === 'string' ? error : 'Could not load the list.');
      setPeople([]);
      return;
    }
    setProblem(null);
    setPeople(data.people || []);
  }, [surface, commentId, identity]);
  useEffect(() => { load(); }, [load]);

  const run = async (action, body) => { await act(action, body); await load(); };

  return (
    <div className="convo-invite">
      <div className="convo-invite__head">
        <b>Invite to this conversation</b>
        <button type="button" className="convo-link" onClick={onClose}>Done</button>
      </div>
      <div className="convo-sub">People who commented on this {surface === 'poll' ? 'poll' : 'post'}</div>
      {people === null && <div className="convo-sub">Loading…</div>}
      {problem && <div className="convo-error">{problem}</div>}
      {people !== null && !problem && people.length === 0 && (
        <div className="convo-sub">
          Nobody else can be invited right now. Anyone can open this {surface === 'poll' ? 'poll' : 'post'} and ask to join.
        </div>
      )}
      {(people || []).map((p) => (
        <Person key={p.citizen_id} person={p} quote={p.words}>
          {p.invited ? (
            <>
              <span className="convo-sub">Invited</span>
              <button type="button" className="convo-link" disabled={busy} onClick={() => run(`guests/${p.guest_id}/cancel`, as)}>
                Cancel
              </button>
            </>
          ) : (
            <button
              type="button"
              className="convo-btn is-primary"
              disabled={busy || full}
              onClick={() => run('invite', { ...as, citizen_id: p.citizen_id })}
            >
              Invite
            </button>
          )}
        </Person>
      ))}
      <div className="convo-sub convo-invite__foot">
        {full ? `Your ${seats} seats are taken. ` : ''}
        They choose whether to join. Everyone can read the conversation either way.
      </div>
    </div>
  );
}

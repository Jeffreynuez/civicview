'use client';

// CivicView. Copyright (c) 2026 Jeffrey De La Nuez. All rights reserved.
// Proprietary and confidential. See LICENSE at the repository root.

/*
 * The Conversations page (2026-12-29): one account's invitations, the
 * requests waiting for its answer, the conversations it is in and the
 * ones it asked to join. Three mounts, the same for every account:
 *   • Citizen dashboard, Conversations tab, with how many are waiting
 *     on the tab.
 *   • The Dashboard of an official's or a candidate's own page.
 *
 * What it shows and offers comes from GET /api/conversations/mine. The
 * answers use the same block as the conversation itself
 * (polls/ConversationGuests.js), so the two can't disagree.
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import { fetchMyConversations } from '../lib/pagesApi';
import { notificationLink, openDeepLink } from '../lib/deepLinks';
import { serverDate } from '../lib/serverTime';
import ConversationGuests, { WhoIsIn } from './polls/ConversationGuests';
import './ConversationsPanel.css';

const keyOf = (item) => `${item.surface}-${item.comment_id}`;

/** One account's conversations: { data, error, busy, load }. load() starts
 *  again from the top; load(offset) adds the next page. */
export function useMyConversations(identity) {
  const [state, setState] = useState({ data: null, error: null, busy: false });
  const asked = useRef(0);
  const load = useCallback(async (offset = 0) => {
    asked.current += 1;
    const turn = asked.current;
    setState((s) => ({ ...s, busy: true }));
    const { data, error } = await fetchMyConversations(identity, offset);
    if (turn !== asked.current) return; // a newer one is on its way
    setState((s) => {
      if (error) return { ...s, busy: false, error: typeof error === 'string' ? error : 'Could not load your conversations.' };
      if (!offset || !s.data) return { data, error: null, busy: false };
      // A reply since the last page can push one down onto this one.
      const have = new Set(s.data.conversations.map(keyOf));
      const conversations = [...s.data.conversations, ...data.conversations.filter((i) => !have.has(keyOf(i)))];
      return { data: { ...data, conversations }, error: null, busy: false };
    });
  }, [identity]);
  return { ...state, load };
}

/**
 * talks: useMyConversations(). atFirst: how many of "Your conversations"
 * before "Show more". onOpen: runs before a conversation opens, for a
 * dashboard that lies over the page.
 */
export default function ConversationsPanel({ talks, atFirst = 20, onOpen }) {
  const { data, error, busy, load } = talks;
  const [shown, setShown] = useState(atFirst);
  if (!data) {
    return error ? (
      <div className="convos-note" role="alert">
        {error} <button type="button" className="convo-link" onClick={() => load()}>Try again</button>
      </div>
    ) : <div className="convos-note">Loading…</div>;
  }

  // One waiting for an answer is shown there, not twice.
  const above = new Set(data.requests.map(keyOf));
  const rest = data.conversations.filter((i) => !above.has(keyOf(i)));
  const more = rest.length > shown || data.next_offset != null;
  const showMore = () => {
    if (rest.length <= shown && data.next_offset != null) load(data.next_offset);
    setShown((n) => n + 20);
  };
  const group = (title, items, answer) => items.length > 0 && (
    <section className="convos-group" aria-label={title}>
      <h3 className="convos-group__title">{title}</h3>
      {items.map((item) => (
        <Conversation key={keyOf(item)} item={item} onOpen={onOpen}>
          {answer && (
            <ConversationGuests
              surface={item.surface}
              commentId={item.comment_id}
              conversation={item.conversation}
              onChange={() => load()}
            />
          )}
        </Conversation>
      ))}
    </section>
  );

  return (
    <div className="convos">
      {error && <div className="convos-note" role="alert">{error}</div>}
      {group('Invitations', data.invitations, true)}
      {group('Requests to join', data.requests, true)}
      {group('Your conversations', rest.slice(0, shown), false)}
      {more && (
        <button type="button" className="convo-btn convos-more" disabled={busy} onClick={showMore}>
          {busy ? 'Loading…' : 'Show more'}
        </button>
      )}
      {group('You asked to join', data.asked, true)}
      {!data.invitations.length && !data.requests.length && !data.conversations.length && !data.asked.length && (
        <div className="convos-note">
          No conversations yet. When someone replies to your comment, or you reply to someone, you&apos;ll find it here.
        </div>
      )}
    </div>
  );
}

/** One conversation: what it is on, the comment that started it, the
 *  last reply and who is in it. Tap to open it. */
function Conversation({ item, onOpen, children }) {
  const link = notificationLink('reply', {
    official_id: item.official_id,
    post_id: item.post_id,
    poll_id: item.poll_id,
    conversation: keyOf(item),
  });
  const open = (e) => {
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return; // a new tab or window
    e.preventDefault();
    onOpen?.();
    openDeepLink(link);
  };
  return (
    <div className="convos-card">
      <a className="convos-card__main" href={link} onClick={open}>
        <span className="convos-card__top">
          <span className="convos-card__about">On &ldquo;{item.about || `a ${item.surface}`}&rdquo;</span>
          <span className="convos-card__when">{when(item.last_at)}</span>
        </span>
        <span className="convos-card__comment"><b>{item.comment_name || 'Citizen'}:</b> {item.comment}</span>
        {item.last_words && (
          <span className="convos-card__last">
            <b>{item.last_name || 'Citizen'}:</b> {item.last_words}
            {item.reply_count > 1 && <span className="convos-card__count"> · {item.reply_count} replies</span>}
          </span>
        )}
        <WhoIsIn people={item.conversation.people} plain />
      </a>
      {children}
    </div>
  );
}

function when(iso) {
  const d = iso ? serverDate(iso) : null;
  if (!d || Number.isNaN(d.getTime())) return '';
  const s = (Date.now() - d.getTime()) / 1000;
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  if (s < 7 * 86400) return `${Math.floor(s / 86400)}d ago`;
  return d.toLocaleDateString();
}

/** The whole thing for an official or a candidate, in their page's
 *  Dashboard. frame(title, body) draws the card around it. */
export function OwnerConversations({ identity, frame }) {
  const talks = useMyConversations(identity);
  const { load } = talks;
  useEffect(() => { load(); }, [load]);
  const waiting = talks.data?.waiting || 0;
  return frame(
    waiting ? `Conversations: ${waiting} waiting for you` : 'Conversations',
    <ConversationsPanel talks={talks} atFirst={3} />,
  );
}

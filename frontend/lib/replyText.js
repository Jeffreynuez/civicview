// CivicView. Copyright (c) 2026 Jeffrey De La Nuez. All rights reserved.
// Proprietary and confidential. See LICENSE at the repository root.

/**
 * What a reply's bell row says after the replier's name. One place, so
 * the bell, the dashboard's Recent activity and the activity archive
 * agree with the push title (services/notifications_inapp.py,
 * push_reply). relation 'conversation': the person is in the
 * conversation but did not write the comment it hangs under, like the
 * owner of the post. Rows from before 2026-12-28 have no relation.
 */
export function replyPhrase(payload) {
  return payload?.relation === 'conversation'
    ? 'replied in your conversation'
    : 'replied to your comment';
}

/** The bell's kinds about conversations: replies and guests (2026-12-28). */
export const CONVERSATION_KINDS = ['reply', 'guest_request', 'guest_accepted', 'guest_invite'];

/**
 * One conversation notice as { who, text, latest }: who is shown in
 * bold, text after it; latest, on a row that stands for several replies,
 * is who wrote the words it quotes. Unread replies in one conversation share a row, and so do
 * unread requests to join, with how many in payload.count. The push says
 * the same (push_reply and guest_push_text on the server). null for any
 * other kind.
 */
export function conversationNotice(kind, payload) {
  const p = payload || {};
  const count = Number(p.count) || 1;
  const name = p.name || 'Someone';
  switch (kind) {
    case 'reply':
      return count > 1
        ? { who: `${count} new replies`, text: 'in your conversation', latest: p.replier_name || null }
        : { who: p.replier_name || 'Someone', text: replyPhrase(p) };
    case 'guest_request':
      return { who: count > 1 ? `${count} people` : name, text: 'asked to join your conversation' };
    case 'guest_accepted':
      return { who: "You're in:", text: `${name} accepted your request` };
    case 'guest_invite':
      return { who: name, text: 'invited you to a conversation' };
    default:
      return null;
  }
}

/** 'open' while an invitation can still be answered, else how it ended. */
export function inviteState(payload, now = Date.now()) {
  const p = payload || {};
  if (p.state !== 'open') return p.state || 'closed';
  const ends = Date.parse(/[zZ]|[+-]\d\d:?\d\d$/.test(p.expires_at || '') ? p.expires_at : `${p.expires_at}Z`);
  return Number.isFinite(ends) && ends <= now ? 'closed' : 'open';
}

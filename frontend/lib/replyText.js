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

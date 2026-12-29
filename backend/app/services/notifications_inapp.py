# CivicView — Copyright (c) 2026 Jeffrey De La Nuez. All rights reserved.
# Proprietary and confidential. See LICENSE at the repository root.

"""
In-app notification service — Phase 5 MVP.

Emits notifications into the Notification table when something happens
that one specific user (the "recipient") should know about. The
recipient could be a citizen, rep, or candidate; the table is keyed
polymorphically on (recipient_kind, recipient_id).

Scope today:
  • Reply notifications — when someone replies to your top-level
    comment, you get a notification. Authored by the rep, candidate,
    or another citizen; recipient is whichever identity authored the
    parent comment. Since 2026-12-28 everyone else in the conversation
    under that comment gets one too (services/conversations.py
    people_in), so the owner of the post or poll hears about it when the
    commenter writes back. Unread replies in one conversation share one
    row, and one phone notification that updates.
  • Guest replies (2026-12-28): a request to join, a request accepted
    and an invitation (emit_guest_*). Nobody is told about a no.

Scope extension (Task #105, 2026-06-10):
  • Tracked-official content notifications — when an official the
    citizen tracks publishes a post (optionally with a poll), every
    tracking citizen gets a kind='tracked_post' notification. The
    "subscription model" the MVP was waiting on turned out to already
    exist: TrackedOfficial.

Scope extension (phone notifications, 2026-10-17):
  • Every kind obeys the citizen's notification settings list
    (services/alert_settings.py): a row can send the bell and a push,
    the bell only, or nothing. Muted officials (My Tracked) get no bell
    row or push for their posts, polls and events.
  • Replies on citizen polls notify too (they created nothing before),
    and replies push to citizens' phones after the moderation screen
    (never to reps or candidates: Jeffrey, 2026-07-26).
  • Event alerts follow the Events row (on by default) instead of each
    official's on_event switch.
  • Poll results: services/poll_results.py. Bill updates:
    services/bill_updates.py.

Out-of-scope still:
  • Mentions (needs an @-parser).
  • Web push (needs a service worker + permission flow).

The frontend polls /api/notifications periodically — see the
Navbar bell.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy.orm import Session

from app.models.pages import Notification, PostComment, TrackedOfficial
from app.services import conversations


logger = logging.getLogger(__name__)


def _truncate(s: Optional[str], n: int = 120) -> str:
    if not s:
        return ""
    s = s.strip()
    return s if len(s) <= n else (s[: n - 1].rstrip() + "…")


def _identity_reply_alerts_enabled(
    db: Session, recipient_kind: str, recipient_id: int,
) -> bool:
    """Reply-alerts switch for a rep/candidate recipient (Task #23).
    Default ON: only an explicit reply_alerts=False in the identity's
    notification_prefs_json silences reply notifications. Any lookup
    failure fails OPEN (notify) — never lose a notification to a
    prefs read error."""
    from app.models.pages import CandidateAccount, RepAccount

    try:
        model = RepAccount if recipient_kind == "rep" else CandidateAccount
        blob = (
            db.query(model.notification_prefs_json)
            .filter(model.id == recipient_id)
            .scalar()
        )
        if not blob:
            return True
        prefs = json.loads(blob)
        return prefs.get("reply_alerts", True) is not False
    except Exception:
        return True


# payload["relation"] on a reply's bell row for someone who is in the
# conversation but did not write the comment it hangs under. Absent
# means "replied to your comment" (and is what every older row has).
IN_CONVERSATION = "conversation"


def emit_reply_notification(
    db: Session,
    *,
    reply: PostComment,
    parent: PostComment,
    replier_display_name: str,
    official_id: str,
    poll_id: Optional[int] = None,
) -> Optional[Notification]:
    """Create a notification for the author of `parent` because
    `reply` was just posted. Returns None when there's no recipient
    to notify (e.g. the parent was authored by the same person now
    replying — common when the rep replies to their own pinned
    comment) or when the parent has no identifiable author.

    The replier and the recipient can be different identity kinds —
    e.g. a rep replying to a citizen's comment notifies the citizen,
    a citizen replying to the rep's comment notifies the rep.

    A reply on a citizen poll (2026-10-17) passes the PollComment pair
    and poll_id; its payload carries poll_id instead of post_id. A
    citizen whose Replies setting is Off gets no bell row.
    """
    return _reply_bell_row(
        db, recipient=conversations.author_of(parent), reply=reply, parent=parent,
        replier_display_name=replier_display_name, official_id=official_id, poll_id=poll_id,
    )


def emit_conversation_notifications(
    db: Session,
    *,
    reply: PostComment,
    parent: PostComment,
    replier_display_name: str,
    official_id: str,
    poll_id: Optional[int] = None,
) -> list:
    """A bell row for everyone in the conversation under `parent`
    except the person who just wrote `reply` (2026-12-28). Before this
    only the parent comment's author was told, so when they wrote back
    the owner of the post or poll never heard about it.

    In the conversation means the author of the comment itself, anyone
    with a reply under it that is still up, and guests who joined, even
    if they have not replied yet; not someone who left or was removed.
    An owner who has not replied is not in it yet: a comment, or a
    second message under your own comment, does not ring the owner's
    bell, so a busy page stays quiet. Each recipient's own Replies
    setting still decides."""
    author = conversations.author_of(parent)
    model = type(parent)
    earlier = (
        db.query(model.citizen_id, model.author_rep_id, model.author_candidate_id)
        .filter(model.parent_comment_id == parent.id,
                model.id != reply.id,
                model.deleted_at.is_(None))
        .distinct()
        .all()
    )
    others = [who for who in conversations.people_in(db, parent, earlier) if who != author]
    context = {
        "reply": reply, "parent": parent, "replier_display_name": replier_display_name,
        "official_id": official_id, "poll_id": poll_id,
    }
    notes = [_reply_bell_row(db, recipient=author, **context)]
    notes += [_reply_bell_row(db, recipient=who, relation=IN_CONVERSATION, **context) for who in others]
    return [n for n in notes if n is not None]


def _reply_bell_row(
    db: Session,
    *,
    recipient: Optional[tuple],
    reply: PostComment,
    parent: PostComment,
    replier_display_name: str,
    official_id: str,
    poll_id: Optional[int] = None,
    relation: Optional[str] = None,
) -> Optional[Notification]:
    """One reply's bell row for one recipient, or None when there is
    nobody to tell or their settings say no."""
    if recipient is None:
        return None
    # Don't notify yourself — the rep replying to their own pinned
    # top-level comment shouldn't spam their own bell.
    if recipient == conversations.author_of(reply):
        return None
    if not _wants_reply_bell(db, *recipient):
        return None

    key = conversations.conversation_key(parent)
    payload = {
        "comment_id": reply.id,
        "parent_comment_id": parent.id,
        "conversation": key,
        "official_id": official_id,
        "replier_name": replier_display_name,
        "preview": _truncate(reply.body, 120),
        "count": 1,
    }
    if poll_id is not None:
        payload["poll_id"] = poll_id
    else:
        payload["post_id"] = reply.post_id
    if relation is not None:
        payload["relation"] = relation
    return _add_or_group(db, recipient, "reply", key, payload)


def _wants_reply_bell(db: Session, recipient_kind: str, recipient_id: int) -> bool:
    """Whether this person's own Replies setting lets a conversation
    ring their bell. Reps and candidates can turn reply notifications
    off entirely (reply_alerts=False, Task #23): a busy official can get
    a lot of replies. A missing or corrupt prefs blob counts as on."""
    if recipient_kind in ("rep", "candidate"):
        return _identity_reply_alerts_enabled(db, recipient_kind, recipient_id)
    from app.services import alert_settings
    return bool(alert_settings.wanting(db, [recipient_id], "replies", alert_settings.BELL))


def _unread_row(db: Session, recipient: tuple, kind: str, key: str) -> Optional[Notification]:
    """This person's unread, uncleared bell row of this kind about this
    conversation. Its payload carries the conversation's key."""
    return (
        db.query(Notification)
        .filter(
            Notification.recipient_kind == recipient[0],
            Notification.recipient_id == recipient[1],
            Notification.kind == kind,
            Notification.read_at.is_(None),
            Notification.cleared_at.is_(None),
            Notification.payload_json.contains(f'"conversation": "{key}"', autoescape=True),
        )
        .order_by(Notification.id.desc())
        .with_for_update()
        .first()
    )


def _loads(n: Notification) -> dict:
    try:
        val = json.loads(n.payload_json or "{}")
    except (ValueError, TypeError):
        return {}
    return val if isinstance(val, dict) else {}


def _add_or_group(db: Session, recipient: tuple, kind: str, key: str, payload: dict) -> Notification:
    """One unread row per conversation and kind (2026-12-28): a new
    event updates the row that is still unread, counts up and moves it
    to the top, instead of adding another. Once it is read or cleared,
    the next event starts a new row. Commits."""
    n = _unread_row(db, recipient, kind, key)
    if n is None:
        n = Notification(recipient_kind=recipient[0], recipient_id=recipient[1], kind=kind)
        db.add(n)
    else:
        before = _loads(n)
        if "guest_ids" in payload:
            ids = [i for i in before.get("guest_ids") or [] if i not in payload["guest_ids"]]
            payload["guest_ids"] = ids + payload["guest_ids"]
            payload["count"] = len(payload["guest_ids"])
        else:
            payload["count"] = int(before.get("count") or 1) + 1
        n.created_at = datetime.utcnow()
    n.payload_json = json.dumps(payload, ensure_ascii=False)
    db.commit()
    db.refresh(n)
    return n


# ── Guests in a conversation (2026-12-28) ────────────────────────────
# Rules: services/conversations.py. All three follow the Replies
# setting, and like replies they push to citizens only.

def _guest_payload(talk, name: str) -> dict:
    p = {
        "conversation": talk.key,
        "parent_comment_id": talk.parent.id,
        "official_id": talk.page_id or "",
        "name": name,
        # The comment the conversation is about, which is public.
        "preview": _truncate(talk.parent.body, 120),
    }
    if talk.surface == conversations.POLL:
        p["poll_id"] = talk.parent.poll_id
    else:
        p["post_id"] = talk.parent.post_id
    return p


def emit_guest_request(db: Session, talk, row, name: str) -> list:
    """Tell both sides someone asked to join. Unread requests in one
    conversation share one row per person told."""
    notes = []
    for who in talk.hosts():
        if _wants_reply_bell(db, *who):
            payload = {**_guest_payload(talk, name), "guest_ids": [row.id], "count": 1}
            notes.append(_add_or_group(db, who, "guest_request", talk.key, payload))
    return notes


def settle_guest_request(db: Session, talk, guest_id: int, side: Optional[str] = None) -> None:
    """A request was accepted or withdrawn, or one side said "Not now":
    take it out of the unread rows about it (that side's only, when side
    is given), and mark a row with nothing left to answer read."""
    for who in talk.hosts(side):
        n = _unread_row(db, who, "guest_request", talk.key)
        if n is None:
            continue
        p = _loads(n)
        left = [i for i in p.get("guest_ids") or [] if i != guest_id]
        if left:
            if p.get("guest_ids", [])[-1:] == [guest_id]:
                p["name"] = _guest_name(db, left[-1]) or p.get("name")
            p["guest_ids"], p["count"] = left, len(left)
            n.payload_json = json.dumps(p, ensure_ascii=False)
        else:
            n.read_at = datetime.utcnow()
    db.commit()


def _guest_name(db: Session, guest_id: int) -> Optional[str]:
    from app.models.pages import CitizenAccount, ConversationGuest

    return (
        db.query(CitizenAccount.display_name)
        .join(ConversationGuest, ConversationGuest.citizen_id == CitizenAccount.id)
        .filter(ConversationGuest.id == guest_id)
        .scalar()
    )


def emit_guest_accepted(db: Session, talk, row, name: str) -> Optional[Notification]:
    """Tell the person who asked that `name` said yes."""
    if not _wants_reply_bell(db, "citizen", row.citizen_id):
        return None
    return _add_or_group(db, ("citizen", row.citizen_id), "guest_accepted", talk.key, _guest_payload(talk, name))


def emit_guest_invite(db: Session, talk, row, name: str) -> Optional[Notification]:
    """Tell someone `name` invited them. The bell row carries Join and
    No thanks until it is answered, taken back (settle_guest_invite) or
    past expires_at."""
    if not _wants_reply_bell(db, "citizen", row.citizen_id):
        return None
    expires = row.status_at + timedelta(days=conversations.LAPSE_DAYS)
    payload = {**_guest_payload(talk, name), "state": "open", "expires_at": expires.isoformat()}
    return _add_or_group(db, ("citizen", row.citizen_id), "guest_invite", talk.key, payload)


def settle_guest_invite(db: Session, talk, citizen_id: int, state: str) -> None:
    """The invitation was answered or taken back: its bell rows, read or
    not, stop offering Join. state: 'joined' | 'declined' | 'closed'."""
    rows = (
        db.query(Notification)
        .filter(
            Notification.recipient_kind == "citizen",
            Notification.recipient_id == citizen_id,
            Notification.kind == "guest_invite",
            Notification.payload_json.contains(f'"conversation": "{talk.key}"', autoescape=True),
        )
        .all()
    )
    for n in rows:
        p = _loads(n)
        if p.get("state") != "open":
            continue
        p["state"] = state
        n.payload_json = json.dumps(p, ensure_ascii=False)
        n.read_at = n.read_at or datetime.utcnow()
    db.commit()


def guest_push_text(kind: str, p: dict) -> Optional[tuple]:
    """(title, neutral title) for a guest notice's push. The bell says
    the same (frontend/lib/replyText.js)."""
    name = p.get("name") or "Someone"
    if kind == "guest_request":
        n = int(p.get("count") or 1)
        if n > 1:
            return f"{n} people asked to join your conversation", "New requests to join your conversation"
        return f"{name} asked to join your conversation", "New request to join your conversation"
    if kind == "guest_accepted":
        return f"You're in: {name} accepted your request", "Your request to join was accepted"
    if kind == "guest_invite":
        return f"{name} invited you to a conversation", "You're invited to a conversation"
    return None


def push_guest_note(db: Session, notification_id: int) -> int:
    """The phone push for a guest notice's bell row. Citizens only, under
    their Replies setting and quiet hours. A row that was already read or
    settled is not pushed. Returns devices sent."""
    from app.services import alert_settings
    from app.services.push_service import push_to_citizens

    n = db.get(Notification, notification_id)
    if n is None or n.recipient_kind != "citizen" or n.read_at is not None:
        return 0
    p = _loads(n)
    text = guest_push_text(n.kind, p)
    if text is None or not alert_settings.wanting(db, [n.recipient_id], "replies", alert_settings.PUSH):
        return 0
    data = {"kind": n.kind, "official_id": p.get("official_id") or "",
            "conversation": p.get("conversation") or ""}
    for field in ("poll_id", "post_id"):
        if p.get(field):
            data[field] = p[field]
    return push_to_citizens(
        db, [n.recipient_id], title=text[0], body=p.get("preview") or "",
        data=data, channel="replies", official_name=p.get("name"),
        notification_ids={n.recipient_id: n.id}, timing=False,
        tag=f"{n.kind}-{p.get('conversation')}", public_title=text[1],
    )


def push_guest_note_bg(notification_id: int) -> None:
    """BackgroundTasks entrypoint for push_guest_note; owns its session
    and swallows errors (the change itself is already saved)."""
    from app.db import SessionLocal

    db = SessionLocal()
    try:
        push_guest_note(db, notification_id)
    except Exception:
        db.rollback()
        logger.exception("guest notice push failed (notification=%s)", notification_id)
    finally:
        db.close()


_REPLY_CONTENT = {"post_comment", "poll_comment"}


def push_reply(db: Session, notification_id: int, content_type: str, comment_id: Optional[int] = None) -> int:
    """The phone push for a reply's bell row (2026-10-17). Citizens only:
    reps and candidates get no reply pushes (Jeffrey, 2026-07-26). Runs
    as a background task after the moderation screen, so a reply the
    screen flags, or one already hidden or deleted, is not pushed (its
    bell row stays). Follows the Replies row's push setting and quiet
    hours, not the daily or weekly summary setting. Returns devices sent.

    comment_id is the reply this push is about: the bell row is shared by
    the unread replies in one conversation, and a newer one may already
    be on it. The push is tagged by conversation, so on the phone a newer
    reply replaces the older notification instead of stacking."""
    from app.models.pages import ContentModerationVerdict, PollComment
    from app.services import alert_settings
    from app.services.push_service import push_to_citizens

    if content_type not in _REPLY_CONTENT:
        return 0
    n = db.get(Notification, notification_id)
    if n is None or n.recipient_kind != "citizen" or n.kind != "reply":
        return 0
    p = _loads(n)
    comment_id = comment_id or p.get("comment_id")
    model = PostComment if content_type == "post_comment" else PollComment
    comment = db.get(model, comment_id) if comment_id else None
    if comment is None or getattr(comment, "deleted_at", None) is not None or getattr(comment, "hide_reason", None):
        return 0
    decision = (
        db.query(ContentModerationVerdict.decision)
        .filter(ContentModerationVerdict.content_type == content_type,
                ContentModerationVerdict.content_id == comment_id)
        .order_by(ContentModerationVerdict.id.desc())
        .limit(1)
        .scalar()
    )
    if decision in _FLAGGED:
        logger.info("reply push held back: %s=%s moderation %s", content_type, comment_id, decision)
        return 0
    if not alert_settings.wanting(db, [n.recipient_id], "replies", alert_settings.PUSH):
        return 0
    name = comment.citizen_display_name or "Someone"
    words = _truncate(comment.body, 120)
    key = p.get("conversation")
    data = {"kind": "reply", "official_id": p.get("official_id") or ""}
    if key:
        data["conversation"] = key
    if p.get("poll_id"):
        data["poll_id"] = p["poll_id"]
    elif p.get("post_id"):
        data["post_id"] = p["post_id"]
    in_conversation = p.get("relation") == IN_CONVERSATION
    count = int(p.get("count") or 1)
    if count > 1:
        title, public = f"{count} new replies in your conversation", "New replies in your conversation"
        words = f"{name}: {words}"
    elif in_conversation:
        title, public = f"{name} replied in your conversation", "New reply in your conversation"
    else:
        # The neutral line names nobody; None is the channel's own.
        title, public = f"{name} replied to your comment", None
    return push_to_citizens(
        db, [n.recipient_id], title=title, body=words,
        data=data, channel="replies", official_name=name,
        notification_ids={n.recipient_id: n.id}, timing=False,
        tag=f"reply-{key}" if key else None, public_title=public,
    )


def push_reply_bg(notification_id: int, content_type: str, comment_id: Optional[int] = None) -> None:
    """BackgroundTasks entrypoint for push_reply; owns its session and
    swallows errors (the reply has already landed)."""
    from app.db import SessionLocal

    db = SessionLocal()
    try:
        push_reply(db, notification_id, content_type, comment_id)
    except Exception:
        db.rollback()
        logger.exception("reply push failed (notification=%s)", notification_id)
    finally:
        db.close()


def _tracker_audience(db: Session, official_id: str, row: str) -> tuple:
    """(every citizen tracking the page, those who get a bell row, those
    who get a push) for one official's post or event. Tracking that
    ended at the archive is left out; so is anyone who muted the
    official in My Tracked or turned the row off."""
    from sqlalchemy import func as _f

    from app.services import alert_settings

    rows = (
        db.query(TrackedOfficial.tracker_id, TrackedOfficial.prefs_json)
        .filter(
            TrackedOfficial.tracker_kind == "citizen",
            _f.lower(TrackedOfficial.official_key) == (official_id or "").lower(),
            TrackedOfficial.ended_at.is_(None),
        )
        .all()
    )
    everyone = [tid for tid, _blob in rows]
    unmuted = alert_settings.unmuted_trackers(rows)
    bell = alert_settings.wanting(db, unmuted, row, alert_settings.BELL)
    push = alert_settings.wanting(db, unmuted, row, alert_settings.PUSH) & bell
    return everyone, [t for t in unmuted if t in bell], [t for t in unmuted if t in push]


def emit_tracked_content_notifications(
    db: Session,
    *,
    official_id: str,
    official_name: str,
    post_id: int,
    preview: str,
    has_poll: bool,
) -> int:
    """Fan a kind='tracked_post' notification out to every citizen
    tracking `official_id`. Single bulk insert + one commit. Returns
    the number of notifications created.

    Called from a BackgroundTask after create_post commits, with its
    own session — fan-out cost never rides on the posting rep's
    request latency."""
    # Case-insensitive key match (2026-07-25): the frontend lowercases
    # official keys (officialKey()), while page official_ids come from
    # the DB verbatim. lower() both sides so tracking can never miss on
    # case. Muted officials and the Officials row (2026-10-17) decide
    # who gets the bell row and who the push.
    _everyone, bell_ids, push_ids = _tracker_audience(db, official_id, "officials")
    payload = json.dumps(
        {
            "official_id": official_id,
            "official_name": official_name,
            "post_id": post_id,
            "preview": _truncate(preview, 120),
            "has_poll": bool(has_poll),
        },
        ensure_ascii=False,
    )
    rows = [
        Notification(
            recipient_kind="citizen",
            recipient_id=tid,
            kind="tracked_post",
            payload_json=payload,
        )
        for tid in bell_ids
    ]
    db.add_all(rows)
    db.flush()  # assigns ids; read them now, before commit expires the rows
    notification_ids = {n.recipient_id: n.id for n in rows}
    db.commit()
    logger.info(
        "tracked_post fan-out: official=%s post=%s -> %d citizens",
        official_id, post_id, len(rows),
    )
    # Device-push mirror (v1 push scope: tracked activity only). Runs
    # in the same background session AFTER the in-app rows commit;
    # push_tracked_post never raises, so a push/FCM problem cannot
    # disturb the bell notifications above.
    from app.services.push_service import push_tracked_post

    # No push for a post the moderation screen flagged, or one already
    # hidden or deleted (2026-10-16). The bell rows above stay: the
    # post is still on the page, and the screen hides nothing yet.
    held_back = push_held_back(db, post_id)
    if held_back:
        logger.info("tracked_post push held back: post=%s %s", post_id, held_back)
        return len(rows)

    # Each tracker's own bell row id rides on their push, so tapping
    # it marks that row read (2026-10-16).
    # Signed-out phones tracking the page still get it (anon_key), so
    # this runs even when no signed-in tracker wants a push.
    push_tracked_post(
        db,
        push_ids,
        official_id=official_id,
        official_name=official_name,
        post_id=post_id,
        preview=_truncate(preview, 120),
        has_poll=has_poll,
        notification_ids=notification_ids,
    )
    return len(rows)


_FLAGGED = ("flag", "auto_hide")


def push_held_back(db: Session, post_id: int) -> Optional[str]:
    """Why a post must not be pushed, or None. Reads the moderation
    verdicts recorded for the post and its poll (moderation runs before
    the fan-out, routers/pages.create_post); a post with no verdict, or
    only a 'skipped' one (AI unavailable), is pushed."""
    from app.models.pages import ContentModerationVerdict, Poll, Post

    post = db.get(Post, post_id)
    if post is None or post.deleted_at is not None:
        return "deleted"
    if post.hide_reason:
        return "hidden"
    targets = [("post", post_id)]
    poll_id = db.query(Poll.id).filter(Poll.post_id == post_id).scalar()
    if poll_id:
        targets.append(("poll", poll_id))
    for content_type, content_id in targets:
        decision = (
            db.query(ContentModerationVerdict.decision)
            .filter(ContentModerationVerdict.content_type == content_type,
                    ContentModerationVerdict.content_id == content_id)
            .order_by(ContentModerationVerdict.id.desc())
            .limit(1)
            .scalar()
        )
        if decision in _FLAGGED:
            return f"moderation {decision} ({content_type})"
    return None


def emit_tracked_event_notifications(
    db: Session,
    *,
    official_id: str,
    official_name: str,
    event_id: int,
    title: str,
    start_at: str,
    location: Optional[str],
) -> int:
    """Fan a kind='tracked_event' notification out to citizens who
    track `official_id`. Since 2026-10-17 (Jeffrey) the Events row of
    the notification settings decides it, on for everyone by default,
    and "Mute" in My Tracked silences one official; each official's old
    on_event switch is no longer read. The push follows the "Push
    alerts" timing like a post. Bound devices only: signed-out phones
    get officials' posts and polls, not events."""
    everyone, opted, push_ids = _tracker_audience(db, official_id, "events")
    if not opted:
        logger.info(
            "tracked_event fan-out: official=%s event=%s -> 0 of %d tracker(s) "
            "(muted or Events off)",
            official_id, event_id, len(everyone),
        )
        return 0
    payload = json.dumps(
        {
            "official_id": official_id,
            "official_name": official_name,
            "event_id": event_id,
            "preview": _truncate(title, 120),
            "start_at": start_at,
            "location": location or None,
        },
        ensure_ascii=False,
    )
    notif_rows = [
        Notification(
            recipient_kind="citizen",
            recipient_id=tid,
            kind="tracked_event",
            payload_json=payload,
        )
        for tid in opted
    ]
    db.add_all(notif_rows)
    db.flush()
    notification_ids = {n.recipient_id: n.id for n in notif_rows}
    db.commit()
    logger.info(
        "tracked_event fan-out: official=%s event=%s -> %d of %d tracker(s)",
        official_id, event_id, len(notif_rows), len(everyone),
    )
    from app.services.push_service import push_tracked_event

    push_tracked_event(
        db, push_ids,
        official_id=official_id,
        official_name=official_name,
        event_id=event_id,
        title=_truncate(title, 120),
        start_at=start_at,
        location=location,
        notification_ids=notification_ids,
    )
    return len(notif_rows)


def emit_tracked_event_notifications_bg(
    official_id: str,
    official_name: str,
    event_id: int,
    title: str,
    start_at: str,
    location: Optional[str],
) -> None:
    """BackgroundTasks entrypoint — owns its session, swallows errors
    (a failed courtesy notification must never surface to the event
    author)."""
    from app.db import SessionLocal

    db = SessionLocal()
    try:
        emit_tracked_event_notifications(
            db,
            official_id=official_id,
            official_name=official_name,
            event_id=event_id,
            title=title,
            start_at=start_at,
            location=location,
        )
    except Exception:
        db.rollback()
        logger.exception("tracked_event fan-out failed (official=%s)", official_id)
    finally:
        db.close()


def emit_tracked_content_notifications_bg(
    official_id: str,
    official_name: str,
    post_id: int,
    preview: str,
    has_poll: bool,
) -> None:
    """BackgroundTasks entrypoint — owns its session, swallows errors
    (a failed courtesy notification must never surface to the poster)."""
    from app.db import SessionLocal

    db = SessionLocal()
    try:
        emit_tracked_content_notifications(
            db,
            official_id=official_id,
            official_name=official_name,
            post_id=post_id,
            preview=preview,
            has_poll=has_poll,
        )
    except Exception:
        db.rollback()
        logger.exception("tracked_post fan-out failed (official=%s)", official_id)
    finally:
        db.close()


def emit_moderation_hidden(db: Session, *, target, kind: str) -> Optional[Notification]:
    """Tell the author that moderation hid their post, comment or poll,
    with a way to appeal it (2026-10-26). Called when an admin hides
    content and when the trusted-report threshold auto-hides it; a
    "Keep hidden" on content already hidden sends nothing new.

    Always a bell row, whatever the author's alert settings: this is
    about their own account, like a sign-in notice. No push. The row
    carries no reporter or admin identity. The caller commits.

    For a rep or a candidate the payload names their own page, whose
    dashboard lists hidden content; a citizen's opens their dashboard."""
    from app.models.pages import CandidateAccount, RepAccount
    from app.services.moderation import APPEALABLE_HIDE_REASONS, content_author, target_state

    author = content_author(target, kind)
    if author is None:
        return None
    state = target_state(target, kind)
    if state not in APPEALABLE_HIDE_REASONS:
        return None
    recipient_kind, recipient_id = author
    body = getattr(target, "body", None) or getattr(target, "question", None)
    payload = {
        "target_kind": kind,
        "target_id": target.id,
        "hide_reason": state,
        "preview": _truncate(body, 120),
    }
    if recipient_kind == "rep":
        acct = db.get(RepAccount, recipient_id)
        if acct is not None and acct.official_id:
            payload["page_id"] = acct.official_id
    elif recipient_kind == "candidate":
        acct = db.get(CandidateAccount, recipient_id)
        if acct is not None and acct.candidate_id:
            payload["page_id"] = acct.candidate_id
    n = Notification(
        recipient_kind=recipient_kind,
        recipient_id=recipient_id,
        kind="moderation_hidden",
        payload_json=json.dumps(payload, ensure_ascii=False),
    )
    db.add(n)
    return n


def list_for_recipient(
    db: Session, *, recipient_kind: str, recipient_id: int,
    limit: int = 50, unread_only: bool = False,
    include_cleared: bool = False, offset: int = 0,
    kind: Optional[str] = None,
) -> list[Notification]:
    """Most-recent-first notifications for one (kind, id) pair.
    Cleared rows are hidden by default (bell view); the dashboard
    archive passes include_cleared=True for full history, plus
    offset pagination and an optional kind filter ('reply' is the
    archive's replies-received view)."""
    q = (
        db.query(Notification)
        .filter(
            Notification.recipient_kind == recipient_kind,
            Notification.recipient_id == recipient_id,
        )
    )
    if not include_cleared:
        q = q.filter(Notification.cleared_at.is_(None))
    if unread_only:
        q = q.filter(Notification.read_at.is_(None))
    if kind:
        q = q.filter(Notification.kind == kind)
    q = q.order_by(Notification.created_at.desc())
    if offset:
        q = q.offset(offset)
    return q.limit(limit).all()


def unread_count_for(
    db: Session, *, recipient_kind: str, recipient_id: int,
) -> int:
    """O(1)-friendly count of unread for the bell badge."""
    return (
        db.query(Notification)
        .filter(
            Notification.recipient_kind == recipient_kind,
            Notification.recipient_id == recipient_id,
            Notification.read_at.is_(None),
            # Cleared rows never count toward the badge — "Clear"
            # must zero the bell even if something stayed unread.
            Notification.cleared_at.is_(None),
        )
        .count()
    )


def mark_read(
    db: Session, *, recipient_kind: str, recipient_id: int,
    notification_id: Optional[int] = None, all_for_user: bool = False,
    only_ids: Optional[list] = None,
) -> int:
    """Mark a single notification (notification_id) or every unread
    notification for this user (all_for_user=True) as read. Returns
    the count of rows updated. Defensive against cross-user marks —
    only rows matching the recipient pair get touched, so a
    misaligned id silently no-ops instead of leaking another user's
    inbox state."""
    q = (
        db.query(Notification)
        .filter(
            Notification.recipient_kind == recipient_kind,
            Notification.recipient_id == recipient_id,
            Notification.read_at.is_(None),
        )
    )
    if not all_for_user:
        if notification_id is None:
            return 0
        q = q.filter(Notification.id == notification_id)
    elif only_ids is not None:
        # Only the rows the bell showed (2026-10-16).
        if not only_ids:
            return 0
        q = q.filter(Notification.id.in_(list(only_ids)))
    now = datetime.utcnow()
    updated = q.update({Notification.read_at: now}, synchronize_session=False)
    db.commit()
    return int(updated or 0)


def clear_all(
    db: Session, *, recipient_kind: str, recipient_id: int,
    only_ids: Optional[list] = None,
) -> int:
    """Soft-clear every visible notification for this user: stamp
    cleared_at (and read_at where still unread — a cleared row is by
    definition acknowledged). Returns rows cleared. The rows survive
    for the dashboard archive; only the bell view empties."""
    now = datetime.utcnow()
    base = db.query(Notification).filter(
        Notification.recipient_kind == recipient_kind,
        Notification.recipient_id == recipient_id,
        Notification.cleared_at.is_(None),
    )
    if only_ids is not None:
        # Only the rows the bell showed (2026-10-16).
        if not only_ids:
            return 0
        base = base.filter(Notification.id.in_(list(only_ids)))
    cleared = base.filter(Notification.read_at.is_(None)).update(
        {Notification.read_at: now, Notification.cleared_at: now},
        synchronize_session=False,
    )
    cleared += base.filter(Notification.read_at.isnot(None)).update(
        {Notification.cleared_at: now},
        synchronize_session=False,
    )
    db.commit()
    return int(cleared or 0)

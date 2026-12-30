# CivicView. Copyright (c) 2026 Jeffrey De La Nuez. All rights reserved.
# Proprietary and confidential. See LICENSE at the repository root.

"""Conversations and their guests (guest replies, 2026-12-28).

A conversation is a top-level comment and the replies under it. It has
two sides:

  owner      the owner of the post or poll. On a post, the rep or
             candidate whose page it is. On a citizen's poll, the
             citizen who started it and, when the poll is about an
             official or candidate, that person too: they share one side
  commenter  whoever wrote the comment

This module is the one place that answers "who can reply here", for the
two routes that write a reply (routers/pages.py and
routers/citizen_polls.py) and for the app, which is sent the answer with
every comment (describe()). The rule used to be written in three places,
and that is how the citizen who started a poll ended up unable to reply.

Guests (approved by Jeffrey, 2026-12-28). Either side can bring in other
citizens, by inviting them or by accepting a request to join:

  - SEATS_PER_SIDE seats each. An invitation holds its seat until it is
    answered, taken back or LAPSE_DAYS old.
  - Only once both sides have spoken, so nobody fills an official's post
    with friends before the official has said a word.
  - Either side can accept a request, using its own seat. One side's no
    hides the request from that side only, and the person who asked is
    not told, so neither side can shut a citizen out alone.
  - Only the side that brought a guest in can remove them. What they
    wrote stays. A seat is free again only if its guest never replied.
  - One request per person per conversation; one invitation per person
    from each side; at most MAX_WAITING requests waiting.
  - Who can be invited (Jeffrey, 2026-12-29): anyone who commented on the
    same post or poll, listed; and by name search, anyone who has posted
    something public anywhere on CivicView. Someone who never posted is
    never found, because nobody can tell they have an account; the app
    offers a link to send them instead. Each citizen chooses: anyone,
    only where they commented, or no invitations.
  - Always public to read. Every reply by a guest says how they got in.
  - No messages: a request or an invitation is only that.
  - Officials and candidates are never guests under their title.

Seats are counted while the comment's row is locked, so two people
accepting at the same moment cannot make a fourth seat.

GUEST_REPLIES_ENABLED=false in Render switches guests off: nobody can
ask, invite, join or reply as a guest, and nothing about it shows. What
guests already wrote stays up, labelled. Unset means on.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta
from typing import Iterable, Optional

from fastapi import HTTPException
from sqlalchemy import and_, case, exists, func, not_, or_
from sqlalchemy.orm import aliased

from app.models.pages import (
    CandidateAccount,
    CitizenAccount,
    ConversationGuest,
    Poll,
    PollComment,
    Post,
    PostComment,
    RepAccount,
)
from app.schemas.pages import ConversationRead, GuestLabel
from app.services import display_names, page_lifecycle

SEATS_PER_SIDE = 3
LAPSE_DAYS = 14
MAX_WAITING = 10
INVITE_LIST_MAX = 50
SEARCH_MIN_LETTERS = 2
SEARCH_MAX = 8

# Who may invite a citizen (their "Conversation invitations" setting).
ANYONE, COMMENTED, OFF = "anyone", "commented", "off"
INVITE_CHOICES = (ANYONE, COMMENTED, OFF)


def invites_from(citizen) -> str:
    if citizen.guest_invites_off_at is not None:
        return OFF
    return COMMENTED if citizen.guest_invites_from == COMMENTED else ANYONE

OWNER, COMMENTER = "owner", "commenter"
SIDES = (OWNER, COMMENTER)

ASKED, INVITED, IN = "asked", "invited", "in"
DECLINED, CANCELLED, WITHDRAWN, LEFT, REMOVED = "declined", "cancelled", "withdrawn", "left", "removed"

_OFF = ("0", "false", "no", "off")


def guests_enabled() -> bool:
    """The off switch. Unset means on."""
    return os.getenv("GUEST_REPLIES_ENABLED", "").strip().lower() not in _OFF


# ── A conversation ───────────────────────────────────────────────────

POST, POLL = "post", "poll"
SURFACES = {
    POST: (PostComment, ConversationGuest.post_comment_id),
    POLL: (PollComment, ConversationGuest.poll_comment_id),
}


def surface_of(comment) -> str:
    return POST if isinstance(comment, PostComment) else POLL


def conversation_key(comment) -> str:
    """'post-12' or 'poll-7', from the id of the comment on top."""
    return f"{surface_of(comment)}-{comment.id}"


def author_of(row) -> Optional[tuple]:
    """(kind, id) of whoever wrote a comment. Exactly one identity
    column is set per row (kept so at the route layer)."""
    if row.citizen_id is not None:
        return ("citizen", row.citizen_id)
    if getattr(row, "author_rep_id", None) is not None:
        return ("rep", row.author_rep_id)
    if getattr(row, "author_candidate_id", None) is not None:
        return ("candidate", row.author_candidate_id)
    return None


def page_id_of(container) -> Optional[str]:
    return container.official_id if isinstance(container, Post) else container.target_official_id


def side_of(container, parent, kind: str, account) -> Optional[str]:
    """Which side of the conversation this account is on, or None. The
    comment's author is the commenter's side even when the post or poll
    is theirs too."""
    if account is None:
        return None
    if author_of(parent) == (kind, account.id):
        return COMMENTER
    if kind == "citizen":
        poll_creator = getattr(container, "author_citizen_id", None)
        return OWNER if poll_creator is not None and poll_creator == account.id else None
    own_page = account.official_id if kind == "rep" else account.candidate_id
    return OWNER if own_page and own_page == page_id_of(container) else None


def _owner_voices(container, parent, replies) -> list:
    """The live replies written by the owner's side, oldest first."""
    author = author_of(parent)
    creator = getattr(container, "author_citizen_id", None)
    out = []
    for r in replies:
        who = author_of(r)
        if who is None or who == author:
            continue
        # A rep or candidate can only reply here as the page's owner,
        # unless the comment is theirs (handled above).
        if who[0] != "citizen" or (creator is not None and who[1] == creator):
            out.append(r)
    return sorted(out, key=lambda r: r.id)


def _waiting(row, now: Optional[datetime] = None) -> bool:
    """Still waiting for an answer: asked or invited, and not lapsed."""
    if row is None or row.status not in (ASKED, INVITED):
        return False
    return row.status_at > (now or datetime.utcnow()) - timedelta(days=LAPSE_DAYS)


def _spent(row, side: str) -> bool:
    return bool(row.owner_seat_spent if side == OWNER else row.commenter_seat_spent)


def _passed(row, side: str) -> bool:
    return (row.owner_passed_at if side == OWNER else row.commenter_passed_at) is not None


def seats_used(rows: Iterable, side: str, now: Optional[datetime] = None) -> int:
    n = 0
    for g in rows:
        holding = g.side == side and (g.status == IN or (g.status == INVITED and _waiting(g, now)))
        if holding or _spent(g, side):
            n += 1
    return n


def _requests_waiting(rows: Iterable, now: Optional[datetime] = None) -> list:
    """Requests at least one side could still accept, oldest first."""
    return sorted(
        (g for g in rows if g.status == ASKED and _waiting(g, now)
         and not (_passed(g, OWNER) and _passed(g, COMMENTER))),
        key=lambda g: (g.status_at, g.id),
    )


def closed_reason(db, container, parent, replies) -> Optional[str]:
    """Why no new guest can come in, as a sentence, or None when one
    can. People already in are not affected by this."""
    if not guests_enabled():
        return "New guests can't join conversations right now."
    if parent.deleted_at is not None:
        return "This conversation is closed because its first comment was deleted."
    if isinstance(container, Poll) and container.archived_at is not None:
        return "This poll is closed, so no new guests can join."
    # From the day an official leaves office or a campaign ends, no new
    # guests on either side (approved 2026-12-28).
    if page_lifecycle.stage_of(db, page_id_of(container)) not in (page_lifecycle.ACTIVE, page_lifecycle.ELECT):
        return "New guests can't join conversations on this page anymore."
    if not _owner_voices(container, parent, replies):
        return "Guests can join once both sides have spoken."
    return None


# ── Who can reply ────────────────────────────────────────────────────

REPLY_REFUSED = "Only the people in this conversation can reply here."


def guest_row(db, parent, citizen_id: Optional[int]):
    if citizen_id is None:
        return None
    column = SURFACES[surface_of(parent)][1]
    return (
        db.query(ConversationGuest)
        .filter(column == parent.id, ConversationGuest.citizen_id == citizen_id)
        .first()
    )


def require_can_reply(db, container, parent, *, citizen=None, rep=None, candidate=None):
    """The rule for writing a reply under `parent`: either side, or a
    guest one of them brought in. Exactly one identity is set. Returns
    the guest's row for a guest (pass it to note_guest_reply), else
    None. Raises 403."""
    for kind, account in (("citizen", citizen), ("rep", rep), ("candidate", candidate)):
        if side_of(container, parent, kind, account):
            return None
    if citizen is not None and guests_enabled():
        row = guest_row(db, parent, citizen.id)
        if row is not None and row.status == IN:
            return row
    raise HTTPException(status_code=403, detail=REPLY_REFUSED)


def note_guest_reply(row) -> None:
    """Called in the reply's own transaction: from here on the seat is
    used even if the guest leaves or deletes the reply."""
    if row is not None and row.replied_at is None:
        row.replied_at = datetime.utcnow()


def people_in(db, parent, replies) -> list:
    """Everyone in the conversation, for reply notifications: whoever
    wrote the comment, everyone with a live reply under it, and guests
    who are in but have not replied yet. Someone who left or was removed
    is not in it, whatever they wrote before."""
    column = SURFACES[surface_of(parent)][1]
    guests = db.query(ConversationGuest.citizen_id, ConversationGuest.status).filter(
        column == parent.id, ConversationGuest.joined_at.isnot(None)).all()
    on = guests_enabled()
    inside = {("citizen", cid) for cid, status in guests if status == IN and on}
    outside = {("citizen", cid) for cid, _status in guests} - inside
    wrote = {who for who in map(author_of, replies) if who}
    author = author_of(parent)
    return sorted(({author} if author else set()) | inside | (wrote - outside))


# ── What the app is told ─────────────────────────────────────────────

def _names(db, refs: Iterable[tuple]) -> dict:
    """{(kind, id): display name} for the accounts that still exist."""
    out: dict = {}
    for kind, model in (("citizen", CitizenAccount), ("rep", RepAccount), ("candidate", CandidateAccount)):
        ids = sorted({i for k, i in refs if k == kind and i is not None})
        for start in range(0, len(ids), 900):
            rows = db.query(model.id, model.display_name).filter(model.id.in_(ids[start:start + 900]))
            out.update({(kind, i): name for i, name in rows})
    return out


def _usable_citizens(db, ids: Iterable[int]) -> set:
    """Of these citizens, the ones who can use their account now."""
    ids = sorted(set(ids))
    out: set = set()
    for start in range(0, len(ids), 900):
        out |= {
            i for (i,) in db.query(CitizenAccount.id).filter(
                CitizenAccount.id.in_(ids[start:start + 900]),
                CitizenAccount.is_active.is_(True),
                CitizenAccount.suspended_at.is_(None),
                CitizenAccount.self_deleted_at.is_(None),
            )
        }
    return out


def _holds(model, parent):
    """SQL: a comment on the same post or poll as `parent`."""
    if model is PostComment:
        return model.post_id == parent.post_id
    return model.poll_id == parent.poll_id


def _newest_comments(db, parent, citizen_ids: Iterable[int]) -> dict:
    """{citizen id: the words of their newest live comment} on the post
    or poll that holds `parent`."""
    ids = sorted(set(citizen_ids))
    model = type(parent)
    out: dict = {}
    for start in range(0, len(ids), 900):
        newest = (
            db.query(func.max(model.id))
            .filter(_holds(model, parent), model.citizen_id.in_(ids[start:start + 900]), model.deleted_at.is_(None))
            .group_by(model.citizen_id)
        )
        out.update({cid: body for cid, body in db.query(model.citizen_id, model.body).filter(model.id.in_(newest))})
    return out


def has_public_posts():
    """SQL on CitizenAccount: they have a comment, a reply or a poll
    anyone can read right now, so their name is already public."""
    parent_post, parent_poll = aliased(PostComment), aliased(PollComment)
    return or_(
        exists().where(
            PostComment.citizen_id == CitizenAccount.id, PostComment.deleted_at.is_(None),
            exists().where(Post.id == PostComment.post_id, Post.deleted_at.is_(None)),
            or_(PostComment.parent_comment_id.is_(None),
                exists().where(parent_post.id == PostComment.parent_comment_id,
                               or_(parent_post.deleted_at.is_(None), parent_post.hide_reason.is_(None)))),
        ),
        exists().where(
            PollComment.citizen_id == CitizenAccount.id, PollComment.deleted_at.is_(None),
            exists().where(Poll.id == PollComment.poll_id, _poll_is_public()),
            or_(PollComment.parent_comment_id.is_(None),
                exists().where(parent_poll.id == PollComment.parent_comment_id,
                               or_(parent_poll.deleted_at.is_(None), parent_poll.hide_reason.is_(None)))),
        ),
        exists().where(Poll.author_citizen_id == CitizenAccount.id, _poll_is_public()),
    )


def _poll_is_public():
    # The same test as citizen_polls_service: open, or closed only
    # because the page was claimed.
    return or_(Poll.archived_at.is_(None), Poll.archived_reason == "rep_claimed")


def _guests_by_parent(db, surface: str, parent_ids: list) -> dict:
    column = SURFACES[surface][1]
    out: dict = {pid: [] for pid in parent_ids}
    for start in range(0, len(parent_ids), 900):
        rows = db.query(ConversationGuest).filter(column.in_(parent_ids[start:start + 900])).order_by(
            ConversationGuest.id)
        for g in rows:
            out[g.post_comment_id if surface == POST else g.poll_comment_id].append(g)
    return out


def describe(db, container, parents: list, replies_by_parent: dict, *,
             citizen=None, rep=None, candidate=None) -> tuple:
    """describe_all for the comments of one post or poll."""
    return describe_all(db, [(container, p) for p in parents], replies_by_parent,
                        citizen=citizen, rep=rep, candidate=candidate)


def describe_all(db, talks: list, replies_by_parent: dict, *,
                 citizen=None, rep=None, candidate=None) -> tuple:
    """What this viewer can do in each conversation, who is in it, and
    how each guest got in. talks: (post or poll, comment) pairs, all on
    posts or all on polls. Returns
      ({comment id: conversation dict}, {(comment id, citizen id): label})
    Everyone sees who is in a conversation (2026-12-29). A side sees its
    own requests, invitations and seat count and never the other side's;
    everyone else sees none of them."""
    if not talks:
        return {}, {}
    asking: dict = {}  # the requests shown, for the asker's own comment
    now = datetime.utcnow()
    surface = surface_of(talks[0][1])
    guests = _guests_by_parent(db, surface, [p.id for _c, p in talks])
    everyone = [g for rows in guests.values() for g in rows]
    names = _names(db, {ref for g in everyone for ref in (
        ("citizen", g.citizen_id), (g.let_in_by_kind, g.let_in_by_id), (g.invited_by_kind, g.invited_by_id))})
    usable = _usable_citizens(db, {g.citizen_id for g in everyone if g.status in (ASKED, IN)})

    identities = []
    for kind, account in (("citizen", citizen), ("rep", rep), ("candidate", candidate)):
        if account is None:
            continue
        ended = kind != "citizen" and page_lifecycle.official_identity_refusal(db, **{kind: account}) is not None
        identities.append((kind, account, not ended))

    conversations, labels = {}, {}
    for container, parent in talks:
        rows = guests[parent.id]
        replies = replies_by_parent.get(parent.id, [])
        page_open = page_lifecycle.page_engagement_refusal(db, page_id_of(container)) is None
        is_open = page_open and closed_reason(db, container, parent, replies) is None
        for g in rows:
            if g.joined_at is not None:
                labels[(parent.id, g.citizen_id)] = {
                    "how": g.how, "by": names.get((g.let_in_by_kind, g.let_in_by_id)),
                }

        sides = {kind: side_of(container, parent, kind, account) for kind, account, _ok in identities}
        mine = next((g for g in rows if citizen is not None and g.citizen_id == citizen.id), None)
        can_reply_as = []
        if page_open and parent.deleted_at is None:
            for kind, _account, ok in identities:
                guest_in = kind == "citizen" and mine is not None and mine.status == IN and guests_enabled()
                if ok and (sides[kind] or guest_in):
                    can_reply_as.append(kind)

        hosting = []
        for kind, _account, ok in identities:
            side = sides[kind]
            if not side or not ok or not guests_enabled() or not page_open or parent.deleted_at is not None:
                continue
            inside = [g for g in rows if g.status == IN and g.side == side]
            if not is_open and not inside:
                continue
            requests = [
                {"id": g.id, "citizen_id": g.citizen_id, "name": names.get(("citizen", g.citizen_id)), "comment": None}
                for g in _requests_waiting(rows, now)
                if is_open and not _passed(g, side) and g.citizen_id in usable
            ]
            asking.setdefault((parent.post_id if surface == POST else parent.poll_id), (parent, []))[1].extend(requests)
            hosting.append({
                "as_identity": kind,
                "side": side,
                "seats_used": seats_used(rows, side, now),
                "requests": requests,
                "guests": [
                    {"id": g.id, "citizen_id": g.citizen_id, "name": names.get(("citizen", g.citizen_id))}
                    for g in inside
                ],
                "invited": [
                    {"id": g.id, "citizen_id": g.citizen_id, "name": names.get(("citizen", g.citizen_id))}
                    for g in rows if is_open and g.status == INVITED and g.side == side and _waiting(g, now)
                ],
            })

        my_state, my_by = None, None
        if mine is not None and guests_enabled():
            if mine.status == IN:
                my_state, my_by = IN, names.get((mine.let_in_by_kind, mine.let_in_by_id))
            elif is_open and _waiting(mine, now):
                my_state = mine.status
                if my_state == INVITED:
                    my_by = names.get((mine.invited_by_kind, mine.invited_by_id))

        full = all(seats_used(rows, side, now) >= SEATS_PER_SIDE for side in SIDES)
        ask = None
        if is_open and my_state is None and not any(sides.values()):
            if full:
                ask = "full"
            elif citizen is None:
                ask = "citizens_only" if identities else "sign_in"
            elif mine is not None and mine.asked_at is not None:
                ask = "used"
            elif len(_requests_waiting(rows, now)) >= MAX_WAITING:
                ask = "busy"
            else:
                ask = "yes"

        talking = []
        if is_open:
            voices = [parent] + _owner_voices(container, parent, replies)
            for r in voices:
                if r.citizen_display_name not in talking:
                    talking.append(r.citizen_display_name)
        conversations[parent.id] = {
            "can_reply_as": can_reply_as,
            "open": is_open,
            "talking": talking,
            "people": _who_is_in(container, parent, replies, rows, names, usable),
            "seats_per_side": SEATS_PER_SIDE,
            "ask": ask,
            "my_state": my_state,
            "my_how": mine.how if my_state == IN else None,
            "my_by": my_by,
            "hosting": hosting,
        }
    for parent, requests in asking.values():
        words = _newest_comments(db, parent, {q["citizen_id"] for q in requests}) if requests else {}
        for q in requests:
            q["comment"] = words.get(q["citizen_id"])
    return conversations, labels


def _who_is_in(container, parent, replies, rows, names: dict, usable: set) -> list:
    """Everyone in a conversation that has started, for anyone to see:
    the two sides (whoever on them has spoken), then the guests in the
    order they joined, whether or not they have replied yet. People are
    told this before they join. Someone who left, was removed or is
    suspended is not listed; what they wrote keeps its label."""
    if parent.deleted_at is not None:
        return []
    voices = _owner_voices(container, parent, replies)
    guests = sorted((g for g in rows if g.status == IN and g.citizen_id in usable), key=lambda g: (g.joined_at, g.id)) \
        if guests_enabled() else []
    if not voices and not guests:
        return []
    out, seen = [], set()
    for row in [parent] + voices:
        who = author_of(row)
        if who and who not in seen:
            seen.add(who)
            out.append({"kind": who[0], "citizen_id": who[1] if who[0] == "citizen" else None,
                        "name": row.citizen_display_name, "guest": False})
    for g in guests:
        out.append({"kind": "citizen", "citizen_id": g.citizen_id,
                    "name": names.get(("citizen", g.citizen_id)), "guest": True})
    return out


# ── One person's conversations ───────────────────────────────────────

MINE_PAGE = 20
MINE_MAX = 400  # per surface: the newest ones, more than anyone scrolls to


def _words(text: Optional[str], n: int = 140) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def conversations_of(db, kind: str, account, *, offset: int = 0, limit: int = MINE_PAGE) -> dict:
    """The Conversations page (2026-12-29) for one signed-in account:
      invitations    waiting for this citizen's answer
      requests       conversations this account is a side of, with people
                     waiting to join
      asked          this citizen's own requests, still waiting
      conversations  the ones it is in, newest reply first
    The first three are whole; conversations comes a page at a time. All
    of it is worked out by describe_all, so this page can never offer
    something the conversation itself would not."""
    page_id = None if kind == "citizen" else (account.official_id if kind == "rep" else account.candidate_id)
    since = datetime.utcnow() - timedelta(days=LAPSE_DAYS)
    on = guests_enabled()
    waiting: dict = {}  # surface -> comment ids: invited, asked, or with requests for this side
    recent: list = []  # (last reply at, surface, comment id)
    for surface, (model, column) in SURFACES.items():
        author = {"citizen": model.citizen_id, "rep": model.author_rep_id, "candidate": model.author_candidate_id}[kind]
        box = Post if surface == POST else Poll
        in_box = (model.post_id == Post.id) if surface == POST else (model.poll_id == Poll.id)
        visible = Post.deleted_at.is_(None) if surface == POST else _poll_is_public()
        mine = author == account.id

        reply = aliased(model)
        by_me = {"citizen": reply.citizen_id, "rep": reply.author_rep_id,
                 "candidate": reply.author_candidate_id}[kind] == account.id
        i_replied = func.max(case((by_me, 1), else_=0)) == 1
        others_replied = func.max(case((by_me, 0), else_=1)) == 1
        q = (
            db.query(model.id, func.max(reply.created_at))
            .join(box, in_box)
            .join(reply, and_(reply.parent_comment_id == model.id, reply.deleted_at.is_(None)))
            .filter(visible, model.deleted_at.is_(None), model.parent_comment_id.is_(None))
        )
        in_it = or_(and_(func.max(case((mine, 1), else_=0)) == 1, others_replied),
                    and_(func.max(case((mine, 1), else_=0)) == 0, i_replied))
        if kind == "citizen":
            place = aliased(ConversationGuest)
            q = q.outerjoin(place, and_(getattr(place, column.key) == model.id, place.citizen_id == account.id))
            guest_now = func.max(case((place.status == IN, 1), else_=0)) == 1
            guest_before = func.max(case((and_(place.joined_at.isnot(None), place.status != IN), 1), else_=0)) == 1
            in_it = or_(guest_now, and_(in_it, not_(guest_before)))
        rows = q.group_by(model.id).having(in_it).order_by(func.max(reply.created_at).desc()).limit(MINE_MAX)
        recent += [(at, surface, cid) for cid, at in rows]

        ids: set = set()
        if on:
            alive = ConversationGuest.status_at > since
            if kind == "citizen":
                ids |= {i for (i,) in db.query(column).filter(
                    column.isnot(None), ConversationGuest.citizen_id == account.id, alive,
                    ConversationGuest.status.in_((ASKED, INVITED)))}
            sides = [mine]
            if surface == POST:
                sides += [Post.official_id == page_id] if page_id else []
            else:
                sides += [Poll.target_official_id == page_id] if page_id else [Poll.author_citizen_id == account.id]
            ids |= {i for (i,) in (
                db.query(column).join(model, model.id == column).join(box, in_box)
                .filter(ConversationGuest.status == ASKED, alive, or_(*sides))
                .distinct().limit(MINE_MAX)
            )}
        waiting[surface] = ids

    recent.sort(key=lambda t: (t[0], t[1], t[2]), reverse=True)
    page = recent[offset:offset + limit]
    items: dict = {}
    for surface, (model, _column) in SURFACES.items():
        ids = waiting[surface] | {cid for _at, at_surface, cid in page if at_surface == surface}
        if not ids:
            continue
        parents = db.query(model).filter(model.id.in_(ids), model.deleted_at.is_(None)).all()
        box = Post if surface == POST else Poll
        box_id = (lambda p: p.post_id) if surface == POST else (lambda p: p.poll_id)
        visible = Post.deleted_at.is_(None) if surface == POST else _poll_is_public()
        boxes = {b.id: b for b in db.query(box).filter(box.id.in_({box_id(p) for p in parents}), visible)}
        talks = [(boxes[box_id(p)], p) for p in parents if box_id(p) in boxes]
        replies: dict = {}
        for r in db.query(model).filter(model.parent_comment_id.in_(ids), model.deleted_at.is_(None)).order_by(model.id):
            replies.setdefault(r.parent_comment_id, []).append(r)
        info, _labels = describe_all(db, talks, replies, **{kind: account})
        for container, p in talks:
            said = replies.get(p.id, [])
            last = said[-1] if said else None
            items[(surface, p.id)] = {
                "surface": surface,
                "comment_id": p.id,
                "official_id": page_id_of(container),
                "post_id": p.post_id if surface == POST else None,
                "poll_id": p.poll_id if surface == POLL else None,
                "about": _words(container.body if surface == POST else container.question, 90),
                "comment_name": p.citizen_display_name,
                "comment": _words(p.body),
                "reply_count": len(said),
                "last_name": last.citizen_display_name if last else None,
                "last_words": _words(last.body) if last else None,
                "last_at": last.created_at if last else None,
                "conversation": info[p.id],
            }

    newest_first = sorted(items.values(), key=lambda i: (i["last_at"] or since, i["comment_id"]), reverse=True)
    requests = [i for i in newest_first if any(h["requests"] for h in i["conversation"]["hosting"])]
    invitations = [i for i in newest_first if i["conversation"]["my_state"] == INVITED]
    return {
        "invitations": invitations,
        "requests": requests,
        "asked": [i for i in newest_first if i["conversation"]["my_state"] == ASKED],
        "conversations": [items[key] for key in ((s, c) for _at, s, c in page) if key in items],
        "next_offset": offset + limit if len(recent) > offset + limit else None,
        "waiting": len(invitations) + sum(
            len({q["id"] for h in i["conversation"]["hosting"] for q in h["requests"]}) for i in requests),
    }


def kept_for_replies(model):
    """SQL: a comment its author deleted while others had replied under
    it. The two comment lists show it empty, so the replies stay on the
    page (2026-12-28; until then deleting your comment took everyone's
    replies off the page with it, the official's included). hide_reason
    is set when moderation took the comment down instead: that still
    takes the conversation with it."""
    reply = aliased(model)
    return and_(
        model.deleted_at.isnot(None), model.hide_reason.is_(None),
        exists().where(reply.parent_comment_id == model.id, reply.deleted_at.is_(None)),
    )


def attach(db, container, tops: list, replies: list, reads: list, *,
           citizen=None, rep=None, candidate=None) -> list:
    """Put the conversation, the guest labels and the deleted mark on the
    comments of one post or poll, as this viewer sees them. tops and
    replies are the rows, reads the response for each of them."""
    by_parent: dict = {}
    for r in replies:
        by_parent.setdefault(r.parent_comment_id, []).append(r)
    info, labels = describe(db, container, tops, by_parent, citizen=citizen, rep=rep, candidate=candidate)
    gone = {c.id for c in tops if c.deleted_at is not None}
    for read in reads:
        if read.parent_comment_id is None:
            read.conversation = ConversationRead(**info[read.id])
            if read.id in gone:
                read.deleted = True
                read.body = read.citizen_display_name = ""
                read.citizen_id = read.author_rep_id = read.author_candidate_id = None
                read.author_kind = "citizen"
                read.scope_state = read.scope_district = read.scope_city = None
                read.up_count = read.down_count = 0
                read.my_reaction, read.my_reactions = None, {}
                # The poll list also sends what the comment was about.
                for field in ("ai_sentiment", "ai_tones", "ai_intensity", "ai_topic", "ai_classified_at"):
                    if hasattr(read, field):
                        setattr(read, field, None)
        elif read.citizen_id is not None:
            label = labels.get((read.parent_comment_id, read.citizen_id))
            read.guest = GuestLabel(**label) if label else None
    return reads


# ── Changes ──────────────────────────────────────────────────────────

GONE = "This conversation isn't available anymore."


class Conversation:
    """One conversation loaded for a change, its comment row locked
    until the commit."""

    def __init__(self, db, surface: str, comment_id: int, *, lock: bool = True):
        model, column = SURFACES[surface]
        q = db.query(model).filter(model.id == comment_id)
        if lock:
            # FOR NO KEY UPDATE: it queues other changes to the guests
            # without holding up someone posting a reply (whose foreign
            # key takes a share lock on this row).
            q = q.with_for_update(key_share=True).populate_existing()
        self.db = db
        self.surface = surface
        self.parent = q.one_or_none()
        if self.parent is None or self.parent.deleted_at is not None or self.parent.parent_comment_id is not None:
            raise HTTPException(status_code=404, detail=GONE)
        if surface == POST:
            self.container = db.get(Post, self.parent.post_id)
            gone = self.container is None or self.container.deleted_at is not None
        else:
            self.container = db.get(Poll, self.parent.poll_id)
            gone = self.container is None or self.container.author_kind != "citizen"
        if gone:
            raise HTTPException(status_code=404, detail=GONE)
        self.column = column
        self.replies = (
            db.query(model)
            .filter(model.parent_comment_id == comment_id, model.deleted_at.is_(None))
            .order_by(model.id)
            .all()
        )
        self.rows = (
            db.query(ConversationGuest).filter(column == comment_id)
            .order_by(ConversationGuest.id).populate_existing().all()
        )
        self.now = datetime.utcnow()
        # Worked out now, while the replies are loaded: after a commit
        # each of them would be read again one by one.
        author = author_of(self.parent)
        self._hosts = [(COMMENTER, author)] if author else []
        for r in _owner_voices(self.container, self.parent, self.replies):
            if (OWNER, author_of(r)) not in self._hosts:
                self._hosts.append((OWNER, author_of(r)))

    @property
    def key(self) -> str:
        return conversation_key(self.parent)

    @property
    def page_id(self) -> Optional[str]:
        return page_id_of(self.container)

    def side(self, *, citizen=None, rep=None, candidate=None) -> Optional[str]:
        for kind, account in (("citizen", citizen), ("rep", rep), ("candidate", candidate)):
            side = side_of(self.container, self.parent, kind, account)
            if side:
                return side
        return None

    def hosts(self, side: Optional[str] = None) -> list:
        """(kind, id) of each account that is a side of this
        conversation (or this side of it) and has spoken in it."""
        return [who for at, who in self._hosts if side is None or at == side]

    def require_open(self) -> None:
        page_lifecycle.require_page_open(self.db, self.page_id)
        reason = closed_reason(self.db, self.container, self.parent, self.replies)
        if reason:
            raise HTTPException(status_code=409, detail=reason)

    def row_for(self, citizen_id: int):
        return next((g for g in self.rows if g.citizen_id == citizen_id), None)

    def row_by_id(self, guest_id: int):
        row = next((g for g in self.rows if g.id == guest_id), None)
        if row is None:
            raise HTTPException(status_code=404, detail="That person isn't on this conversation's list.")
        return row

    def _new_row(self, citizen_id: int):
        row = ConversationGuest(citizen_id=citizen_id, status=WITHDRAWN, status_at=self.now)
        setattr(row, self.column.key, self.parent.id)
        self.db.add(row)
        self.rows.append(row)
        return row

    def _set(self, row, status: str) -> None:
        row.status = status
        row.status_at = self.now

    def _require_seat(self, side: str) -> None:
        if seats_used(self.rows, side, self.now) >= SEATS_PER_SIDE:
            raise HTTPException(status_code=409, detail=f"Your {SEATS_PER_SIDE} guest seats are taken.")

    # The person asking or invited ------------------------------------

    def ask(self, citizen) -> bool:
        """Ask to join. Returns True when a new request was made."""
        self.require_open()
        row = self.row_for(citizen.id)
        if row is not None and row.status == IN:
            raise HTTPException(status_code=409, detail="You're already in this conversation.")
        if row is not None and _waiting(row, self.now):
            if row.status == ASKED:
                return False  # a second tap
            raise HTTPException(status_code=409, detail="You've been invited to this conversation. Choose Join instead.")
        if row is not None and row.asked_at is not None:
            raise HTTPException(status_code=409, detail="You can ask to join a conversation once.")
        if all(seats_used(self.rows, side, self.now) >= SEATS_PER_SIDE for side in SIDES):
            raise HTTPException(status_code=409, detail=f"All {2 * SEATS_PER_SIDE} guest seats are taken.")
        if len(_requests_waiting(self.rows, self.now)) >= MAX_WAITING:
            raise HTTPException(
                status_code=409,
                detail=f"{MAX_WAITING} people are already waiting to join this conversation. Try again later.")
        row = row or self._new_row(citizen.id)
        row.asked_at = self.now
        row.owner_passed_at = row.commenter_passed_at = None
        self._set(row, ASKED)
        return True

    def withdraw(self, citizen) -> bool:
        row = self.row_for(citizen.id)
        if row is None or row.status != ASKED:
            return False
        self._set(row, WITHDRAWN)
        return True

    def join(self, citizen) -> bool:
        """Say yes to an invitation."""
        row = self.row_for(citizen.id)
        if row is not None and row.status == IN:
            return False
        if row is None or row.status != INVITED or not _waiting(row, self.now):
            raise HTTPException(status_code=409, detail="This invitation is no longer open.")
        self.require_open()
        self._let_in(row, side=row.side, how=INVITED, by=(row.invited_by_kind, row.invited_by_id))
        return True

    def decline(self, citizen) -> bool:
        row = self.row_for(citizen.id)
        if row is None or row.status != INVITED:
            return False
        self._set(row, DECLINED)
        return True

    def leave(self, citizen) -> bool:
        row = self.row_for(citizen.id)
        if row is None or row.status != IN:
            return False
        self._out(row, LEFT)
        return True

    # A side ------------------------------------------------------------

    def accept(self, row, side: str, by: tuple) -> None:
        self.require_open()
        if row.status != ASKED or not _waiting(row, self.now):
            raise HTTPException(status_code=409, detail="This request is no longer waiting.")
        self._require_usable(row.citizen_id)
        self._require_seat(side)
        self._let_in(row, side=side, how=ASKED, by=by)

    def not_now(self, row, side: str) -> None:
        """Hide a request from this side. Nobody is told, and the other
        side can still accept it."""
        if row.status != ASKED:
            return
        if side == OWNER:
            row.owner_passed_at = row.owner_passed_at or self.now
        else:
            row.commenter_passed_at = row.commenter_passed_at or self.now

    def invite(self, citizen_id: int, side: str, by: tuple):
        """Invite someone. Returns the row; its status is 'in' when they
        had already asked, since both said yes."""
        self.require_open()
        row = self.row_for(citizen_id)
        if row is not None and row.status == IN:
            raise HTTPException(status_code=409, detail="They're already in this conversation.")
        if row is not None and _waiting(row, self.now):
            if row.status == ASKED:
                self.accept(row, side, by)
                return row
            raise HTTPException(status_code=409, detail="They've already been invited.")
        invited_at = "owner_invited_at" if side == OWNER else "commenter_invited_at"
        if row is not None and getattr(row, invited_at) is not None:
            raise HTTPException(status_code=409, detail="Each side can invite a person once.")
        if not self._can_invite(citizen_id):
            raise HTTPException(status_code=409, detail="They can't be invited to this conversation.")
        self._require_seat(side)
        row = row or self._new_row(citizen_id)
        row.side = side
        row.invited_by_kind, row.invited_by_id = by
        setattr(row, invited_at, self.now)
        self._set(row, INVITED)
        return row

    def cancel_invite(self, row, side: str) -> bool:
        if row.side != side:
            raise HTTPException(status_code=403, detail="Only the side that sent this invitation can cancel it.")
        if row.status != INVITED:
            return False
        self._set(row, CANCELLED)
        return True

    def remove(self, row, side: str) -> bool:
        if row.side != side:
            raise HTTPException(status_code=403, detail="Only the side that brought this guest in can remove them.")
        if row.status != IN:
            return False
        self._out(row, REMOVED)
        return True

    def _let_in(self, row, *, side: str, how: str, by: tuple) -> None:
        row.side = side
        row.how = how
        row.let_in_by_kind, row.let_in_by_id = by
        row.joined_at = self.now
        row.replied_at = None
        self._set(row, IN)

    def _out(self, row, status: str) -> None:
        if row.replied_at is not None:
            if row.side == OWNER:
                row.owner_seat_spent = True
            else:
                row.commenter_seat_spent = True
        self._set(row, status)

    def _require_usable(self, citizen_id: int) -> None:
        if citizen_id not in _usable_citizens(self.db, [citizen_id]):
            raise HTTPException(status_code=409, detail="They can't join right now.")

    # Who can be invited ------------------------------------------------

    def _invitable(self):
        """Accounts that can be invited here at all: usable, not one of
        the two sides, and invitations not turned off."""
        sides = [i for k, i in (author_of(self.parent), ("citizen", getattr(self.container, "author_citizen_id", None)))
                 if k == "citizen" and i is not None]
        return self.db.query(CitizenAccount).filter(
            CitizenAccount.is_active.is_(True),
            CitizenAccount.suspended_at.is_(None),
            CitizenAccount.self_deleted_at.is_(None),
            CitizenAccount.guest_invites_off_at.is_(None),
            CitizenAccount.id.notin_(sides),
        )

    def _commented_here(self):
        model = type(self.parent)
        return exists().where(model.citizen_id == CitizenAccount.id, _holds(model, self.parent),
                              model.deleted_at.is_(None))

    def _found_by_name(self):
        """SQL: anyone may find and invite them by name."""
        return and_(CitizenAccount.guest_invites_from.is_(None), has_public_posts())

    def _can_invite(self, citizen_id: int) -> bool:
        return self._invitable().filter(
            CitizenAccount.id == citizen_id, or_(self._commented_here(), self._found_by_name()),
        ).first() is not None

    def people_to_invite(self, side: str, query: str = "") -> dict:
        """Who this side can invite: `people` commented on this post or
        poll, newest comment first; `others` are found by name across
        CivicView, only while searching. Names and comments are already
        public. Left out: people already in, and the other side's
        invitations. Someone this side invited before shows only in a
        search, marked used, since each side can invite a person once."""
        invited_at = "owner_invited_at" if side == OWNER else "commenter_invited_at"
        pending, used, hidden = {}, set(), set()
        for g in self.rows:
            if g.status == INVITED and _waiting(g, self.now) and g.side == side:
                pending[g.citizen_id] = g.id
            elif g.status == IN or _waiting(g, self.now):
                hidden.add(g.citizen_id)
            elif getattr(g, invited_at) is not None:
                used.add(g.citizen_id)
        typed = display_names.name_words(query)
        searching = sum(map(len, typed)) >= SEARCH_MIN_LETTERS

        base = self._invitable().filter(CitizenAccount.id.notin_(hidden if searching else hidden | used))
        if searching:
            base = base.filter(*(CitizenAccount.name_key.contains(t, autoescape=True) for t in typed))

        def shown(c, comment=None, place=None) -> dict:
            return {
                "citizen_id": c.id, "name": c.display_name, "comment": comment, "place": place,
                "invited": c.id in pending, "guest_id": pending.get(c.id), "used": c.id in used,
            }

        model = type(self.parent)
        newest = (
            self.db.query(model.citizen_id.label("cid"), func.max(model.id).label("mid"))
            .filter(_holds(model, self.parent), model.citizen_id.isnot(None), model.deleted_at.is_(None))
            .group_by(model.citizen_id)
            .subquery()
        )
        here = base.join(newest, newest.c.cid == CitizenAccount.id)
        total = None
        if searching:
            found = [c for c in here.order_by(newest.c.mid.desc()).limit(1000)
                     if display_names.name_matches(c.display_name, query)]
            total = len(found)
            found = found[:INVITE_LIST_MAX]
        else:
            total = here.count()
            found = here.order_by(newest.c.mid.desc()).limit(INVITE_LIST_MAX).all()
        words = _newest_comments(self.db, self.parent, [c.id for c in found])
        people = [shown(c, comment=words.get(c.id)) for c in found]

        others: list = []
        if searching:
            key = "".join(typed)
            rows = [
                c for c in base.filter(self._found_by_name(), ~self._commented_here())
                .order_by(CitizenAccount.name_key).limit(500)
                if display_names.name_matches(c.display_name, query)
            ]
            rows.sort(key=lambda c: (c.name_key != key, not (c.name_key or "").startswith(key), c.name_key or ""))
            rows = rows[:SEARCH_MAX]
            places = _public_places(self.db, rows)
            others = [shown(c, place=places.get(c.id)) for c in rows]
        return {"people": people, "total": total, "others": others}


def _public_places(db, citizens: list) -> dict:
    """{citizen id: "FL-17"}, to tell two people apart: the district (or
    state) shown on their newest public comment. For someone who has only
    started polls, the one their polls show, which is the account's."""
    ids = [c.id for c in citizens]
    out: dict = {}
    if not ids:
        return out
    seen: dict = {}
    for model in (PostComment, PollComment):
        newest = (
            db.query(func.max(model.id)).filter(model.citizen_id.in_(ids), model.deleted_at.is_(None))
            .group_by(model.citizen_id)
        )
        for cid, district, state, at in db.query(
                model.citizen_id, model.scope_district, model.scope_state, model.created_at).filter(model.id.in_(newest)):
            if cid not in seen or at > seen[cid]:
                seen[cid] = at
                out[cid] = district or state
    for c in citizens:
        if c.id not in seen:
            out[c.id] = c.congressional_district or c.state
    return out

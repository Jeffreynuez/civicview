# CivicView. Copyright (c) 2026 Jeffrey De La Nuez. All rights reserved.
# Proprietary and confidential. See LICENSE at the repository root.

"""Guests in a conversation (guest replies, 2026-12-28).

{surface} is 'post' or 'poll' and {comment_id} the top-level comment the
conversation hangs under. Every change answers with the conversation as
the caller now sees it, the same shape the comment lists send.

  GET  /api/conversations/mine?as_identity=&offset=         the Conversations page
  GET  /api/conversations/{surface}/{comment_id}            as the caller sees it
  The person asking or invited (their citizen account):
  POST .../ask        ask to join
  POST .../withdraw   take the request back
  POST .../join       say yes to an invitation
  POST .../decline    say no to one
  POST .../leave      stop being a guest
  A side (as_identity picks which signed-in account is acting):
  POST .../people                     who can be invited; {"q": "dee"}
                                      searches by name (a POST so that a
                                      name typed never lands in a URL or
                                      a request log)
  POST .../invite                     {"citizen_id": 12}
  POST .../guests/{guest_id}/accept   let a request in
  POST .../guests/{guest_id}/not-now  hide a request from this side
  POST .../guests/{guest_id}/cancel   take an invitation back
  POST .../guests/{guest_id}/remove   end a guest's turn

The rules are in services/conversations.py, the notices in
services/notifications_inapp.py (emit_guest_*). Writes carry the CSRF
token like every other write and are rate limited (middleware/
rate_limit.py). No request or invitation carries a message, on purpose:
the only words accepted are a name to search for.
"""
from __future__ import annotations

import logging
from typing import List, Literal, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import get_optional_rep
from app.auth_candidate import get_optional_candidate
from app.auth_citizen import get_optional_citizen
from app.db import get_db
from app.models.pages import CandidateAccount, CitizenAccount, RepAccount
from app.schemas.pages import ConversationRead, MyConversations
from app.services import conversations as convo
from app.services import notifications_inapp as notices
from app.services import page_lifecycle
from app.services.entitlements import require_verified

logger = logging.getLogger(__name__)
router = APIRouter()

Surface = Literal["post", "poll"]
_AS = r"^(citizen|rep|candidate)$"


class ActAs(BaseModel):
    as_identity: Optional[str] = Field(default=None, pattern=_AS)


class InviteIn(ActAs):
    citizen_id: int


class PeopleIn(ActAs):
    q: str = Field(default="", max_length=80)


class InviteCandidate(BaseModel):
    citizen_id: int
    name: str
    comment: Optional[str] = None  # their newest one on this post or poll
    place: Optional[str] = None  # found by name: the district on their public comments
    invited: bool = False
    guest_id: Optional[int] = None
    used: bool = False  # this side invited them before


class InviteList(BaseModel):
    seats_used: int
    seats_per_side: int
    people: List[InviteCandidate] = Field(default_factory=list)
    total: int = 0  # how many commented here, or match the search
    others: List[InviteCandidate] = Field(default_factory=list)
    # What the app needs for "Copy link" (lib/deepLinks.js).
    official_id: Optional[str] = None
    post_id: Optional[int] = None
    poll_id: Optional[int] = None


class Viewer:
    """Every identity signed in on this browser."""

    def __init__(
        self,
        citizen: Optional[CitizenAccount] = Depends(get_optional_citizen),
        rep: Optional[RepAccount] = Depends(get_optional_rep),
        candidate: Optional[CandidateAccount] = Depends(get_optional_candidate),
    ):
        self.all = {"citizen": citizen, "rep": rep, "candidate": candidate}

    def require_citizen(self) -> CitizenAccount:
        if self.all["citizen"] is None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                                detail="Sign in as a citizen to join a conversation.")
        return self.all["citizen"]


def _seen(db: Session, talk, viewer: Viewer) -> ConversationRead:
    # Read again: the commit expired what was loaded for the change.
    return read_conversation(talk.surface, talk.parent.id, db, viewer)


def _host(db: Session, talk, viewer: Viewer, as_identity: Optional[str]):
    """(side, (kind, id), display name) of the side acting. Without
    as_identity, the first signed-in account that is a side."""
    if not any(viewer.all.values()):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sign in first.")
    for kind, account in viewer.all.items():
        if account is None or (as_identity and kind != as_identity):
            continue
        side = talk.side(**{kind: account})
        if side is None:
            continue
        if kind == "citizen":
            require_verified(account, action="bring guests into a conversation")
        else:
            page_lifecycle.require_official_identity_active(db, **{kind: account})
        return side, (kind, account.id), account.display_name
    raise HTTPException(status_code=403, detail="Only the two sides of this conversation can do that.")


def _notify(bg: BackgroundTasks, db: Session, emit) -> None:
    """Write the bell rows, then queue the pushes. The change is already
    saved, so a failure here only means the bell stays quiet once."""
    try:
        notes = emit() or []
        for n in notes if isinstance(notes, list) else [notes]:
            if n.recipient_kind == "citizen":
                bg.add_task(notices.push_guest_note_bg, n.id)
    except Exception:
        db.rollback()
        logger.exception("guest notice failed")


@router.get("/mine", response_model=MyConversations)
def my_conversations(
    response: Response,
    as_identity: Literal["citizen", "rep", "candidate"] = "citizen",
    offset: int = Query(default=0, ge=0, le=2 * convo.MINE_MAX),
    db: Session = Depends(get_db), viewer: Viewer = Depends(),
):
    """One signed-in account's invitations, requests and conversations.
    Asking for an account you are not signed in to is a 401."""
    account = viewer.all[as_identity]
    if account is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sign in to see your conversations.")
    response.headers["Cache-Control"] = "private, no-store"
    return MyConversations(**convo.conversations_of(db, as_identity, account, offset=offset))


@router.get("/{surface}/{comment_id}", response_model=ConversationRead)
def read_conversation(surface: Surface, comment_id: int, db: Session = Depends(get_db),
                      viewer: Viewer = Depends()):
    talk = convo.Conversation(db, surface, comment_id, lock=False)
    info, _labels = convo.describe(db, talk.container, [talk.parent], {talk.parent.id: talk.replies}, **viewer.all)
    return ConversationRead(**info[talk.parent.id])


# ── The person asking or invited ─────────────────────────────────────

@router.post("/{surface}/{comment_id}/ask", response_model=ConversationRead)
def ask_to_join(surface: Surface, comment_id: int, bg: BackgroundTasks, db: Session = Depends(get_db),
                viewer: Viewer = Depends()):
    citizen = viewer.require_citizen()
    require_verified(citizen, action="ask to join a conversation")
    talk = convo.Conversation(db, surface, comment_id)
    if talk.side(**viewer.all):
        raise HTTPException(status_code=409, detail="You're already in this conversation.")
    if talk.ask(citizen):
        db.commit()
        row = talk.row_for(citizen.id)
        _notify(bg, db, lambda: notices.emit_guest_request(db, talk, row, citizen.display_name))
    return _seen(db, talk, viewer)


@router.post("/{surface}/{comment_id}/withdraw", response_model=ConversationRead)
def withdraw_request(surface: Surface, comment_id: int, bg: BackgroundTasks, db: Session = Depends(get_db),
                     viewer: Viewer = Depends()):
    citizen = viewer.require_citizen()
    talk = convo.Conversation(db, surface, comment_id)
    if talk.withdraw(citizen):
        db.commit()
        row = talk.row_for(citizen.id)
        _notify(bg, db, lambda: notices.settle_guest_request(db, talk, row.id))
    return _seen(db, talk, viewer)


@router.post("/{surface}/{comment_id}/join", response_model=ConversationRead)
def join_conversation(surface: Surface, comment_id: int, bg: BackgroundTasks, db: Session = Depends(get_db),
                      viewer: Viewer = Depends()):
    citizen = viewer.require_citizen()
    require_verified(citizen, action="join a conversation")
    talk = convo.Conversation(db, surface, comment_id)
    if talk.join(citizen):
        db.commit()
        _notify(bg, db, lambda: notices.settle_guest_invite(db, talk, citizen.id, "joined"))
    return _seen(db, talk, viewer)


@router.post("/{surface}/{comment_id}/decline", response_model=ConversationRead)
def decline_invitation(surface: Surface, comment_id: int, bg: BackgroundTasks, db: Session = Depends(get_db),
                       viewer: Viewer = Depends()):
    citizen = viewer.require_citizen()
    talk = convo.Conversation(db, surface, comment_id)
    if talk.decline(citizen):
        db.commit()
        _notify(bg, db, lambda: notices.settle_guest_invite(db, talk, citizen.id, "declined"))
    return _seen(db, talk, viewer)


@router.post("/{surface}/{comment_id}/leave", response_model=ConversationRead)
def leave_conversation(surface: Surface, comment_id: int, db: Session = Depends(get_db),
                       viewer: Viewer = Depends()):
    citizen = viewer.require_citizen()
    talk = convo.Conversation(db, surface, comment_id)
    if talk.leave(citizen):
        db.commit()
    return _seen(db, talk, viewer)


# ── A side ───────────────────────────────────────────────────────────

@router.post("/{surface}/{comment_id}/people", response_model=InviteList)
def people_to_invite(surface: Surface, comment_id: int, body: Optional[PeopleIn] = None,
                     db: Session = Depends(get_db), viewer: Viewer = Depends()):
    body = body or PeopleIn()
    talk = convo.Conversation(db, surface, comment_id, lock=False)
    side, _by, _name = _host(db, talk, viewer, body.as_identity)
    talk.require_open()
    return InviteList(
        seats_used=convo.seats_used(talk.rows, side), seats_per_side=convo.SEATS_PER_SIDE,
        official_id=talk.page_id,
        post_id=getattr(talk.parent, "post_id", None), poll_id=getattr(talk.parent, "poll_id", None),
        **talk.people_to_invite(side, body.q),
    )


@router.post("/{surface}/{comment_id}/invite", response_model=ConversationRead)
def invite_someone(surface: Surface, comment_id: int, body: InviteIn, bg: BackgroundTasks,
                   db: Session = Depends(get_db), viewer: Viewer = Depends()):
    talk = convo.Conversation(db, surface, comment_id)
    side, by, name = _host(db, talk, viewer, body.as_identity)
    row = talk.invite(body.citizen_id, side, by)
    db.commit()
    if row.status == convo.IN:  # they had already asked, so this is a yes
        _accepted(bg, db, talk, row, name)
    else:
        _notify(bg, db, lambda: notices.emit_guest_invite(db, talk, row, name))
    return _seen(db, talk, viewer)


def _accepted(bg: BackgroundTasks, db: Session, talk, row, name: str) -> None:
    def emit():
        notices.settle_guest_request(db, talk, row.id)
        return notices.emit_guest_accepted(db, talk, row, name)
    _notify(bg, db, emit)


@router.post("/{surface}/{comment_id}/guests/{guest_id}/accept", response_model=ConversationRead)
def accept_request(surface: Surface, comment_id: int, guest_id: int, bg: BackgroundTasks,
                   body: Optional[ActAs] = None, db: Session = Depends(get_db), viewer: Viewer = Depends()):
    talk = convo.Conversation(db, surface, comment_id)
    side, by, name = _host(db, talk, viewer, body.as_identity if body else None)
    row = talk.row_by_id(guest_id)
    talk.accept(row, side, by)
    db.commit()
    _accepted(bg, db, talk, row, name)
    return _seen(db, talk, viewer)


@router.post("/{surface}/{comment_id}/guests/{guest_id}/not-now", response_model=ConversationRead)
def pass_on_request(surface: Surface, comment_id: int, guest_id: int, bg: BackgroundTasks,
                    body: Optional[ActAs] = None, db: Session = Depends(get_db), viewer: Viewer = Depends()):
    talk = convo.Conversation(db, surface, comment_id)
    side, _by, _name = _host(db, talk, viewer, body.as_identity if body else None)
    talk.not_now(talk.row_by_id(guest_id), side)
    db.commit()
    _notify(bg, db, lambda: notices.settle_guest_request(db, talk, guest_id, side))
    return _seen(db, talk, viewer)


@router.post("/{surface}/{comment_id}/guests/{guest_id}/cancel", response_model=ConversationRead)
def cancel_invitation(surface: Surface, comment_id: int, guest_id: int, bg: BackgroundTasks,
                      body: Optional[ActAs] = None, db: Session = Depends(get_db), viewer: Viewer = Depends()):
    talk = convo.Conversation(db, surface, comment_id)
    side, _by, _name = _host(db, talk, viewer, body.as_identity if body else None)
    row = talk.row_by_id(guest_id)
    if talk.cancel_invite(row, side):
        db.commit()
        _notify(bg, db, lambda: notices.settle_guest_invite(db, talk, row.citizen_id, "closed"))
    return _seen(db, talk, viewer)


@router.post("/{surface}/{comment_id}/guests/{guest_id}/remove", response_model=ConversationRead)
def remove_guest(surface: Surface, comment_id: int, guest_id: int, body: Optional[ActAs] = None,
                 db: Session = Depends(get_db), viewer: Viewer = Depends()):
    talk = convo.Conversation(db, surface, comment_id)
    side, _by, _name = _host(db, talk, viewer, body.as_identity if body else None)
    if talk.remove(talk.row_by_id(guest_id), side):
        db.commit()
    return _seen(db, talk, viewer)

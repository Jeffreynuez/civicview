# CivicView. Copyright (c) 2026 Jeffrey De La Nuez. All rights reserved.
# Proprietary and confidential. See LICENSE at the repository root.

"""
Candidate page requests: "Running for office? Ask for your page"
(civicview.app/running, 2026-12-30).

For someone whose race isn't on CivicView yet. A listed candidate
claims the page they already have. This router saves the request and
emails the administrators; it creates no page and no account, and it
never opens the link it is given.

Guards, because the form is anonymous:
  - 5 requests per caller per hour (app/middleware/rate_limit.py).
  - The same person asking about the same race again within a week is
    answered the same way and saved once.
  - A hidden field that only form-filling bots complete. They get the
    normal answer and nothing is saved.
"""
from __future__ import annotations

import logging
import re
from datetime import timedelta
from urllib.parse import urlsplit

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy.orm import Session

from app.db import get_db
from app.models.pages import CandidatePageRequest
from app.schemas.pages import CandidatePageRequestIn, CandidatePageRequestStatus
from app.services.citizen_geo import VALID_STATES
from app.services.log_redaction import mask_email
from app.services.page_requests import _now, deliver_page_request

logger = logging.getLogger(__name__)
router = APIRouter()

REPEAT_DAYS = 7
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def _line(value) -> str:
    """One line of text: no control characters, single spaces."""
    return " ".join(_CONTROL.sub(" ", value or "").split())


def _web_link(value: str) -> str:
    """The link with a scheme, or a 422. People type "example.org"."""
    link = _line(value)
    if "://" not in link:
        link = f"https://{link}"
    try:
        parts = urlsplit(link)
        host = parts.hostname or ""
    except ValueError:
        host, parts = "", None
    if (parts is None or parts.scheme not in ("http", "https") or " " in link
            or "." not in host or len(link) > 500):
        raise HTTPException(status_code=422, detail="That link doesn\u2019t look right. Paste the full web address.")
    return link


@router.post("", response_model=CandidatePageRequestStatus)
def request_candidate_page(
    payload: CandidatePageRequestIn,
    bg: BackgroundTasks,
    db: Session = Depends(get_db),
):
    if (payload.website or "").strip():
        logger.info("Candidate page request ignored: hidden field filled in.")
        return CandidatePageRequestStatus(ok=True)

    name, office = _line(payload.name), _line(payload.office)
    if len(name) < 2:
        raise HTTPException(status_code=422, detail="Please enter your name.")
    if len(office) < 2:
        raise HTTPException(status_code=422, detail="Please enter the office you\u2019re running for.")
    state = payload.state.strip().upper()
    if state not in VALID_STATES:
        raise HTTPException(status_code=422, detail="Please choose your state.")
    proof_url = _web_link(payload.proof_url)
    email = payload.email.strip().lower()
    place = _line(payload.place) or None

    recent = (
        db.query(CandidatePageRequest)
        .filter(
            CandidatePageRequest.email == email,
            CandidatePageRequest.state == state,
            CandidatePageRequest.created_at >= _now() - timedelta(days=REPEAT_DAYS),
        )
        .all()
    )
    same_race = (office.lower(), (place or "").lower())
    if any((r.office.lower(), (r.place or "").lower()) == same_race for r in recent):
        return CandidatePageRequestStatus(ok=True)

    row = CandidatePageRequest(
        name=name,
        email=email,
        office=office,
        state=state,
        place=place,
        election=_line(payload.election) or None,
        proof_url=proof_url,
        note=_CONTROL.sub(" ", payload.note or "").strip() or None,
        created_at=_now(),
    )
    db.add(row)
    db.commit()
    bg.add_task(deliver_page_request, row.id)
    logger.info("Candidate page request %d: email=%s state=%s", row.id, mask_email(email), state)
    return CandidatePageRequestStatus(ok=True)

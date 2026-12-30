# CivicView. Copyright (c) 2026 Jeffrey De La Nuez. All rights reserved.
# Proprietary and confidential. See LICENSE at the repository root.

"""Candidate page requests: telling the administrators, and retention.

A request from civicview.app/running is saved first and emailed to the
administrators after the response (routers/page_requests.py). There is
no queue on /admin for it, so the email is the only way anyone hears
about it. If the email provider is down or not configured, the request
keeps `notified_at` empty and is sent again a minute after the next
boot and once a day (the retention loop in main.py).
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from app.db import SessionLocal
from app.models.pages import CandidatePageRequest
from app.services.notifications import notify_page_request

logger = logging.getLogger(__name__)

# The privacy policy says a year.
KEEP_DAYS = 365
# One pass sends at most this many, so a long outage does not end in a
# burst of email.
RESEND_BATCH = 20
# How long after boot main.py first looks for unsent requests.
FIRST_SEND_DELAY_SECONDS = 60


def _now() -> datetime:
    """Naive UTC, like the columns."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _deliver(db, row: CandidatePageRequest) -> bool:
    ok = notify_page_request(
        name=row.name, email=row.email, office=row.office, state=row.state,
        place=row.place, election=row.election, proof_url=row.proof_url, note=row.note,
    )
    if ok:
        row.notified_at = _now()
        db.commit()
    return ok


def deliver_page_request(request_id: int) -> bool:
    """Email one request. Runs after the response, so it never raises."""
    db = SessionLocal()
    try:
        row = db.get(CandidatePageRequest, request_id)
        if row is None or row.notified_at is not None:
            return False
        ok = _deliver(db, row)
        if not ok:
            logger.error("Candidate page request %d was not emailed; it will be tried again within a day.", request_id)
        return ok
    except Exception:
        db.rollback()
        logger.exception("Candidate page request %d was not emailed; it will be tried again within a day.", request_id)
        return False
    finally:
        db.close()


def send_unsent_page_requests() -> int:
    """Send every request nobody was told about, oldest first."""
    db = SessionLocal()
    sent = 0
    try:
        rows = (
            db.query(CandidatePageRequest)
            .filter(CandidatePageRequest.notified_at.is_(None))
            .order_by(CandidatePageRequest.id)
            .limit(RESEND_BATCH)
            .all()
        )
        for row in rows:
            if not _deliver(db, row):
                # Still down or not configured: the rest would fail too.
                logger.error("%d candidate page request(s) still not emailed.", len(rows) - sent)
                break
            sent += 1
        return sent
    finally:
        db.close()


def purge_old_page_requests() -> int:
    """Delete requests older than KEEP_DAYS."""
    db = SessionLocal()
    try:
        n = (
            db.query(CandidatePageRequest)
            .filter(CandidatePageRequest.created_at < _now() - timedelta(days=KEEP_DAYS))
            .delete(synchronize_session=False)
        )
        db.commit()
        return n
    finally:
        db.close()

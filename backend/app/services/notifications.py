# CivicView — Copyright (c) 2026 Jeffrey De La Nuez. All rights reserved.
# Proprietary and confidential. See LICENSE at the repository root.

"""
Notifications — out-of-app delivery for things admins should know
about even when they aren't currently looking at the CivicView UI.

Today only one channel (email via Resend) and one event type (new
report came in). Both designed to be extended:

  • Channel: notification_send() is the single point of egress;
    swapping providers (Postmark, SendGrid, plain SMTP) is a one-
    function change, not a per-call-site change.
  • Event: notify_new_report() is the only public emitter so far.
    Future events (suspension issued, monthly digest) follow the
    same shape — build the payload, call notification_send().

Config (Render env vars):
  RESEND_API_KEY              — required to actually send. Unset =
                                no-op; the function logs and returns.
  NOTIFICATION_FROM_EMAIL     — From address. Must be on a verified
                                Resend domain. Use 'onboarding@resend.dev'
                                for unverified testing.
  ADMIN_EMAILS                — recipient list (comma-separated).
                                Reuses the admin allowlist so the
                                operator doesn't have to maintain a
                                second list.
  REPORT_NOTIFICATIONS_ENABLED — 'true' / 'false'. Default true once
                                RESEND_API_KEY is set. Lets the
                                operator silence emails without
                                rotating the API key.
  PUBLIC_APP_URL              — e.g. 'https://civicview.app'. Used
                                to build the link to /admin in the
                                email body. Falls back to a sensible
                                default if unset.

Design choices:
  • Real-time, per-report. No batching / digest yet. If a single
    abuser spams 50 reports the admin gets 50 emails — accept the
    noise for now; rate-limit when needed (likely an email-per-
    target-per-N-hours rule, deferred until we see real volume).
  • Fired from BackgroundTasks so the user reporting the content
    doesn't pay for the email round-trip in their request latency.
    Failures don't surface to the reporter — they just log.
  • One email per ADMIN_EMAILS entry (one-to-one), not one with the
    whole list in the To. Keeps each admin's inbox clean and
    Resend's per-recipient send logs sensible.
"""
from __future__ import annotations

import html as _html
import logging
import os
from typing import Optional

import httpx

from app.services.log_redaction import mask_email


logger = logging.getLogger(__name__)

_RESEND_URL = "https://api.resend.com/emails"
_DEFAULT_FROM = "CivicView <onboarding@resend.dev>"
# Match the kind labels the admin UI uses so the email reads the
# same way the queue does.
_KIND_LABELS = {
    "post": "Rep post",
    "post_comment": "Comment on post",
    "poll": "Citizen poll",
    "poll_comment": "Comment on poll",
}


def _admin_emails() -> list[str]:
    """Parse ADMIN_EMAILS into a list. Same parser shape as
    services/admin_auth.py — kept in lockstep so notifications and
    auth use the same allowlist. Empty / unset → []."""
    raw = (os.getenv("ADMIN_EMAILS") or "").strip()
    if not raw:
        return []
    return [p.strip() for p in raw.split(",") if p.strip()]


def _enabled() -> bool:
    """Notifications are gated on BOTH (a) the API key being set AND
    (b) the explicit enable flag (defaults true when key is set)."""
    if not (os.getenv("RESEND_API_KEY") or "").strip():
        return False
    flag = (os.getenv("REPORT_NOTIFICATIONS_ENABLED") or "true").strip().lower()
    return flag in {"true", "1", "yes"}


def _public_app_url() -> str:
    return (os.getenv("PUBLIC_APP_URL") or "https://civicview.app").rstrip("/")


def notification_send(
    *,
    to: str,
    subject: str,
    html_body: str,
    text_body: Optional[str] = None,
    reply_to: Optional[str] = None,
) -> bool:
    """Send a single email via Resend. Returns True on 2xx, False
    otherwise (logged). Synchronous — call from a BackgroundTask or
    accept the latency cost. reply_to: where a reply goes, when that is
    not the sender (2026-12-30)."""
    api_key = (os.getenv("RESEND_API_KEY") or "").strip()
    if not api_key:
        logger.info("notification_send: RESEND_API_KEY not set — no-op.")
        return False
    from_addr = (os.getenv("NOTIFICATION_FROM_EMAIL") or _DEFAULT_FROM).strip()
    payload: dict = {
        "from": from_addr,
        "to": [to],
        "subject": subject,
        "html": html_body,
    }
    if text_body:
        payload["text"] = text_body
    if reply_to:
        payload["reply_to"] = reply_to
    try:
        # Short timeout — we're already inside a background task and
        # don't want a slow provider to pile up tasks during a
        # report surge.
        resp = httpx.post(
            _RESEND_URL,
            json=payload,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            timeout=10.0,
        )
    except httpx.RequestError as e:
        logger.warning("notification_send: network error %s — skipping.", e)
        return False
    if 200 <= resp.status_code < 300:
        return True
    logger.warning(
        "notification_send: provider returned %s — body=%s",
        resp.status_code, resp.text[:300],
    )
    return False


def notify_new_report(
    *,
    kind: str,
    target_id: int,
    reason: str,
    detail: Optional[str] = None,
    reporter_name: str = "(unknown)",
    target_preview: str = "",
    context_official_id: Optional[str] = None,
) -> None:
    """Fire-and-forget notification to every admin in ADMIN_EMAILS.

    Caller responsibility: build the payload from the report row +
    target, then schedule this via BackgroundTasks so it runs after
    the report's own commit. Errors here never propagate — admin
    notifications are nice-to-have, not load-bearing.
    """
    if not _enabled():
        return
    recipients = _admin_emails()
    if not recipients:
        logger.info("notify_new_report: no ADMIN_EMAILS configured — no-op.")
        return

    kind_label = _KIND_LABELS.get(kind, kind)
    subject = f"[CivicView] New report: {kind_label} — {reason}"

    # Build a richer link than just /admin — include a hash so the
    # admin can ctrl-F to find the row. Frontend doesn't deep-link
    # on the hash yet, but it costs nothing and is forward-
    # compatible with that improvement.
    admin_url = f"{_public_app_url()}/admin#{kind}-{target_id}"
    page_url = (
        f"{_public_app_url()}/?page={context_official_id}"
        if context_official_id else None
    )

    # Escape user-supplied strings before splicing into the HTML
    # body. The reporter's display name, the target snippet, and
    # the report reason / detail all come from user input.
    safe_reporter = _html.escape(reporter_name)
    safe_reason = _html.escape(reason)
    safe_detail = _html.escape(detail or "")
    safe_preview = _html.escape(target_preview or "")

    detail_block = (
        f'<p style="margin:8px 0 0;color:#555;font-style:italic;">'
        f'Reporter note: {safe_detail}</p>'
        if safe_detail else ""
    )
    page_link_html = (
        f'<p style="margin:14px 0 0;"><a href="{page_url}" '
        f'style="color:#1e6b56;">View the page in context →</a></p>'
        if page_url else ""
    )
    html_body = f"""\
<div style="font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,sans-serif;
            color:#222;max-width:560px;line-height:1.5;">
  <h2 style="margin:0 0 6px;font-size:18px;">New report in the moderation queue</h2>
  <p style="margin:0 0 14px;color:#555;font-size:14px;">
    Reported by <strong>{safe_reporter}</strong> &mdash; reason: <strong>{safe_reason}</strong>
  </p>
  <div style="background:#f4f4f6;border:1px solid #e1e1e6;border-radius:8px;
              padding:12px 14px;font-size:14px;">
    <div style="font-weight:700;margin-bottom:4px;">{kind_label}</div>
    <div>{safe_preview or '<em>(empty content)</em>'}</div>
    {detail_block}
  </div>
  <p style="margin:18px 0 6px;">
    <a href="{admin_url}" style="background:#1e6b56;color:white;text-decoration:none;
       padding:10px 16px;border-radius:6px;font-weight:600;display:inline-block;">
       Open the queue
    </a>
  </p>
  {page_link_html}
  <hr style="margin:24px 0;border:0;border-top:1px solid #e1e1e6;" />
  <p style="font-size:12px;color:#888;margin:0;">
    Sent because your email is on the ADMIN_EMAILS allowlist.
    To stop receiving these, set REPORT_NOTIFICATIONS_ENABLED=false
    on Render or remove your address from ADMIN_EMAILS.
  </p>
</div>
"""
    text_body = (
        f"New report — {kind_label}\n"
        f"Reporter: {reporter_name}\n"
        f"Reason: {reason}\n"
        + (f"Detail: {detail}\n" if detail else "")
        + f"\nContent: {target_preview}\n"
        + f"\nOpen the queue: {admin_url}\n"
        + (f"View page: {page_url}\n" if page_url else "")
    )

    for addr in recipients:
        ok = notification_send(
            to=addr,
            subject=subject,
            html_body=html_body,
            text_body=text_body,
        )
        if ok:
            logger.info(
                "notify_new_report: sent to %s (kind=%s target_id=%d).",
                mask_email(addr), kind, target_id,
            )


# Same kind-label set used by the appeals UI so the email subject
# line matches what the admin sees in /admin/appeals.
_APPEAL_KIND_LABELS = {
    "post":               "Hidden post",
    "post_comment":       "Hidden comment",
    "poll":               "Hidden poll",
    "poll_comment":       "Hidden poll comment",
    "suspension_rep":     "Rep suspension",
    "suspension_citizen": "Citizen suspension",
    "suspension_candidate": "Candidate suspension",
}


def notify_new_appeal(
    *,
    target_kind: str,
    target_id: int,
    appellant_name: str,
    appellant_email: str,
    rationale: str,
) -> None:
    """Email every admin in ADMIN_EMAILS when an appeal arrives.

    Mirror of notify_new_report: same fire-and-forget shape, same
    HTML escaping for user-supplied strings, one send per admin
    recipient. Subject line tagged so admins can route appeals into
    a dedicated mailbox folder if they want.
    """
    if not _enabled():
        return
    recipients = _admin_emails()
    if not recipients:
        logger.info("notify_new_appeal: no ADMIN_EMAILS configured — no-op.")
        return

    kind_label = _APPEAL_KIND_LABELS.get(target_kind, target_kind)
    subject = f"[CivicView] New appeal: {kind_label}"
    admin_url = f"{_public_app_url()}/admin/appeals"

    safe_name = _html.escape(appellant_name or "(unknown)")
    safe_email = _html.escape(appellant_email or "")
    safe_rationale = _html.escape(rationale or "")

    html_body = f"""\
<div style="font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,sans-serif;
            color:#222;max-width:560px;line-height:1.5;">
  <h2 style="margin:0 0 6px;font-size:18px;">New appeal in the queue</h2>
  <p style="margin:0 0 14px;color:#555;font-size:14px;">
    <strong>{kind_label}</strong> — appeal filed by <strong>{safe_name}</strong>
    &lt;{safe_email}&gt;
  </p>
  <div style="background:#f4f4f6;border:1px solid #e1e1e6;border-radius:8px;
              padding:12px 14px;font-size:14px;white-space:pre-wrap;">
    <div style="font-weight:700;margin-bottom:6px;">Their rationale:</div>
    {safe_rationale}
  </div>
  <p style="margin:18px 0 6px;">
    <a href="{admin_url}" style="background:#1e6b56;color:white;text-decoration:none;
       padding:10px 16px;border-radius:6px;font-weight:600;display:inline-block;">
       Open the appeals queue
    </a>
  </p>
  <hr style="margin:24px 0;border:0;border-top:1px solid #e1e1e6;" />
  <p style="font-size:12px;color:#888;margin:0;">
    Sent because your email is on the ADMIN_EMAILS allowlist.
    To stop receiving these, set REPORT_NOTIFICATIONS_ENABLED=false
    on Render or remove your address from ADMIN_EMAILS.
  </p>
</div>
"""
    text_body = (
        f"New appeal — {kind_label}\n"
        f"Appellant: {appellant_name} <{appellant_email}>\n\n"
        f"Rationale:\n{rationale}\n\n"
        f"Open the queue: {admin_url}\n"
    )

    for addr in recipients:
        ok = notification_send(
            to=addr,
            subject=subject,
            html_body=html_body,
            text_body=text_body,
        )
        if ok:
            logger.info(
                "notify_new_appeal: sent to %s (kind=%s target_id=%d).",
                mask_email(addr), target_kind, target_id,
            )


def notify_appeal_decision(
    *,
    appellant_email: str,
    appellant_name: str,
    target_kind: str,
    decision: str,
    admin_note: Optional[str] = None,
) -> None:
    """Email the appellant when their appeal is decided.

    Decision is 'granted' or 'denied'. Admin's optional note is
    included verbatim (HTML-escaped). Sender / from-address reuses
    the same NOTIFICATION_FROM_EMAIL config as report notifications.
    """
    if not _enabled():
        return
    if not appellant_email:
        logger.info("notify_appeal_decision: no appellant email — no-op.")
        return

    kind_label = _APPEAL_KIND_LABELS.get(target_kind, target_kind)
    headline = "Your appeal was granted" if decision == "granted" else "Your appeal was denied"
    subject = f"[CivicView] {headline} — {kind_label}"

    safe_name = _html.escape(appellant_name or "")
    safe_note = _html.escape(admin_note or "")

    granted_body = (
        '<p style="margin:0 0 12px;">Your content has been restored, '
        'or your account is no longer suspended. You should see the '
        'change reflected immediately the next time you sign in.</p>'
    )
    denied_body = (
        '<p style="margin:0 0 12px;">An admin reviewed your appeal '
        'and decided to uphold the moderation decision. This is the '
        'final outcome on this item — you can&rsquo;t re-appeal it. '
        'If you think the decision is wrong on substantive grounds, '
        'email civicview@civicview.app with additional context and '
        'an admin will take another look manually.</p>'
    )
    body_block = granted_body if decision == "granted" else denied_body
    note_block = (
        f'<div style="background:#f4f4f6;border:1px solid #e1e1e6;'
        f'border-radius:8px;padding:12px 14px;font-size:14px;'
        f'white-space:pre-wrap;margin:12px 0;">'
        f'<div style="font-weight:700;margin-bottom:6px;">Admin note:</div>'
        f'{safe_note}</div>'
        if safe_note else ""
    )

    html_body = f"""\
<div style="font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,sans-serif;
            color:#222;max-width:560px;line-height:1.5;">
  <h2 style="margin:0 0 6px;font-size:18px;">{headline}</h2>
  <p style="margin:0 0 12px;color:#555;font-size:14px;">
    {('Hi ' + safe_name + ',') if safe_name else 'Hi,'} this is about your appeal of: <strong>{kind_label}</strong>.
  </p>
  {body_block}
  {note_block}
  <hr style="margin:24px 0;border:0;border-top:1px solid #e1e1e6;" />
  <p style="font-size:12px;color:#888;margin:0;">
    Reply directly to this email to reach a CivicView admin.
  </p>
</div>
"""
    text_body = (
        f"{headline} — {kind_label}\n\n"
        f"{('Hi ' + appellant_name + ',') if appellant_name else 'Hi,'}\n\n"
        + ("Your content has been restored / suspension lifted. "
           "Sign in to confirm.\n\n" if decision == "granted"
           else "An admin upheld the moderation decision. This is "
                "final on this item; you can't re-appeal it. Email "
                "civicview@civicview.app if you have additional "
                "context for manual review.\n\n")
        + (f"Admin note:\n{admin_note}\n\n" if admin_note else "")
    )

    notification_send(
        to=appellant_email,
        subject=subject,
        html_body=html_body,
        text_body=text_body,
    )


# Where each kind of account signs in, for the suspension email.
_SIGN_IN_PLACE = {
    "citizen": "sign in with Citizen login",
    "rep": "open your page and sign in with Rep Login",
    "candidate": "open your campaign page and sign in with Candidate Login",
}


def notify_account_suspended(
    *,
    email: str,
    name: str,
    account_kind: str,
    reason: Optional[str],
) -> bool:
    """Email the owner of a newly suspended account: the reason the
    admin gave and how to appeal (2026-10-26).

    A suspended account can't sign in, so an in-app notice would never
    be read. The appeal itself happens on the sign-in form: signing in
    shows the suspension and a box to explain why it was wrong, once
    per suspension, within 30 days. Returns True when the provider
    accepted the email."""
    if not _enabled():
        return False
    if not email:
        logger.info("notify_account_suspended: no email on the account; nothing sent.")
        return False

    from app.routers.appeals import APPEAL_WINDOW_DAYS

    app_url = _public_app_url()
    place = _SIGN_IN_PLACE.get(account_kind, "sign in")
    safe_name = _html.escape(name or "")
    safe_reason = _html.escape(reason or "")
    subject = "[CivicView] Your account has been suspended"
    reason_block = (
        '<div style="background:#f4f4f6;border:1px solid #e1e1e6;'
        'border-radius:8px;padding:12px 14px;font-size:14px;'
        'white-space:pre-wrap;margin:12px 0;">'
        '<div style="font-weight:700;margin-bottom:6px;">Reason given:</div>'
        f'{safe_reason}</div>'
        if safe_reason else ""
    )
    html_body = f"""\
<div style="font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,sans-serif;
            color:#222;max-width:560px;line-height:1.5;">
  <h2 style="margin:0 0 6px;font-size:18px;">Your CivicView account has been suspended</h2>
  <p style="margin:0 0 12px;color:#555;font-size:14px;">
    {('Hi ' + safe_name + ',') if safe_name else 'Hi,'} a CivicView admin suspended your account.
    While it is suspended you can't sign in or post.
  </p>
  {reason_block}
  <p style="margin:0 0 12px;">
    <strong>If you think this was a mistake, you can appeal.</strong>
    Go to <a href="{app_url}">{_html.escape(app_url)}</a>, {place} using
    your email and password. The form will show the suspension and a box to tell us why
    it should be lifted. You can appeal once, within {APPEAL_WINDOW_DAYS} days of the suspension.
  </p>
  <hr style="margin:24px 0;border:0;border-top:1px solid #e1e1e6;" />
  <p style="font-size:12px;color:#888;margin:0;">
    You can also email civicview@civicview.app.
  </p>
</div>
"""
    text_body = (
        "Your CivicView account has been suspended\n\n"
        f"{('Hi ' + name + ',') if name else 'Hi,'} a CivicView admin suspended your account. "
        "While it is suspended you can't sign in or post.\n\n"
        + (f"Reason given:\n{reason}\n\n" if reason else "")
        + "If you think this was a mistake, you can appeal. "
        f"Go to {app_url}, {place} using your email and password. "
        "The form will show the suspension and a box to tell us why it should be lifted. "
        f"You can appeal once, within {APPEAL_WINDOW_DAYS} days of the suspension.\n\n"
        "You can also email civicview@civicview.app.\n"
    )
    sent = notification_send(to=email, subject=subject, html_body=html_body, text_body=text_body)
    logger.info("Suspension email to %s sent=%s", mask_email(email), sent)
    return sent


def notify_page_request(
    *,
    name: str,
    email: str,
    office: str,
    state: str,
    place: Optional[str],
    election: Optional[str],
    proof_url: str,
    note: Optional[str],
) -> bool:
    """Email every admin that a candidate asked for a page (2026-12-30).

    A reply goes to the candidate. True when at least one admin's email
    was accepted, so the caller can mark the request as delivered.

    REPORT_NOTIFICATIONS_ENABLED doesn't apply: it silences reports,
    which also wait in the queue on /admin. A page request has no queue,
    so this email is how anyone finds out about it.
    """
    recipients = _admin_emails()
    if not recipients:
        logger.warning("notify_page_request: ADMIN_EMAILS is empty, so nobody was told.")
        return False

    # One line each: the subject is a header, and the text version
    # should not be able to fake a second field.
    def one_line(value: Optional[str]) -> str:
        return " ".join((value or "").split())

    where = ", ".join(p for p in (one_line(place), state) if p)
    rows = [
        ("Name", one_line(name)),
        ("Email", one_line(email)),
        ("Office", one_line(office)),
        ("Where", where),
        ("Election", one_line(election) or "Not given"),
        ("Link", one_line(proof_url)),
    ]
    subject = f"[CivicView] Page request: {one_line(office)}, {where}"[:180]
    intro = "Someone running for office asked for a CivicView page. Reply to this email to answer them."
    steps = [
        "Check the name against the official candidate list for that race. The link above is theirs, so open it with care.",
        "Add the whole race, with every candidate on that list, not only this one.",
        "Then create the account and send them their sign-in.",
    ]
    note_text = (note or "").strip()

    rows_html = "".join(
        '<tr><td style="padding:4px 14px 4px 0;color:#666;vertical-align:top;">'
        f'{label}</td><td style="padding:4px 0;">{_html.escape(value)}</td></tr>'
        for label, value in rows
    )
    note_html = (
        '<p style="margin:12px 0 0;white-space:pre-wrap;"><strong>Their note:</strong> '
        f'{_html.escape(note_text)}</p>' if note_text else ""
    )
    steps_html = "".join(f'<li style="margin-bottom:4px;">{s}</li>' for s in steps)
    html_body = f"""\
<div style="font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,sans-serif;
            color:#222;max-width:560px;line-height:1.5;">
  <h2 style="margin:0 0 6px;font-size:18px;">New candidate page request</h2>
  <p style="margin:0 0 14px;color:#555;font-size:14px;">{intro}</p>
  <div style="background:#f4f4f6;border:1px solid #e1e1e6;border-radius:8px;
              padding:12px 14px;font-size:14px;">
    <table style="border-collapse:collapse;font-size:14px;">{rows_html}</table>
    {note_html}
  </div>
  <p style="margin:18px 0 6px;font-weight:600;">What to do</p>
  <ol style="margin:0;padding-left:20px;font-size:14px;">{steps_html}</ol>
  <hr style="margin:24px 0;border:0;border-top:1px solid #e1e1e6;" />
  <p style="font-size:12px;color:#888;margin:0;">
    Sent because your email is on the ADMIN_EMAILS allowlist.
  </p>
</div>
"""
    text_body = (
        "New candidate page request\n\n"
        f"{intro}\n\n"
        + "".join(f"{label}: {value}\n" for label, value in rows)
        + (f"\nTheir note:\n{note_text}\n" if note_text else "")
        + "\nWhat to do\n"
        + "".join(f"{i}. {s}\n" for i, s in enumerate(steps, 1))
    )

    delivered = False
    for addr in recipients:
        ok = notification_send(
            to=addr, subject=subject, html_body=html_body, text_body=text_body,
            reply_to=one_line(email),
        )
        if ok:
            delivered = True
            logger.info("notify_page_request: sent to %s.", mask_email(addr))
    return delivered

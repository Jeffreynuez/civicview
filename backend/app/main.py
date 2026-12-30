# CivicView — backend FastAPI entrypoint.
# Copyright (c) 2026 Jeffrey De La Nuez. All rights reserved.
# Proprietary and confidential. See LICENSE at the repository root.

import os

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text
from fastapi.middleware.cors import CORSMiddleware

from app.middleware.body_limit import BodySizeLimitMiddleware
from app.services.runtime_env import is_production as _is_production
from app.services.congress_calendar import current_congress
from app.middleware.csrf import CsrfMiddleware
from app.middleware.force_2fa import Force2FAMiddleware
from app.middleware.rate_limit import EngagementRateLimitMiddleware
from contextlib import asynccontextmanager
import logging

from app.routers import (
    congress,
    states,
    address,
    events,
    state_officials,
    local_officials,
    elections,
    candidates,
    federal_officials,
    google_civic,
    auth as auth_router,
    auth_citizen as auth_citizen_router,
    auth_candidate as auth_candidate_router,
    pages as pages_router,
    citizen_polls as citizen_polls_router,
    waitlist as waitlist_router,
    page_requests as page_requests_router,
    activity as activity_router,
    feed as feed_router,
    ai as ai_router,
    admin as admin_router,
    admin_transitions as admin_transitions_router,
    election_reminders as election_reminders_router,
    former as former_router,
    appeals as appeals_router,
    bills as bills_router,
    ballot_measures as ballot_measures_router,
    bill_reactions as bill_reactions_router,
    votes as votes_router,
    eos as eos_router,
    notifications as notifications_router,
    tracked as tracked_router,
    saved as saved_router,
    two_factor as two_factor_router,
    billing as billing_router,
    identity_verification as idme_router,
    csrf as csrf_router,
    stats as stats_router,
    poll_demographics as poll_demographics_router,
)
from app.db import health_engine as _health_engine, init_db, wait_for_database
from app.seed import (
    backfill_demo_citizen_subscriptions,
    maybe_run_fresh_start_wipe,
    seed_bill_summaries,
    seed_demo_accounts,
    seed_demo_candidates,
    seed_demo_citizens,
)

logging.basicConfig(level=logging.INFO)
# Mask API keys, tokens and street addresses in log output, and stop
# httpx from logging every outbound URL at INFO (audit S6).
from app.services.log_redaction import install as _install_log_redaction  # noqa: E402

_install_log_redaction()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("CivicView API starting up...")
    # Audit O3: in production, refuse to start without a real database
    # and log every missing setting that turns a feature off.
    from app.services.runtime_env import check_production_config
    check_production_config()

    # Create tables (idempotent) and apply the auto-migrate. Audit O2:
    # in production a failure here stops the boot, so Render keeps the
    # previous deploy live instead of swapping in a version whose
    # database no longer matches its models. In development it is
    # logged and the read-only endpoints (Congress, States, etc.) still
    # work without the pages schema, as before.
    db_ready = False
    try:
        wait_for_database()
        init_db()
        db_ready = True
    except Exception:
        if _is_production():
            logger.critical(
                "Database setup failed at startup. Refusing to start in "
                "production so the previous deploy stays live.",
                exc_info=True,
            )
            raise
        logger.exception("Pages DB init failed; read-only endpoints will still work.")

    # Seeds and housekeeping. Failures here are logged and never stop
    # the boot, in any environment.
    if db_ready:
        try:
            # One-shot pre-launch cleanup gated by CIVICVIEW_WIPE_REP_DEMO.
            # Runs BEFORE seed so a fresh-start deploy ends with empty
            # tables, not "wiped and then re-seeded." Unset the env var
            # after the wipe boot to prevent repeated runs.
            maybe_run_fresh_start_wipe()
            # Account rules of 2026-10-03: canonical districts, no two
            # citizens with one name, name_key filled for the unique
            # index. Runs before the seeds so a seeded citizen is checked
            # against clean keys. See services/citizen_account_repair.py.
            try:
                from app.services.citizen_account_repair import repair_citizen_accounts
                repair_citizen_accounts()
            except Exception:
                logger.exception(
                    "Citizen account repair failed at boot; non-fatal, retries next boot.",
                )
            seed_demo_accounts()
            seed_demo_citizens()
            seed_demo_candidates()
            # Task #88 hotfix — flip is_subscribed=True + status='demo' on
            # any existing demo-citizen row that pre-dates the
            # subscription columns. New signups already get the grant at
            # creation time (auth_citizen.demo_signup); this catches the
            # rows the auto-migrate backfilled with False. Idempotent —
            # only touches rows that still need updating.
            backfill_demo_citizen_subscriptions()
            # Increment 4 (demo-sunset PRD §D2) — stamp authored_verified on
            # engagement rows written before the column existed. Convergent
            # and idempotent: rep/candidate rows become True (page owners are
            # vetted at claim time), citizen rows inherit the author's
            # CURRENT verified flag, and everything else stays False. Runs
            # ahead of any ID.me launch on purpose — after the flip there is
            # no way to reconstruct what a row's author was at write time.
            try:
                from app.services.authored_verified_backfill import backfill_authored_verified
                backfill_authored_verified()
            except Exception:
                logger.exception(
                    "authored_verified backfill failed at boot — non-fatal, retries next boot.",
                )
            # Pre-fetched CRS bill summaries — populates the bill_summaries
            # cache so the rep-profile Bills tab gets instant Summary
            # expansions on day one without Congress.gov round-trips.
            seed_bill_summaries()
            # Data-retention jobs (expired accounts, reset tokens, orphaned
            # rows, old login attempts). Also re-run once a day by the
            # loop below, so deletion no longer waits for a deploy
            # (audit O7). See app/services/maintenance.py.
            from app.services.maintenance import run_retention_jobs
            run_retention_jobs()
        except Exception:
            logger.exception("Pages DB seed failed; read-only endpoints will still work.")

    # ── Warm the Congress data cache (load-time perf, Task #29) ───────
    # CongressService keeps a per-process in-memory cache that is EMPTY on
    # every boot/redeploy, so the first visitor to each endpoint would
    # otherwise pay the live Congress.gov round-trip. Pre-fetch the hot,
    # high-traffic paths (full member directory + committees) in the
    # background so requests are warm by the time users arrive. We warm
    # the SAME service instance the /api/congress routes use, so the
    # populated cache is the one that serves traffic. Fully non-blocking:
    # startup returns immediately and any failure is swallowed.
    import asyncio as _asyncio

    async def _warm_congress_cache():
        try:
            from app.routers.congress import service as _cs
            await _cs.get_all_members()
            try:
                await _cs.get_committees()
            except Exception:
                pass
            logger.info("Congress cache warmup complete.")
        except Exception:
            logger.exception("Congress cache warmup failed — non-fatal.")

    try:
        _asyncio.get_event_loop().create_task(_warm_congress_cache())
    except Exception:
        logger.exception("Could not schedule Congress cache warmup — non-fatal.")

    # Officials' names a citizen can't take (services/display_names.py,
    # 2026-10-03). Built here, off the request path, because the first
    # build may fetch the Congress roster; otherwise the first sign-up
    # after a deploy would wait for it.
    async def _warm_reserved_names():
        try:
            from app.services.display_names import reserved_name_keys
            await _asyncio.to_thread(reserved_name_keys)
        except Exception:
            logger.exception("Reserved-name warmup failed; non-fatal, it builds on the first sign-up.")
            return
        # Then report any existing citizen who has one of those names
        # (log for review, never renamed; see citizen_account_repair).
        if db_ready:
            try:
                from app.services.citizen_account_repair import flag_official_name_matches
                await _asyncio.to_thread(flag_official_name_matches)
            except Exception:
                logger.exception("Official-name check failed; non-fatal.")

    try:
        _asyncio.get_event_loop().create_task(_warm_reserved_names())
    except Exception:
        logger.exception("Could not schedule the reserved-name warmup; non-fatal.")

    # ── Daily data-retention jobs (audit O7) ─────────────────────────
    # The boot run above covers a fresh process; this repeats the same
    # idempotent jobs every 24 hours for as long as the process lives.
    retention_task = None
    if db_ready:
        import asyncio as _retention_asyncio
        from app.services.maintenance import RETENTION_INTERVAL_SECONDS, run_retention_jobs

        from app.services.page_requests import FIRST_SEND_DELAY_SECONDS, send_unsent_page_requests

        async def _retention_loop():
            # Email never goes out on the boot path, so page requests
            # nobody was told about are sent a minute after boot, then
            # with each daily run (2026-12-30).
            await _retention_asyncio.sleep(FIRST_SEND_DELAY_SECONDS)
            while True:
                try:
                    await _retention_asyncio.to_thread(send_unsent_page_requests)
                except Exception:
                    logger.exception("Unsent candidate page requests: retrying in 24 hours.")
                await _retention_asyncio.sleep(RETENTION_INTERVAL_SECONDS)
                try:
                    results = await _retention_asyncio.to_thread(run_retention_jobs)
                    logger.info("Daily retention jobs: %s", results)
                except Exception:
                    logger.exception("Daily retention jobs failed; retrying in 24 hours.")

        retention_task = _retention_asyncio.get_event_loop().create_task(_retention_loop())

    # ── Weekly civic digest scheduler (Task #104) ────────────────────
    # Env-gated (DIGEST_ENABLED=true) in-process loop: sleeps until the
    # next Saturday 09:00 America/New_York, runs send_weekly_digests in
    # a fresh session, repeats. No new Render service needed; the
    # per-citizen digest_last_sent_at idempotency in the sender means
    # restarts/redeploys on send day can't double-send. If the process
    # happens to be asleep at 9am Saturday (Render restart), the next
    # boot's loop just targets the following Saturday — acceptable for
    # a courtesy digest; switch to a Render Cron Job if precision ever
    # matters.
    digest_task = None
    if os.getenv("DIGEST_ENABLED", "").strip().lower() in ("1", "true", "yes"):
        import asyncio
        from datetime import datetime, timedelta
        from zoneinfo import ZoneInfo

        async def _digest_loop():
            tz = ZoneInfo("America/New_York")
            while True:
                now = datetime.now(tz)
                days_ahead = (5 - now.weekday()) % 7  # Saturday = 5
                target = (now + timedelta(days=days_ahead)).replace(
                    hour=9, minute=0, second=0, microsecond=0
                )
                if target <= now:
                    target += timedelta(days=7)
                wait = (target - now).total_seconds()
                logger.info("digest scheduler: next run %s (in %.0f h)", target, wait / 3600)
                await asyncio.sleep(wait)
                try:
                    from app.db import SessionLocal
                    from app.services.digest_service import send_weekly_digests

                    db = SessionLocal()
                    try:
                        await asyncio.to_thread(send_weekly_digests, db)
                    finally:
                        db.close()
                except Exception:
                    logger.exception("digest run failed — will retry next Saturday")

        digest_task = asyncio.get_event_loop().create_task(_digest_loop())
        logger.info("Weekly digest scheduler ENABLED (DIGEST_ENABLED set).")
    else:
        logger.info("Weekly digest scheduler disabled (set DIGEST_ENABLED=true to enable).")

    # ── Election reminders (2026-10-16) ──────────────────────────────
    # Env-gated (ELECTION_REMINDERS_ENABLED=true, default off). Every
    # LOOP_INTERVAL_SECONDS the job sends whatever is due: reminders go
    # out at about 10 a.m. in each recipient's local time, so the loop
    # runs all day rather than once. Each delivery is claimed with a
    # unique row first, so an old and a new instance overlapping during
    # a deploy cannot double-send. Check the admin preview before
    # turning it on. See app/services/election_reminders.py.
    reminders_task = None
    if db_ready:
        from app.services import election_reminders as _er

        if _er.reminders_enabled():
            import asyncio as _reminders_asyncio

            async def _reminders_loop():
                await _reminders_asyncio.sleep(30)
                while True:
                    try:
                        result = await _reminders_asyncio.to_thread(_er.run_due_with_session)
                        if result.get("reminders"):
                            logger.info("Election reminders sent: %s", result["reminders"])
                    except Exception:
                        logger.exception("Election reminders loop failed; retrying next interval.")
                    await _reminders_asyncio.sleep(_er.LOOP_INTERVAL_SECONDS)

            reminders_task = _reminders_asyncio.get_event_loop().create_task(_reminders_loop())
            logger.info("Election reminders ENABLED (%s set).", _er.ENV_FLAG)
        else:
            logger.info("Election reminders disabled (set %s=true to send; the admin preview works either way).",
                        _er.ENV_FLAG)

    # ── Former officials and candidates (2026-10-15, own loop 2026-10-16)
    # The daily pass that sends the notices dates call for and ends
    # tracking at the archive. It used to run inside the retention jobs,
    # synchronously at boot. Now: FIRST_PASS_DELAY_SECONDS after boot,
    # then once a day, and after RETRY_SECONDS when a pass left work (its
    # per-pass limit, or a failure). A database lock keeps two instances
    # from running it together; each notice is claimed per recipient.
    lifecycle_task = None
    if db_ready:
        import asyncio as _lifecycle_asyncio
        from app.services import page_lifecycle_job as _plj

        async def _lifecycle_loop():
            await _lifecycle_asyncio.sleep(_plj.FIRST_PASS_DELAY_SECONDS)
            while True:
                try:
                    result = await _lifecycle_asyncio.to_thread(_plj.run_pass_with_session)
                except Exception:
                    logger.exception("Former pages pass raised; retrying soon.")
                    result = {"work_left": True}
                wait = _plj.RETRY_SECONDS if (result or {}).get("work_left") else _plj.INTERVAL_SECONDS
                await _lifecycle_asyncio.sleep(wait)

        lifecycle_task = _lifecycle_asyncio.get_event_loop().create_task(_lifecycle_loop())

    # ── Summary pushes (2026-10-16) ──────────────────────────────────
    # Every LOOP_INTERVAL_SECONDS: one summary push per device whose
    # "Push alerts" setting is a daily or weekly summary, at its local
    # time, and one when quiet hours end for updates they held. The
    # first pass also runs the one-time digest_cadence -> push_cadence
    # migration. Off the boot path; a database lock and a per-device
    # claim keep an old and a new instance from both sending. See
    # app/services/push_summaries.py.
    summaries_task = None
    if db_ready:
        import asyncio as _summaries_asyncio
        from app.services import push_summaries as _ps

        async def _summaries_loop():
            await _summaries_asyncio.sleep(_ps.FIRST_PASS_DELAY_SECONDS)
            first = True
            while True:
                try:
                    await _summaries_asyncio.to_thread(_ps.run_pass_with_session, first)
                    first = False
                except Exception:
                    logger.exception("Summary push loop failed; retrying next interval.")
                await _summaries_asyncio.sleep(_ps.LOOP_INTERVAL_SECONDS)

        summaries_task = _summaries_asyncio.get_event_loop().create_task(_summaries_loop())

    # ── Official roll calls (2026-10-16) ─────────────────────────────
    # Keeps the stored House and Senate roll calls current and fills ten
    # years of history, from clerk.house.gov, senate.gov and Congress.gov
    # (no GovTrack). Starts two minutes after boot, never on the boot
    # path; hourly on weekday daytimes, every 6 hours otherwise, every
    # few minutes while history is still filling. A database advisory
    # lock keeps an old and a new instance from both running it during a
    # deploy. On by default in production only (off in tests and local
    # runs); ROLL_CALL_SYNC_ENABLED=true or false overrides that.
    # See app/services/roll_call_sync.py and GET /api/admin/roll-calls.
    roll_call_task = None
    if db_ready:
        from app.services import roll_call_sync as _rcs

        if _rcs.sync_enabled():
            import asyncio as _rc_asyncio

            async def _roll_call_loop():
                await _rc_asyncio.sleep(_rcs.FIRST_PASS_DELAY_SECONDS)
                while True:
                    try:
                        result = await _rcs.run_pass()
                    except Exception:
                        logger.exception("Roll-call sync pass raised; trying again after the short pause.")
                        result = {"failed": True}
                    await _rc_asyncio.sleep(_rcs.seconds_after_pass(result))

            roll_call_task = _rc_asyncio.get_event_loop().create_task(_roll_call_loop())
            logger.info("Roll-call sync ENABLED (first pass in %ss).", _rcs.FIRST_PASS_DELAY_SECONDS)
        else:
            logger.info("Roll-call sync off (on by default in production; set %s=true to run it here).",
                        _rcs.ENV_FLAG)

    # ── Bill updates (2026-10-17) ─────────────────────────────────────
    # Once a day after 9 a.m. Eastern: every federal bill someone tracks
    # is checked on Congress.gov, and its trackers get a bell row, a push
    # and, if they chose it, an email when something new happened. Off
    # the boot path; the day is claimed in job_runs and a database lock
    # keeps two instances from running together. On by default in
    # production only; BILL_UPDATES_ENABLED=true or false overrides that.
    # See app/services/bill_updates.py and GET /api/admin/bill-updates.
    bill_updates_task = None
    if db_ready:
        from app.services import bill_updates as _bu

        if _bu.updates_enabled():
            import asyncio as _bu_asyncio

            async def _bill_updates_loop():
                await _bu_asyncio.sleep(_bu.FIRST_PASS_DELAY_SECONDS)
                while True:
                    try:
                        await _bu.run_pass()
                    except Exception:
                        logger.exception("Bill updates pass raised; trying again at the next interval.")
                    await _bu_asyncio.sleep(_bu.LOOP_INTERVAL_SECONDS)

            bill_updates_task = _bu_asyncio.get_event_loop().create_task(_bill_updates_loop())
            logger.info("Bill updates ENABLED (daily after %s a.m. Eastern).", _bu.RUN_HOUR_ET)
        else:
            logger.info("Bill updates off (on by default in production; set %s=true to run it here).",
                        _bu.ENV_FLAG)

    yield
    if bill_updates_task is not None:
        bill_updates_task.cancel()
    if roll_call_task is not None:
        roll_call_task.cancel()
    try:
        # The long-lived client for the official vote sites (also used by
        # request-time fetches, so closed whether or not the sync ran).
        from app.services import official_http as _oh
        await _oh.aclose()
    except Exception:
        logger.debug("official_http client close failed", exc_info=True)
    if retention_task is not None:
        retention_task.cancel()
    if digest_task is not None:
        digest_task.cancel()
    if reminders_task is not None:
        reminders_task.cancel()
    if summaries_task is not None:
        summaries_task.cancel()
    if lifecycle_task is not None:
        lifecycle_task.cancel()
    logger.info("CivicView API shutting down...")


# Interactive docs (/docs, /redoc, /openapi.json) are off in production
# unless ENABLE_API_DOCS is set: they add nothing for users and hand a
# map of every endpoint to anyone probing api.civicview.app (audit S14).
_docs_on = (not _is_production()) or (os.getenv("ENABLE_API_DOCS") or "").strip().lower() in ("1", "true", "yes")

app = FastAPI(
    title="CivicView API",
    description="API for US political representative data",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs" if _docs_on else None,
    redoc_url="/redoc" if _docs_on else None,
    openapi_url="/openapi.json" if _docs_on else None,
)

# CORS allow-list. Defaults cover local development (localhost +
# 127.0.0.1 + the Tailscale IP used for phone testing). Production
# overrides via the ALLOWED_ORIGINS env var, comma-separated, e.g.:
#
#   ALLOWED_ORIGINS=https://civicview.app,https://www.civicview.app
#
# Whitespace around each entry is stripped. Empty entries are dropped.
_DEFAULT_ALLOWED = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://100.127.231.86:3000",
]
_env_origins = os.getenv("ALLOWED_ORIGINS", "").strip()
ALLOWED_ORIGINS = (
    [o.strip() for o in _env_origins.split(",") if o.strip()]
    if _env_origins
    else _DEFAULT_ALLOWED
)

# CSRF middleware (Task #31, Phase 2). Validates X-CSRF-Token on
# state-changing requests against the HMAC of any currently-active
# session token. Registered BEFORE CORS so it sits INSIDE the CORS
# wrapper — every response (including the 403s this middleware emits
# on token mismatch) flows back out through CORS, which adds the
# Access-Control-Allow-* headers the browser needs. Reversing this
# order causes 403 responses to ship without CORS headers, which the
# browser treats as a CORS failure ("Failed to fetch" in the JS
# console) and the frontend's retry-on-csrf-mismatch path never fires.
# Starlette's add_middleware inserts at the FRONT of the user middleware
# list, so the LAST add wraps everything inside — hence CORS goes last.
# Server-side FORCE_2FA_ENABLED gate (audit S8). Inert unless the env
# var is set. Added before CsrfMiddleware so it runs after it.
app.add_middleware(Force2FAMiddleware)
app.add_middleware(CsrfMiddleware)
# Engagement write rate limiting (Task #101). Added after CsrfMiddleware
# → runs before it (Starlette executes later-added middleware first), so
# scripted spray gets a cheap 429 before any CSRF/token work.
app.add_middleware(EngagementRateLimitMiddleware)
# Request body caps (audit S12): 1 MB, 6 MB for multipart uploads.
# Added after the others so it runs first, but before CORS so a 413
# still carries CORS headers.
app.add_middleware(BodySizeLimitMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Public read-only caching (load-time perf, Task #29) ───────────────
# The reference-data endpoints below return identical PUBLIC data for
# every viewer (Congress members, officials, bills, votes, elections,
# events, stats — no per-user variation), so we let the browser and the
# Cloudflare edge cache them. This cuts repeat-load latency and offloads
# the live Congress.gov fan-out from the request path. Personalized /
# auth / write endpoints (pages feed, polls, tracked, saved, auth, admin,
# billing, notifications) are deliberately NOT matched, so nothing
# user-specific is ever served from a shared cache. We also skip any
# response that sets a cookie, as a belt-and-suspenders guard.
#
# NOTE: Cloudflare does not cache API JSON by default even with these
# headers — add a Cache Rule for these paths ("Eligible for cache",
# respect origin TTL) in the Cloudflare dashboard to get true edge
# caching. The header alone still enables browser-side caching today.
_CACHEABLE_PREFIXES = (
    "/api/congress", "/api/states", "/api/state-officials",
    "/api/local-officials", "/api/federal-officials", "/api/elections",
    "/api/candidates", "/api/events", "/api/bills", "/api/votes",
    "/api/eos", "/api/stats", "/api/address", "/api/google-civic",
    "/api/photo-credits",
)
_PUBLIC_CACHE_CONTROL = "public, max-age=60, s-maxage=600, stale-while-revalidate=86400"


@app.middleware("http")
async def add_public_cache_headers(request, call_next):
    response = await call_next(request)
    try:
        if (
            request.method == "GET"
            and response.status_code == 200
            and request.url.path.startswith(_CACHEABLE_PREFIXES)
            and "cache-control" not in response.headers
            and "set-cookie" not in response.headers
        ):
            response.headers["Cache-Control"] = _PUBLIC_CACHE_CONTROL
    except Exception:
        # Best-effort: a header tweak must never break a response.
        pass
    return response


app.include_router(congress.router, prefix="/api/congress", tags=["Congress"])
app.include_router(states.router, prefix="/api/states", tags=["States"])
app.include_router(address.router, prefix="/api/address", tags=["Address Lookup"])
app.include_router(events.router, prefix="/api/events", tags=["Events"])
app.include_router(state_officials.router, prefix="/api/state-officials", tags=["State Officials"])
app.include_router(local_officials.router, prefix="/api/local-officials", tags=["Local Officials"])
app.include_router(elections.router, prefix="/api/elections", tags=["Elections"])
app.include_router(candidates.router, prefix="/api/candidates", tags=["Candidates"])
app.include_router(federal_officials.router, prefix="/api/federal-officials", tags=["Federal Officials"])
app.include_router(google_civic.router, prefix="/api/google-civic", tags=["Google Civic"])
app.include_router(auth_router.router, prefix="/api/auth", tags=["Pages — Auth"])
app.include_router(auth_citizen_router.router, prefix="/api/citizen-auth", tags=["Pages — Citizen Auth"])
app.include_router(auth_candidate_router.router, prefix="/api/candidate-auth", tags=["Pages — Candidate Auth"])
app.include_router(csrf_router.router, prefix="/api/csrf", tags=["Pages — CSRF"])
app.include_router(pages_router.router, prefix="/api/pages", tags=["Pages — Feed"])
# Citizen polls — endpoints are split between page-scoped routes
# (/api/pages/{official_id}/citizen-polls) and standalone routes
# (/api/citizen-polls/...), so we mount with prefix="/api" rather than
# "/api/citizen-polls" — the path parts come from the route decorators.
app.include_router(citizen_polls_router.router, prefix="/api", tags=["Pages — Citizen Polls"])
app.include_router(waitlist_router.router, prefix="/api/waitlist", tags=["Pages — Citizen Waitlist"])
app.include_router(page_requests_router.router, prefix="/api/page-requests", tags=["Pages: candidate page requests"])
app.include_router(feed_router.router, prefix="/api/feed", tags=["Pages — Home Feed"])
app.include_router(activity_router.router, prefix="/api/activity", tags=["Pages — Activity Archive"])
app.include_router(ai_router.router, prefix="/api/ai", tags=["AI"])
# Former officials and candidates (2026-10-15): the admin Transitions
# tab, mounted before the general admin router so its paths win.
app.include_router(admin_transitions_router.router, prefix="/api/admin/transitions",
                   tags=["Admin: transitions"])
# Election reminders (2026-10-16): the admin preview, also mounted
# before the general admin router, and the citizen's on/off switch.
app.include_router(election_reminders_router.admin_router, prefix="/api/admin/election-reminders",
                   tags=["Admin: election reminders"])
# Official roll calls (2026-10-16): what the sync has stored and done.
app.include_router(votes_router.admin_router, prefix="/api/admin/roll-calls",
                   tags=["Admin: roll calls"])
app.include_router(admin_router.router, prefix="/api/admin", tags=["Admin"])
app.include_router(election_reminders_router.router, prefix="/api/election-reminders",
                   tags=["Election reminders"])
# The former account's dashboard (link a citizen account, opt-ins), the
# public citizen card with its Served as line, and former members for
# search. Personal, so never edge-cached.
app.include_router(former_router.router, prefix="/api/former", tags=["Former officials"])
# Appeals router declares its own paths under /api/appeals AND
# /api/me/appeals AND /api/admin/appeals/... so we mount with
# prefix="/api" rather than baking the segmentation into one prefix.
app.include_router(appeals_router.router, prefix="/api", tags=["Appeals"])
# Bills router — per-bill summary cache (CRS + Haiku translation).
app.include_router(bills_router.router, prefix="/api/bills", tags=["Bills"])
# Plain-English explanations of ballot measures (2026-10-24).
app.include_router(ballot_measures_router.router, prefix="/api/ballot-measures", tags=["Ballot measures"])
# Bill likes and dislikes (2026-10-03). Per-viewer, so deliberately
# outside the edge-cached /api/bills prefix; see the router's docstring.
app.include_router(bill_reactions_router.router, prefix="/api/engagement", tags=["Bill reactions"])
# Votes router — per-vote "what was this vote?" explainer.
app.include_router(votes_router.router, prefix="/api/votes", tags=["Votes"])
# Executive orders router — per-EO Haiku plain-English summary cache.
app.include_router(eos_router.router, prefix="/api/eos", tags=["Executive Orders"])
# Tracked items — per-identity tracked bills / officials / elections.
# Replaces the prior localStorage-singleton store that survived logout.
app.include_router(tracked_router.router, prefix="/api/tracked", tags=["Tracked"])
app.include_router(saved_router.router, prefix="/api/saved", tags=["Saved"])

# In-app notifications — bell badge + dropdown feed.
app.include_router(notifications_router.router, prefix="/api/notifications", tags=["Notifications"])

# 2FA (Task #62 Phase 1) — the router declares full /api/2fa/* paths
# itself, so we mount it with no prefix. Same pattern the appeals
# router uses with its admin-side endpoints.
app.include_router(two_factor_router.router, tags=["2FA"])

# Billing (Task #88) — Stripe Checkout + Customer Portal + webhook
# under /api/billing/*. Webhook endpoint is unauthenticated by design
# (Stripe authenticates itself via the Stripe-Signature header).
app.include_router(billing_router.router, prefix="/api/billing", tags=["Billing"])

# Identity verification (Task #89) — ID.me OAuth start + callback
# under /api/identity-verification/*. Callback is unauthenticated by
# design (ID.me's redirect carries a signed state token instead).
app.include_router(
    idme_router.router,
    prefix="/api/identity-verification",
    tags=["Identity Verification"],
)

# Public stats (Task #70) — small bundle of structural + activity
# counts powering the "CivicView Stats" tiles in the National
# Officials hero. Unauthenticated by design — these are public-facing
# marketing numbers, no PII.
app.include_router(stats_router.router, prefix="/api/stats", tags=["Stats"])
# Photo credits (audit P2) for the Wikimedia Commons photos in the data.
from app.routers import photo_credits as photo_credits_router  # noqa: E402
app.include_router(photo_credits_router.router, prefix="/api/photo-credits", tags=["Photo credits"])
# Device push-token registration (FCM). Service is env-gated on
# FIREBASE_SERVICE_ACCOUNT_JSON — without it, registration still
# works but sends log to stdout (DevPushService).
from app.routers import push as push_router  # noqa: E402
app.include_router(push_router.router, prefix="/api/push", tags=["Push"])
app.include_router(push_router.admin_router, prefix="/api/admin/push", tags=["Admin"])
# Email settings and one-click unsubscribe (2026-10-16).
from app.routers import email_prefs as email_prefs_router  # noqa: E402
app.include_router(email_prefs_router.router, prefix="/api/email", tags=["Email"])
# The notification settings list (2026-10-17, services/alert_settings.py).
from app.routers import alert_settings as alert_settings_router  # noqa: E402
app.include_router(alert_settings_router.router, prefix="/api/alert-settings", tags=["Notifications"])
# Guests in a conversation (2026-12-28, services/conversations.py).
from app.routers import conversations as conversations_router  # noqa: E402
app.include_router(conversations_router.router, prefix="/api/conversations", tags=["Conversations"])
# The daily bill update pass, admin view (2026-10-17, services/bill_updates.py).
from app.routers import bill_updates as bill_updates_router  # noqa: E402
app.include_router(bill_updates_router.admin_router, prefix="/api/admin/bill-updates", tags=["Admin"])
app.include_router(poll_demographics_router.router, prefix="/api/polls", tags=["Polls — Demographics"])

# Native-app metadata — the force-update gate's version thresholds
# (env-gated: APP_MIN_VERSION_CODE / APP_LATEST_VERSION_CODE; 0/unset
# = gate inert). See routers/app_meta.py + components/AppUpdateGate.js.
from app.routers import app_meta as app_meta_router  # noqa: E402
app.include_router(app_meta_router.router, prefix="/api/app", tags=["App Meta"])


@app.get("/healthz", include_in_schema=False)
def healthz():
    """Health check that proves the database answers (audit O2).

    Render polls this path. The old check ("/") returned static JSON, so
    a deploy whose database was unreachable still counted as healthy.
    A 503 here makes a new deploy fail its health check and keeps the
    previous one live. Sync on purpose: FastAPI runs it in a worker
    thread, so a slow database never blocks the event loop. It uses its
    own short-timeout connection (app.db.health_engine), so a busy pool
    cannot fail the check.
    """
    try:
        with _health_engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as e:
        # One line, no traceback: Render polls every few seconds.
        logger.warning("Health check: database unreachable (%s)", type(e).__name__)
        return JSONResponse(
            {"status": "error", "database": "unreachable"},
            status_code=503,
            headers={"Cache-Control": "no-store"},
        )
    return JSONResponse(
        {"status": "ok", "database": "ok"},
        headers={"Cache-Control": "no-store"},
    )


@app.get("/")
async def root():
    return {
        "app": "CivicView API",
        "version": "1.0.0",
        "docs": "/docs",
        "endpoints": {
            "congress_members": "/api/congress/members?state=FL",
            "all_members": "/api/congress/members/all",
            "member_detail": "/api/congress/members/{bioguide_id}",
            "member_bills": "/api/congress/members/{bioguide_id}/bills",
            "member_contact": "/api/congress/members/{bioguide_id}/contact",
            "member_votes": "/api/congress/members/{bioguide_id}/votes",
            "member_stats": "/api/congress/members/{bioguide_id}/stats?party=R",
            "bill_snapshot": "/api/congress/bills/{congress}/{bill_type}/{number}",
            "committees": "/api/congress/committees",
            "committee_detail": "/api/congress/committees/{thomas_id}",
            "state_info": "/api/states/{state_code}",
            "address_lookup": "/api/address/lookup?address=1600+Pennsylvania+Ave+NW+Washington+DC",
            "member_events": "/api/events/upcoming?bioguide_id=S001217",
            "all_events": "/api/events/all",
            "state_officials": "/api/state-officials/{state_code}",
            "governor": "/api/state-officials/{state_code}/governor",
            "federal_officials": "/api/federal-officials",
            "federal_executive": "/api/federal-officials/executive",
            "federal_judiciary": "/api/federal-officials/judiciary",
            "federal_congress": "/api/federal-officials/congress",
            "federal_elections": "/api/federal-officials/elections",
            "federal_person": "/api/federal-officials/person/{id}",
            "federal_executive_orders": "/api/federal-officials/executive-orders?president_slug=donald-trump",
            "federal_presidential_actions": (
                f"/api/federal-officials/presidential-actions?congress={current_congress()}&type=signed"
            ),
            "federal_scotus_cases": "/api/federal-officials/scotus-cases?justice_name=Roberts",
            "local_cities": "/api/local-officials/{state_code}",
            "local_officials": "/api/local-officials/{state_code}/{city_slug}",
            "elections": "/api/elections/{state_code}",
            "personalized_ballot": "/api/elections/{state_code}/ballot?county_fips=&congressional_district=&state_senate_district=&state_house_district=",
            "candidate": "/api/candidates/{candidate_id}",
            "all_candidates": "/api/candidates",
            "google_civic_status": "/api/google-civic/status",
            "google_civic_voter_info": "/api/google-civic/voter-info?address=...",
            "google_civic_elections": "/api/google-civic/elections",
            "google_civic_divisions": "/api/google-civic/divisions?address=...",
            "auth_login": "POST /api/auth/login",
            "auth_logout": "POST /api/auth/logout",
            "auth_me": "GET /api/auth/me",
            "page_payload": "GET /api/pages/{official_id}",
            "page_create_post": "POST /api/pages/{official_id}/posts",
            "page_delete_post": "DELETE /api/pages/posts/{post_id}",
            "page_vote_poll": "POST /api/pages/{official_id}/polls/{poll_id}/vote",
            "page_create_event": "POST /api/pages/{official_id}/events",
            "page_delete_event": "DELETE /api/pages/events/{event_id}",
            "citizen_waitlist_signup": "POST /api/waitlist",
            "candidate_page_request": "POST /api/page-requests",
            "stats_summary": "GET /api/stats/summary",
        },
    }

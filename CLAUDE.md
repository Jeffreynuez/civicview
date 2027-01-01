# CivicView — project context for new Cowork sessions

This file is auto-loaded by Cowork at the start of every session that
mounts this folder (or its parent). It exists so you can open a new
chat and start working immediately, without me re-explaining the
project, the conventions, or the open work.

## What this is

**CivicView** (civicview.app) — a non-partisan civic-engagement
platform for U.S. citizens, their elected representatives, and
election candidates. Filed as a **Florida Benefit Corporation**
(initial Profit Corp filing processed — CIVICVIEW, INC. ACTIVE,
Sunbiz tracking `#800474911808`; Benefit Corp Amendment filed 2026-06-12,
Task #90 done. EIN obtained; business bank account open).

Sole creator / founder: **Jeffrey De La Nuez**
(`jeffreynuez1@gmail.com`). The project was built with major
assistance from Claude Cowork + Claude Code + Claude Design —
the architecture decisions, product direction, and business
accountability are Jeffrey's; credit lines in the README reflect
both. Don't strip the credit if you touch the README.

## Read these first, in this order

Always read these before doing real work. They cover the persistent
state that this file deliberately does NOT duplicate:

1. **`README.md`** — Project overview, tech stack, what's shipped,
   launch sequencing, engagement permission gates. Its **"Pending
   tasks" table is the canonical open-tasks list** — on session start,
   recreate each open row (plus the launch-sequence items) as a task in
   the Cowork Progress widget (`TaskCreate`) so the open backlog carries
   across sessions. (No separate handoff doc — README + this manifest +
   Pinecone memory are the three sources of truth.)
2. **`frontend/components/HelpBuildThisView.js`** — Canonical
   shipped-vs-blocked list with sourced dollar amounts. Source of
   truth for the public funding ask.
3. **`docs/SECURITY.md`** — Env-var posture + secrets model.
4. **`backend/app/models/pages.py`** — All SQLAlchemy models in one
   file. The shape of the data layer.

## Current state & open work (snapshot 2026-06-16)

> **Newest (2026-10-18): web push (`feat/web-push`).** The same pushes
> reach desktop browsers, browsers on Android phones, the iPhone Home
> Screen app and the Windows app, under the same rules. Shipped OFF until
> Jeffrey sets the VAPID keys (README row #118). See "Web push" below and
> the runbook's Web push section.
>
> **Earlier (2026-10-17): phone notifications (app 1.2.0).** Android
> notification channels, private notifications by default, replies, daily federal
> bill updates from Congress.gov, poll results, and one short settings
> list (server-enforced) with Mute per official. See "Phone notifications
> and the settings list" below and `docs/push_notifications_runbook.md`.
> 1.2.0 (versionCode 5) still has to be built, tested on Jeffrey's phone
> from Internal testing, and published.
>
> **Earlier (2026-10-16): member votes come from stored official roll
> calls; GovTrack is gone.** GovTrack began refusing our requests (403s),
> which emptied every Votes tab, party-line figure and Compare. House
> Clerk and Senate roll calls are now stored (`roll_calls` +
> `roll_call_positions`), synced in the background with ten years of
> history (`services/roll_call_sync.py`, admin `GET /api/admin/roll-calls`,
> off switch `ROLL_CALL_SYNC_ENABLED=false`). See "Roll-call votes and the
> party-line figure" below and the README section of the same name.
>
> **Earlier (2026-09-24):** a full code and data audit, then its Wave 0
> and Wave 1 fixes, all MERGED to `main`: PR #249 (merge 19372cb, with
> the CodeQL logging fix f778e16) and PR #250, which moved business
> working files out of `docs/` (merge ba121f6). Start with Pinecone
> record `2026-09-24-session-close-handoff`. Florida's 2026 ballot was rebuilt from
> the Division of Elections candidate list and certified primary
> results, which closes the FL U.S. House roster rebuild (Task 110) and
> primary certification (Task 111). The audit report itself is kept
> OUT of this public repo; Pinecone record
> `2026-09-24-audit-wave0-wave1-fixes` carries the summary and what is
> still open (Wave 2: pytest + CI tests, Python lockfile, Alembic, data
> lint; Wave 3: structure).
>
> **Older:** the README's "Shipped this session" block for 2026-07-28
> to 2026-08-21 and its Pending-tasks rows #110 to #115, and Pinecone
> record `2026-09-13-session-close-handoff`. Read those
> before trusting the snapshot below.

Federal + state DATA is largely complete. The README "Shipped this session
— 2026-06-03" block + the Pinecone `default` namespace hold the per-item
narrative. At a glance:

- **Federal issue-data** for all 535 members of Congress + executive branch +
  SCOTUS ("Areas of Focus") + congressional leadership — neutral + sourced
  (`congress_profiles.json`, `federal_officials.json`). Committed/pushed.
- **State legislators + governors + statewide execs** for ALL 50 states
  (`data/<state>/state_officials.json`) — Open States bulk + curated
  governors. Committed/pushed.
- **Live wiring:** state Bills/Votes (Open States, needs `jurisdiction` on the
  /bills sponsor filter), state-legislator AI issue-derivation (Haiku over
  bill titles), FL Supreme Court opinions (CourtListener v4 `docket__court`),
  address→rep (Census + free Divisions OCD-ID bridge).
- **Florida election candidates:** federal rosters + live fundraising via
  OpenFEC (`fec_service.py`); US Senate + all 28 US House races in
  `fl/elections.json`; all FL state candidates have overviews; the 6 Governor
  contenders + AG race fully curated from campaign sites. **These candidate
  files may be UNCOMMITTED — check `git status`** (`fec_service.py`,
  `fl/candidates.json`, `fl/elections.json`).

- **Shipped 2026-06-05:** Poll demographic forms complete (P0–P2: optional
  creator-attached form, aggregate-only explorer w/ k-anonymity MIN_CELL 10 /
  per-poll 25/50/100, charts, CSV, opt-in citizen profile — see README block +
  `docs/polls-demographic-forms-prd.md`); TX/CA/NY/PA candidates generated
  (`build_state_federal_candidates.py`); crowdfunding pivoted to **Indiegogo**
  (final draft + art; publish gated on EIN + business bank); 3 mobile map
  fixes (persistence / first-paint flash / camera re-assert).

**Shipped 2026-06-10:** full standard audit (all 9 test files green — two
repaired: stale official-votes list expectations + tracked-cross-account now
sends X-CSRF-Token); citizen dashboard split into Overview / Account &
settings views; start-page preference (Task #102 — `CitizenAccount.start_page`,
`PUT /api/citizen-auth/me/start-page`, once-per-session redirect, deep links
`/?open=tracked|dashboard|settings`); expanded /stats page (Task #71 DONE —
`/api/stats/detail`, 60s TTL); /polls load-more retry. Second pass same day:
#101 rate limiting DONE (shared limiter + middleware, 30/min engage,
10/10min create); #104 weekly digest DONE (opt-in, Postmark, scheduler
gated on `DIGEST_ENABLED` env — OFF until Jeffrey flips it); #105
tracked-official in-app alerts DONE (`kind='tracked_post'` fan-out);
compare surface gained agreement-rate bar + agree/disagree filters +
50-vote window. #107 CI hardening (CodeQL advanced + Bandit/ruff gate) DONE; #84 native wrap DONE (Capacitor remote-URL scaffold + store runbook; Android org verified on Google Play, app listing next); #103 audit follow-ups DONE 2026-06-12; #106 follow-up batch still pending.

**Shipped 2026-06-16:** Dashboard tracked redesign (Manage Tracked tab +
shared `TrackedManager` + account-synced `featured_tracked` table/endpoints +
four "Followed X" Overview spotlights + "Open in dashboard" button). Profile
About `bio` + current-office `experience` for the executive branch + SCOTUS +
congressional leadership (`federal_officials.json`) and the full FL/TX/CA/NY/PA
U.S. delegations — **171 bios in `congress_profiles.json`** (roster-derived,
chamber-aware + gap-aware "since" year; cited to bioguide). Help-Build "Already
built" list 35→48. **GOOGLE PLAY: LIVE in Production (versionCode 3, v1.0.2)**
after clearing three Misleading-Claims rejections: (a) 2026-06-27 icon mismatch
(AAB shipped the default Capacitor placeholder — fixed via real brand masters in
`frontend/assets/` from `Logos & emblems/civicview_logo_solo.png` + regenerated
icons, versionCode 2→3) + missing government disclaimer; (b) 2026-07-05
"Insufficient Sources" — removed hedging ("primary sources include/where
available") and rewrote `docs/playstore_listing.md` "WHERE OUR INFORMATION COMES
FROM" as an EXHAUSTIVE list (congress.gov, GovTrack, @unitedstates, House Clerk,
Senate, federalregister.gov, CourtListener, fec.gov, openstates.org, Google
Civic, Census geocoder, OpenStreetMap + Wikimedia photo credit) ending "we use
no other sources." App verified (green ✓), US-only, Social, org account exempt
from 12-tester gate, managed publishing OFF, Android dev verification COMPLETE.
Appeal note in reserve: `Business info/Play_appeal_reviewer_note.md`. **PRIVACY
AI DISCLOSURE FIXED** (Google 2026 policy update — User-Data rules apply to 3rd-
party AI): `frontend/app/privacy/page.js` wrongly said Anthropic gets "never your
comments," but comment_classifier/poll_classifier/moderation_service DO send
UGC to Claude Haiku — corrected. **WAITLIST WELCOME EMAIL (Brevo, live):**
separate CivicView Brevo, `civicview.app` authenticated; backend mirrors
`/api/waitlist` signups → Brevo list #3 via `app/services/brevo_service.py`
(env `BREVO_API_KEY`+`BREVO_WAITLIST_LIST_ID=3`) + `scripts/backfill_waitlist_to_brevo.py`;
template ID 1 + a list-add automation auto-welcomes new signups (email HTML +
images in `frontend/public/email/`). **Load-time perf (#29) DONE + verified:** **Load-time perf (#29) DONE + verified:**
`main.py` Cache-Control middleware on public read-only endpoints + startup cache
warmup. **The API now serves from the Cloudflare-proxied `api.civicview.app`**
(orange, Cache Rule, `NEXT_PUBLIC_API_URL` switched) with verified
`cf-cache-status: HIT` at the Miami edge; auth/personalized routes stay
`DYNAMIC`. Root cause was backend (no caching + cache wiped on each deploy),
NOT Vercel and NOT cold-start (Render is Standard, no sleep). Heavier per-member
disk precompute deferred (not needed). Auth cookies now live on api.civicview.app
(same-site with the app).

**Shipped 2026-07-24/25 (full detail in README's shipped block + Pinecone):**
**Notifications v2 COMPLETE** — honest panel (SMS removed for good), account-
synced channel prefs (`notification_prefs_json` + GET/PUT
`/me/notification-prefs`), anonymous tracked pushes
(`DeviceToken.tracked_json`), quiet-hours + cadence enforcement (SUPPRESS not
queue; no synced prefs = no suppression; superseded 2026-10-16, see "Push
alerts and summaries" below: every device syncs prefs, and nothing is
dropped any more). **Desktop PWA live** (PNG install
icons — SVG-only manifests fail Chromium's install check; minimal SW, no fetch
handler). **Microsoft Store LIVE** since mid-September 2026 (company acct
CIVICVIEW, INC. via DUNS same-day; PWABuilder MSIX v1.0.1.0; US-only, Teen,
gen-AI YES, block NO; runbook `docs/microsoft_store_listing.md`). **Google Play v1.1.0 LIVE.** Five app
updates (`2cb77a9`): zoom slider desktop-web-only (percent chip elsewhere),
bill NAMES on /bills (Clerk `<vote-desc>`), Text/AI vote search both chambers,
force-update gate (env-gated, ships INERT — row #109), push offer on first
track. Push deep links (`413c1e2`): tap → exact post via `#post-` hash (also
fixed bell clicks). Page-header **Track button** on every page + case-
insensitive fan-out match (`863db06` — test rep/candidate were unfollowable;
they intentionally have no registry profiles, the page IS their surface).
**PRODUCT PRINCIPLE (do not re-propose): NO user-to-user block feature** —
report → Jeffrey moderates; reps must not be able to shut out constituents.

**Top open tasks (full list = README "Pending tasks" table — recreate ALL
rows into the Cowork Progress widget on session start): #108 Microsoft Store
certification status check + post-cert checklist, #95 Vote Smart API
(BLOCKED on budget, $4,850/yr quote, draft reply sent), #96 remaining states'
OpenFEC candidate pass (TX/CA/NY/PA done), #97 state judiciary for other
states (CourtListener free tier = 5 req/min), #98 full candidate depth incl.
minor filers (paid — Ballotpedia/BallotReady), #99 local officials
sheriffs/judges/DAs (paid), **#100 AI provider base-URL flag (KIE measured
~72% off Haiku but flag stays OFF until Jeffrey says; user-comment
classification stays on official Anthropic regardless)**. Plus older rows
#91, #94, #26, #49, #95–#100, #106 (a–d), #109 (arm-when-needed) (done: #29,
#38, #71, #84, #90, #92, #93, #101, #102, #103, #104, #105, #107).

**API keys** (all in Render env on `civicview-api` + the Keys file): 
`CONGRESS_API_KEY`, `OPENSTATES_API_KEY`, `COURTLISTENER_TOKEN`,
`OPEN_FEC_API_KEY`, `ANTHROPIC_API_KEY` (+ R2 / Postmark / SESSION_SECRET).
OpenFEC fundraising is a static snapshot — re-run `fec_service` to refresh.

---

## Hard rules (durable across sessions)

These come from how the project is actually run. They override any
generic "default behavior" you might otherwise reach for.

- **Pushing: Jeffrey authorized Claude to commit and push (2026-09-24).**
  His words after merging PR #249: "Go ahead and commit and push updates
  from here on out." `main` is branch-protected and PR-only, so push a
  feature branch and open a PR; Jeffrey merges. (Before 2026-09-24 the
  rule was "I'll be the one that decides to push or not.") How it
  works from Cowork: the cloud workspace cannot push (its git proxy
  only allows repos in the session's authorized sources, and a Cowork
  session is created from a folder, not a repo). So commit on a
  feature branch in `C:\dev\US apps\CivicLens` through `device_bash`
  (sandbox item 0 has the one prerequisite), then Jeffrey clicks
  Publish branch in GitHub Desktop and opens the PR. The VM can
  `git fetch` the public repo but has no credentials, so it cannot
  push. Claude Code on his machine can push directly. Fallback: a
  `git format-patch` series he applies with `git am`.
- **No unilateral admin delete on user content.** Reports + a
  future threat-detection algorithm are the only paths to taking
  content down. Jeffrey's words: "I should only be able to delete
  polls if someone reports it or if it consists of a threat."
- **Lead with a recommendation when offering options.** Jeffrey
  asked for this explicitly. When using AskUserQuestion, the first
  option should be the recommended one with "(Recommended)" in
  the label.
- **Detailed commit messages.** Structured body (what / why /
  verification / env vars when relevant). ~50-100 lines is normal
  for substantive commits. Co-author trailer on every commit:
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`
  (bump the model version when newer ones land).
- **Use AskUserQuestion proactively** before any multi-step work
  where scope is ambiguous. Don't guess; ask once with good
  options and proceed cleanly.
- **Don't propose new features outside the agreed spec.** Bring
  follow-ups as deferred suggestions, not as in-flight scope creep.
- **Don't strip the "Built by" credit** in the README — Claude
  Cowork + Claude Code + Claude Design alongside the founder.
- **No em dashes or en dashes** in anything written for or as
  Jeffrey: emails, store copy, docs he will publish, and chat
  replies. Check with Python for U+2014 and U+2013; grep character
  classes miss them.
- **Draft, never send.** Do not send email, submit forms, post
  publicly, or contact anyone on Jeffrey's behalf. He decides every
  send.
- **Audit and exploit details stay out of this public repo.** Audit
  reports live in `C:\dev\US apps\Audits\` and the Claude project.
- **Non-partisanship is existential and numbers are never inflated.**
  Balanced lists, copy that reads the same to either party, no
  invented traction, and demo accounts are always called demo
  accounts.

## Engagement permission gates (don't forget these)

These shape every product decision:

- **Browse, search, track** → free, any visitor
- **Like / dislike posts, polls, comments and bills, vote on polls,
  comment on posts + polls** → ID.me verified citizen. Reps and
  candidates can like or dislike any post, comment or bill as
  themselves (Jeffrey, 2026-10-03: "Anyone that is a citizen, rep, or
  candidate should be able to give likes to any comment or post").
- **Create polls** → ID.me verified + $5/mo subscribed

CHANGED 2026-07-28 (Jeffrey, after user feedback): commenting moved
DOWN from the subscriber tier to the verified tier. Rationale: a
paywall on speech is the wrong signal for a civic platform, and it
suppressed the engagement the product exists to create. Verification —
not payment — is what makes a comment a verified-constituent signal.
The $5/mo subscription now gates poll CREATION only.

**Demo citizens currently get both grants** (`verified_method='demo'`,
`is_subscribed=True`, `subscription_status='demo'`) so the demo
cohort exercises the full engagement model. Two lines in
`backend/app/routers/auth_citizen.py:demo_signup` are flagged for
removal once real billing + ID.me go live. Don't ship them to
production by accident.

**Account rules (Jeffrey, 2026-10-03), always on:**

- **Every citizen has a state and congressional district.** Sign-up
  requires both (city optional, stored empty, never "Demo City").
  An account without them can browse, but every like, vote, comment
  and new poll answers 409 `location_required`
  (`entitlements.require_location`, called first inside
  `require_verified` / `require_subscribed`), and the root-mounted
  `LocationPrompt` asks. `PUT /api/citizen-auth/me/location` sets
  them; verified accounts keep their ID.me state. ID.me sets the
  district from the verified address (Census geocoder).
- **One district format:** `"FL-17"`, and `"WY-AL"` for an at-large
  state, DC and the territories. `services/citizen_geo.py` (backend)
  and `lib/usStates.js` (frontend) hold the seat table; normalize
  through them, never build `f"{state}-{n}"` by hand.
- **No two people share a name.** Ignoring case, spacing,
  punctuation and accents (`services/display_names.py`).
  `citizen_accounts.name_key` has a unique index; a citizen can't
  take a rep's, a candidate's or a sitting official's name. The boot
  repair (`services/citizen_account_repair.py`) renames older
  duplicates to "Name 2".
- **Demo sign-in help:** the generated password is shown once with
  copy / download / password-manager options; an opt-in email sends
  the sign-in email plus a set-password link (never the password) to
  the contact address, and Forgot password accepts that address.

## Conversations and guests (settled 2026-12-28, durable)

Jeffrey's decisions, `feat/guest-replies`. A conversation is a top-level
comment and the replies under it. Its two sides are the owner of the post
or poll and whoever wrote the comment; each can bring in other citizens.

- **One rule for who can reply: `services/conversations.py`.** Both reply
  routes call `require_can_reply`, and the comment lists send every
  comment with `conversation.can_reply_as`. Never work it out again in a
  route or in the app: it used to live in three places, and that is how
  poll creators ended up unable to reply.
- **Seats:** 3 per side, 6 in all, counted under a lock on the comment's
  row. An invitation holds its seat until answered, cancelled or 14 days
  old. A seat is free again only if its guest never replied.
- **Only once both sides have spoken.** Nothing shows before that.
- **Either side can accept a request**, on its own seat. One side's "Not
  now" hides the request from that side only and nobody is told, so no
  official can shut a constituent out alone. Only the side that brought a
  guest in can remove them; what they wrote stays.
- **On a citizen's poll about an official**, the poll's creator and the
  official are one side and share its 3 seats.
- **Always public to read**, and every guest reply says how they got in
  ("Invited by X" / "Asked to join, accepted by X").
- **Who can be invited** (changed by Jeffrey 2026-12-29): people who
  commented on that post or poll, one line each with an arrow for their
  comment, 8 then "Show more"; and by name search, anyone with something
  public anywhere on CivicView (`has_public_posts`). **Never make a
  citizen who has not posted findable**, in this search or any other:
  nobody can tell today that they have an account. The app offers "Copy
  link" for them instead. A search shows a name and the district on their
  public comments, nothing else. What is typed goes in a POST body, never
  a URL.
- **Each citizen chooses** in "Conversation invitations": Anyone (the
  default), Where I commented (listed there, never found by name) or Off.
- A side sees its own requests (with what the asker wrote on that post),
  guests and seat count, never the other side's; readers see none of it.
- **Everyone can see who is in it** (Jeffrey, 2026-12-29): `people`, the
  two sides and then the guests, also one who has joined but not replied.
  The app shows the line once there is a guest. Whoever asks or is invited
  is told their name will be listed before they join; keep that wording
  with it. A request or invitation still waiting is never in it.
- **The Conversations page** (2026-12-29): `GET /api/conversations/mine`,
  one signed-in account at a time: invitations, requests for its side,
  its conversations and what it asked for. A tab on the citizen dashboard
  (with how many are waiting) and a card on an official's or a
  candidate's page Dashboard. It is built with the same `describe_all` as
  the comments, so it can't offer something the conversation doesn't.
- **No messages** on a request or an invitation. CivicView has no private
  messages. No replies to replies, and no officials as guests.
- One request per person per conversation, one invitation per person from
  each side, 10 requests waiting at most.
- From the day an official leaves office or a campaign ends: no new
  guests; the ones in keep talking until the archive.
- **A comment always loads with its whole conversation:** limits, sorts
  and filters apply to top-level comments. A comment its author deleted
  stays as "Deleted by its author" while it has replies; one hidden by
  moderation takes its conversation with it.
- **Off switch:** `GUEST_REPLIES_ENABLED=false` in Render (unset = on).
- App: `components/polls/ConversationGuests.js` (end of the replies),
  `ConversationsPanel.js` (the Conversations page),
  `GuestInviteNotice.js` (Join in the bell), `lib/replyText.js` (wording).
  Tests: `tests/test_guest_replies.py`, `tests/test_reply_conversations.py`.

## Roll-call votes and the party-line figure (settled 2026-10-16, durable)

- **Official sources only:** clerk.house.gov, senate.gov and
  api.congress.gov (plus the @unitedstates legislators files for the
  Senate LIS-to-bioguide crosswalk). No third-party vote aggregator;
  GovTrack was removed for good on 2026-10-16.
- **Stored, fetched once:** `services/roll_call_sync.py` fills
  `roll_calls` / `roll_call_positions` / `roll_call_choices` /
  `roll_call_members` / `roll_call_sync_state`;
  `services/roll_call_store.py` reads them for the Votes tab, Compare,
  /bills and the explainer. Every request to the official sites goes
  through `services/official_http.py` (one long-lived client per event
  loop, User-Agent naming CivicView and civicview@civicview.app, two
  requests at a time per host, retries with backoff). The sync takes a
  Postgres advisory lock (`services/db_locks.py`), never runs on the
  boot path, and is on by default in production only. A site failing
  five times in a row is left alone for the rest of the pass; three
  passes with no history progress drop back to the normal schedule.
- **Don't let requests crawl the official sites** (the Clerk could block
  us the way GovTrack did): only the current session is probed; a past
  session's list is read from storage; an unstored vote is fetched on
  request only inside the stored window, for a session not yet
  complete, and not far beyond the highest stored number
  (`roll_call_sync.may_fetch`).
- **Speaker elections:** the Clerk records a name, not Yea or Nay. Stored
  as position C plus `roll_call_choices`, shown as "Voted for {name}"
  for every name alike, left out of the party-line figure.
- **The party-line figure (Jeffrey approved 2026-10-16):** the current
  Congress's party-split roll calls (most Republicans and most Democrats
  on opposite sides); the share on which the member voted with most of
  their own party; Yea and Nay only; at least 10 such votes. Wording:
  "based on N party-split votes in the 119th Congress". Identical for
  every member. Independents get no figure and the line "Not computed
  for independents: there is no party majority to compare with."
  **Party switchers (Jeffrey, 2026-10-16):** only the votes cast in the
  member's current party count (the party on their most recent stored
  vote), in either direction; if the current party is independent, no
  figure (Kevin Kiley, K000401: "R" in 2025, "I" from September 2026, so
  no figure). Ask Jeffrey before changing the method or how independents
  or switchers are handled.
- **One vote_id everywhere:** `h-{congress}-{session}-{roll}` /
  `s-{congress}-{session}-{vote}`. The explainer builds its input from the
  stored record when the vote is stored, so /bills and profiles share one
  cached AI explanation per roll call.
- **Clerk quirk:** a roll that doesn't exist answers HTTP 200 with a short
  "Error sanitizing file" body; check the body, not the status.

## Push alerts and summaries (settled 2026-10-16, durable)

Jeffrey's decisions, work order 8 (`fix/notifications`). Runbook:
`docs/push_notifications_runbook.md`.

- **Nothing is dropped silently.** "Push alerts: As they happen / Daily
  summary / Weekly summary" (prefs key `push_cadence`, default
  realtime). Daily is one push at 6 p.m. local, weekly Saturday 10 a.m.
  local ("4 updates from officials you track"), opening the bell. Held
  updates live in `push_held_items` until `services/push_summaries.py`
  sends them. The old `digest_cadence` key (default 'daily', which
  dropped pushes) was migrated once: 'daily' to realtime, 'weekly' kept.
- **Quiet hours** suppress the push, never the bell row; tracked updates
  held by quiet hours go out as one summary when they end (Jeffrey chose
  this on 2026-10-16). Election reminders stay exempt from the timing
  setting and are never summarized; inside quiet hours they get the
  bell row only, as PR #271 built them.
- **The phone belongs to whoever is signed in on it:** sign-in binds at
  once, sign-out unbinds (`/api/push/unbind`), a register without a
  session unbinds.
- **One post link everywhere:** `/?page=<id>#post-<id>`
  (`lib/deepLinks.js`) for the push tap, the bell and the activity
  archive; PageView follows hashchange. Tracked pushes carry the
  recipient's `notification_id`, and the tap marks it read.
- **No push for a post the moderation screen flags**; the bell row stays.
- **Only switches that work are shown:** superseded 2026-10-17 by the
  settings list (next section); the per-item switches are gone.
  `tests/test_notification_switches.py` keeps the app, the Android
  project and the backend in step.
- **Email:** every email a person can turn off (the weekly digest, the
  notices about a page they track, election reminder emails) has
  List-Unsubscribe + List-Unsubscribe-Post (RFC 8058) and a footer link,
  with a signed token that turns off only that email type
  (`services/email_unsubscribe.py`, `/unsubscribe` page). "Email me when
  a page I track changes" (on by default) is a column, not a prefs key,
  so a device sync cannot undo an unsubscribe. The digest lists only
  what officials did (no citizen polls), names and links every item.
- **Times** in pushes and emails are in the recipient's clock
  (`tz_offset_minutes`), else Eastern with "ET" (`services/local_time.py`).
- **The former-pages job** claims each notice per recipient
  (`page_notice_deliveries`), runs in its own loop off the boot path,
  skips suspended, self-deleted and closed accounts, sends in batches
  (at most 5000 per pass), and Admin, Transitions previews a run before
  it sends.

## Phone notifications and the settings list (settled 2026-10-17, durable)

Jeffrey's decisions, `feat/phone-notifications`. Runbook:
`docs/push_notifications_runbook.md`.

- **One settings list replaces the 32 per-item switches.** Rows:
  Officials you track, Events, Replies to your comments, Bill updates,
  Poll results, Election reminders, Changes to pages you track, then the
  Conversation invitations row (Anyone, Where I commented, Off), the
  Weekly email digest row, Quiet hours, Push alerts and (app only)
  Notification details. One dropdown per row (Bell and push / Bell only / Off, plus
  email choices where there is email). Enforced on the server by
  `services/alert_settings.py` for every send path; stored per cell in
  `citizen_accounts.alert_settings_json` (only cells that differ from the
  defaults) plus the three older columns; read and changed one row at a
  time (`GET`/`PATCH /api/alert-settings`), never in the synced prefs
  blob. Shown in the bell's Settings and in Dashboard, Account &
  settings, Notifications (`components/NotificationSettings.js`).
- **Defaults:** everything Bell and push; email on only for Changes to
  pages you track. **Events are on for everyone** and follow the Push
  alerts timing (Jeffrey); the old per-official on_event switch is not
  read.
- **Mute this official** (My Tracked, signed in only; hidden signed out):
  `{"muted": true}` in the tracked official's prefs; stops their posts,
  polls and events in the bell, the push and the weekly digest. Page
  change notices still come. Settings and mute are checked again when a
  held summary goes out, so a change made meanwhile counts.
- **Timing:** officials, events, bills and poll results follow Push
  alerts (as they happen / daily / weekly). Replies and page changes
  ignore it; quiet hours hold them and they go when quiet hours end,
  even on a daily or weekly phone.
- **Replies** push to citizens only, after the moderation screen; reps
  and candidates get no reply pushes (Jeffrey, 2026-07-26). Replies on
  citizen polls notify too. Everyone already in the conversation is
  told except the person who wrote the reply (2026-12-28): the comment's
  author ("replied to your comment"), whoever has replied under it and
  the guests in it ("replied in your conversation", payload `relation`).
  An owner who has not replied yet is not in it, so new comments never
  ring their bell. Unread replies in one conversation share one bell row
  and one tagged push.
- **Bill updates are federal only, from Congress.gov** (Jeffrey): state
  bills cannot be tracked yet and no copy (settings, opt-in card, store
  text, privacy page) may promise state bill alerts. Daily pass after
  9 a.m. Eastern (`services/bill_updates.py`), first look sends nothing,
  each update once per person, email only if chosen.
- **Page changes push by default, grouped:** one push per change, or one
  "3 pages you track changed" when a run of the page job finds several
  for a person (results week, the January 3 turnover).
- **Poll results:** "Results are in" to the citizens who voted, once per
  poll (`services/poll_results.py`), no backlog at deploy.
- **Android:** eight channels (Officials you track, Events, Replies, Bill
  updates, Poll results, Election reminders, Changes to pages you track,
  Summaries). **Private by default means the text itself:** unless the
  person chooses Notification details: Show details, the server sends
  only a neutral line ("New update from an official you track", or a
  count line for summaries) and no body, to every app build
  (`push_service.shown`). Android's channel lock-screen visibility and
  public versions are not enough (Android resets an app's channel
  visibility, and shows the public version only when the person hides
  sensitive content in Android settings); don't go back to relying on
  them. App 1.2.0 (versionCode 5) builds its own
  notifications from data-only messages (`CivicViewMessagingService`);
  older builds get the standard message with the channel id, so the
  server works with both (`push_service.NATIVE_BUILD`). Channel ids must
  match in `push_service.CHANNELS`, `NotificationChannels.java`,
  `strings.xml` and `lib/push.js`.
- **Permission:** checked at every launch and resume; off in Android
  settings means "Open settings" in the panel and the server skips that
  phone (`device_tokens.notifications_off_at`). Never a permission
  prompt at launch. The opt-in card comes back once, on a track at least
  30 days after "Not now"; a second "Not now" ends it.

## Web push (settled 2026-10-18, durable)

Jeffrey's decisions, `feat/web-push`. Runbook:
`docs/push_notifications_runbook.md`, Web push.

- **Who:** desktop browsers, browsers on Android phones (allowed, same
  path), CivicView on an iPhone or iPad Home Screen (iOS 16.4 or later)
  and the Windows app. The Android app keeps FCM: it never registers
  `public/sw.js`, and what an FCM push contains does not change for web
  push. The FCM tests must pass unchanged when push code is shared.
- **Same rules as the phone, one engine:** `push_service` picks a
  person's browsers next to their phones on every send path (settings
  list, Mute, quiet hours, Push alerts timing, summaries, grouping,
  TTLs); `services/web_push.py` only sends. Text from
  `push_service.shown()`: the general line unless Notification details:
  Show details, one setting for all of a person's devices. What is
  protected: the payload (text, the ids for the tap, the badge count) is
  encrypted (RFC 8291), so a browser's push service can't read it. What
  is not: the push service sees the endpoint, that the sender is
  CivicView (VAPID), the time, the size, the TTL (an event push expires
  at the event's start), the Urgency and the Topic. The Topic is an
  HMAC of the tag under a key derived from VAPID_PRIVATE_KEY (22
  URL-safe characters), never a plain hash: tags come from small
  guessable sets, so a hash could be reversed. Equal tags still give
  equal Topics. The privacy policy says exactly this; keep them in step.
- **Keys:** `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT`
  (Render) and `NEXT_PUBLIC_VAPID_PUBLIC_KEY` (Vercel, the same public
  key). Off until all are set. Made only by Jeffrey on his computer with
  `scripts/generate_vapid_keys.py`; never generated, printed or committed
  in a Claude session. One pair for good (a new pair ends every
  subscription).
- **Library:** http-ece + py-vapid (pywebpush's own building blocks) over
  httpx, not pywebpush (it needs cryptography 47 and aiohttp). py-vapid
  stays at 1.9.2 while cryptography is capped below 46.
- **Permission only from a tap:** Turn on in the settings list or Enable
  on the opt-in card; never on page load. In a browser the card comes
  only after a track, plus once when the Home Screen app opens (Jeffrey);
  never at sign-in. In Safari on an iPhone, Turn on shows the Add to Home
  Screen guide (wording in `lib/webPush.js` HOME_SCREEN_GUIDE, approved).
  `shouldOfferPush('launch')` is for the browser only: in the Android app
  it is always false, so the app's card works exactly as before web push
  (a test in `test-notifications.mjs` holds it).
- **Every push shows a notification** (iOS revokes the permission
  otherwise), even one the worker can't read. 3 or more of a channel on
  screen become one count notification. Pushes are handled one at a time.
- **Endpoints:** only the real push services (FCM, Mozilla, WNS, Apple);
  pruned only on 404 or 410, never on 403. Keys are checked as a point
  on P-256 at registration; a stored row whose keys can't be encrypted
  for is pruned at its first send.
- **Phones first:** on every send path the phones' results (held
  updates, last_push_at, pruning) are committed before any browser is
  tried; browsers go in their own transaction
  (`push_service._send_to_browsers`), and a failed browser in the
  summary pass releases its claim. A web push failure must never undo a
  phone's results.
- **Known gap:** a subscription the push service rotates reaches the
  server only when CivicView is next opened in that browser (no worker
  route yet; runbook, Web push, Known gap).
- **Badge:** the installed app's icon shows the bell's unread count.

## Former officials and candidates (settled 2026-10-15, durable)

Jeffrey's principle: former officials "are considered just citizens if
they are not in office, so it would seem like they have special
privileges just because they served." The same rules and wording apply
to every official and candidate, whatever the party. "Nothing is ever
deleted by this feature. Archive means frozen and hidden from
discovery, still readable by direct link." Code:
`services/page_lifecycle.py` (stages, titles, every permission check),
`services/page_lifecycle_job.py` (the daily notices), admin tab
Transitions (`routers/admin_transitions.py`).

- **Leaving office.** The page becomes "Former" the day the person
  leaves, titled like "Former State Senator, Ohio District 1 (2019 to
  2027)". Every official privilege ends that day (polls, events,
  liking, voting or commenting as the official); their own polls close
  to new votes and the results stay visible. A 30-day farewell window
  allows posts only; after it the page is read-only. Citizens keep
  commenting, liking and voting on the page, and citizen polls about
  them stay open, until the archive.
- **Archive.** Six months after leaving office (three months after a
  campaign ends): frozen; out of search, the map, feeds, suggestions
  and tracked lists; readable by direct link with an Archived banner;
  reports still work, because reports are the only way content comes
  down. Nothing is deleted.
- **Nobody's current official.** From the day someone leaves, they never
  appear as anyone's current official (address lookup, map, officials
  lists): the successor or "Vacant" shows instead. Until the archive
  they are still found by search and direct link, with the Former
  label. No new tracking from the day they leave; existing tracking
  continues until the archive, then ends.
- **Notices.** To the person (in-app, plus email where there is one): on
  leaving, 30 days before the archive, at the archive. One notice to
  each tracker, with a button to follow whoever replaced them, on
  unclaimed pages too. The ID.me sentence must be true before ID.me is
  live ("verify it once ID.me verification opens"). A first run never
  sends a backlog: for anything already past, only the one notice that
  fits today's stage, once.
- **Carried to a citizen account, each only by opt-in from the former
  account's dashboard:** their own name, for their own citizen account
  only, matched by ID.me's verified legal name and still reserved
  against everyone else (a nickname, Chuck and Charles, goes to Jeffrey
  in admin to approve with a source, after ID.me verification); a copy
  of tracked items, saved posts and notification settings; an optional
  "Served as" line, generated from our records, plain text, no badge,
  removable any time. Not carried: followers, any title or badge, any
  shortcut past verification. The citizen card shows "nothing about a
  citizen that isn't already public today": the name and the Served as
  line only.
- **Candidates who lose or withdraw:** the same steps on a shorter
  clock: 30-day farewell from certification (or the withdrawal date),
  "Former candidate for Governor of Florida (2026)" (titles name the
  state), archive 3 months after.
- **Winners:** "Official-elect" until sworn in, then the official page
  through a hand-off Jeffrey approves in admin; the campaign page is
  archived with a link both ways, and its followers get one "Follow in
  office" notice. Re-elected incumbents get no "-elect" label and no
  hand-off; their campaign page is archived 3 months after
  certification with a link to the official page, and its followers get
  the same notice. An incumbent who loses becomes Former on the day the
  term ends, not on certification; their campaign page follows the
  candidate clock.
- **Dates come from official sources only** (for the Florida primary,
  the Division of Elections or the Elections Canvassing Commission,
  not news). A "recorded on" date must never read as the day they left.
- **Unclaimed pages** get the same labels and timing from the data; only
  the notices to the person are skipped.
- **Deleting a rep or candidate account closes it**, in office or
  former: "Otherwise someone could delete their account the day before
  leaving to erase what they posted in office." Sign-in and private
  lists go; what they published stays. Citizen account deletion is
  unchanged.
- **Ids are pages (the seat-id rule).** When the person in any seat
  changes, the successor never inherits the predecessor's page, posts,
  polls, followers or account: the outgoing person keeps the id as
  their former record (`_former_members`), the newcomer gets a new id
  (`scripts/refresh_state_officials.py`). `app/data/id_holders.json`
  records who holds each id; data lint S-1 and S-2 enforce it.
- **Admin** sets a left-office date or race result with a source, sees
  the schedule, and every change records who and when. No delete
  buttons.

## The "Act as" multi-identity pattern (foundational)

When a viewer is signed in to 2+ identities (citizen + rep + candidate)
in the same browser, every engagement action — comment, vote, like,
dislike, react — routes through an explicit identity picker. The
viewer always knows which identity is acting, the backend records
the action against the right column, and analytics never conflate
self-engagement from different identity tracks.

How it shows up in code:

  • `useActiveIdentities({ isOwner })` (`frontend/lib/activeIdentities.js`)
    returns the list of signed-in identities. `isOwner=false` returns
    just the citizen on a page the viewer doesn't own; `isOwner=true`
    returns all signed-in identities (used on the /polls feed since
    every card is "the viewer's territory").
  • `pickEngagementIdentity({ identities })` returns one of:
      { single: kind }              — only one identity, fire directly
      { showPicker: [...identities] } — 2+ identities, always show picker
      { none: true }                 — no identities, prompt login
  • `IdentityPicker` (`frontend/components/IdentityPicker.js`) is the
    popover. Renders absolutely-positioned under the trigger button;
    click-outside + Esc close it.

How it shows up in the UI:

  • CommentsThread composer: identity badge becomes a dropdown when
    2+ identities are signed in, with "Act as" header. The chosen
    identity rides on every comment via `as_identity`.
  • FeedCard like/dislike: clicking pops the picker; chosen identity
    fires `reactToPost(..., asIdentity)`.
  • FeedCard vote: clicking a poll option pops the picker; chosen
    identity fires `votePoll(...)` (rep polls) or `voteOnCitizenPoll(...)`
    (citizen + standalone polls).
  • Rep page PostCard / PollCard / CitizenPollsSection: same pattern
    via PostingAsPicker (a sibling component) for the composer +
    IdentityPicker for action buttons.
  • Bill likes (components/bills/BillReactions.js, 2026-10-03): same
    picker. Decide add vs undo from THAT identity's slot in
    my_reactions, never from the row-level my_reaction: the backend
    sends a null slot per signed-in identity, and falling back to the
    row value made a citizen's like send an undo once the rep had liked
    (the CommentsThread bug fixed the same day).

Backend contract: every write endpoint that takes engagement accepts
an optional `as_identity` body field — one of `'citizen' | 'rep' |
'candidate'`. When the viewer is signed in to multiple identities and
the picker hasn't been shown (single-identity path), the backend
resolves identity from the request's bearer tokens / cookies using
citizen → rep → candidate precedence.

If you're adding a new engagement surface (new button, new modal, new
feature), wire it through this pattern. Don't roll a one-off
identity-resolution shortcut.

---

## Reusable shared components (use these, don't fork them)

Three component patterns recur across the app. Adding a new surface
should reach for these first.

- **`FeedCard`** (`frontend/components/polls/FeedCard.js`) — the
  canonical post / poll card used by `/polls`, `/posts`, AND the home
  page's National activity section. Anywhere you need to show a
  "sample of the real feed," wire this up via `fetchPostsFeed({ limit })`
  with a singleton-comments accordion at the section level. Props
  worth knowing: `card`, `kind`, `isCommentsOpen`, `onToggleComments`,
  `signedIn`, `onLoginRequired`, `onCardUpdated` (in-place patch),
  `onMutated` (fallback reload), `citizenViewer`. Don't fork a
  "preview" variant — anonymous viewers fall through to
  `onLoginRequired` for any engagement action; that IS the gate.

- **`PostActionsMenu`** (`frontend/components/PostActionsMenu.js`) —
  three-dot kebab dropdown that consolidates Edit / Delete / Report
  on every post surface. Items array is `{id, label, onClick,
  destructive?, disabled?}`. Trigger renders grayed + disabled when
  items is empty (safety net). Used by both `FeedCard` and `PostCard`
  so the two surfaces stay visually identical.

- **`IdentityPicker`** + **`PostingAsPicker`** — see the "Act as"
  section above. Required for every engagement write surface.

- **`PageChrome`** (`frontend/components/PageChrome.js`, 2026-10-03):
  the header for any standalone route: navbar + translucent back row
  pinned together (`StickyPageHeader`), with every navbar button
  (Citizen login, Subscribe, My Tracked, dashboard, Help build,
  Feedback) opening its window on the page, never `router.push('/')`.
  Used by /bills, /stats, /polls (and /posts) and the 404.
  Any wrapper holding a sticky header needs `flex-shrink: 0`, because
  `<body>` is a fixed-height flex column that does the scrolling.
  Deep components ask for the sign-in with `requestCitizenLogin()`
  (`lib/loginRequest.js`) instead of threading a callback.

- **`BillReactions`** + **`BillScopeProvider`**
  (`frontend/components/bills/`): bill likes on every bill surface.
  State / district counts use the page's rep on a profile (their
  constituents) and the viewer's own geography elsewhere (Jeffrey,
  2026-10-03). Per-viewer data, so the API lives at `/api/engagement`,
  never under the edge-cached `/api/bills`.

**CSS topology rule:** Component styles co-locate with the component.
Page chrome stays in the page-route stylesheet. FeedCard's styles
live in `frontend/components/polls/FeedCard.css` (imported by
FeedCard.js), NOT in `frontend/app/polls/polls.css`. A component
that silently relies on a page-route stylesheet breaks the moment
it's reused outside that route. When extracting a new shared
component, audit its selectors and pull them into a co-located
`.css` file from the start.

These conventions have Pinecone records in the `default` namespace
(`pattern-reuse-feedcard-on-preview-surfaces-20260528`,
`pattern-css-topology-component-vs-page-chrome-20260528`) for cross-
session continuity.

---

## Cross-session memory via Pinecone (optional layer)

Jeffrey installed a Cowork plugin called **pinecone-memory** that
wires the official `@pinecone-database/mcp` server into every session.
When it's loaded, you'll have `mcp__pinecone__*` tools available —
most importantly `search-records` and `upsert-records` against the
`claude-memory` index (1024-dim, cosine, serverless aws us-east-1,
embedding model `multilingual-e5-large`).

**Pinecone namespace for this project:** `default`. CivicView's ~42
records live in the `default` namespace (consolidated 2026-06-19 from 213; granular per-fix/per-step records folded into archive-* index records, durable lessons kept). (Legacy name preserved
to avoid a full 69-record migration — Pinecone doesn't support
namespace rename in place.) Cross-project records (Jeffrey's
working-style preferences, sandbox-tooling quirks, Pinecone MCP
conventions) live in the `shared` namespace. The pinecone-memory
plugin's SKILL.md (v0.3.0+) instructs sessions to search BOTH
this project's namespace AND `shared` on the first substantive
message, so cross-project lessons surface automatically alongside
CivicView-specific ones.

**Convention** (full version lives in the plugin's SKILL.md, summary
here so this manifest stays self-sufficient):

1. **Start of session, after Jeffrey's first substantive message:**
   `search-records` the `claude-memory` index with the topic of his
   message, `top_k=5`. If anything ≥ 0.70 comes back, briefly mention
   it before answering ("picking up where we left off on X"). If
   nothing relevant, proceed silently — don't narrate empty results.
2. **After substantive work:** `upsert-records` a memory whenever a
   commit lands, a design decision is made, a blocker is identified,
   a user preference is stated, or a non-obvious quirk surfaces. Use
   the metadata shape: `{text, kind, area, date, commit?}` where
   `kind ∈ {decision, fix, preference, quirk, fact, commit, blocker}`.
3. **Don't save:** secrets, raw code (link the commit SHA instead),
   long transcripts, anything Jeffrey says to forget.
4. **CLAUDE.md vs Pinecone:** This file is the authoritative manifest.
   If a Pinecone record contradicts CLAUDE.md, CLAUDE.md wins; the
   stale memory should be overwritten or deleted.

**If the MCP isn't loaded** (plugin not installed in this session,
key rotated, Pinecone down): proceed without it. The plugin is a
recall enhancement, not a hard dependency. The Read-the-handoff-doc
flow above is the baseline; Pinecone augments it.

---

## Sandbox tooling quirks worth knowing

Repeated bites in past sessions; full workarounds live in the `shared`
Pinecone memory records (search "sandbox quirk" / "fuse cache" /
"edit tool"). Headline list:

0. **Updated 2026-09-24: git through `device_bash` works cleanly ONLY
   after Jeffrey grants delete permission for the folder.** Without it
   the mount blocks unlink, so git strands `.git/index.lock` (and
   HEAD.lock) and Jeffrey's next git command fails; that happened once
   on 2026-09-24 and the lock was moved into `.git/_stale_locks/`. With
   delete permission granted for `C:\dev\US apps` (ask once per session
   with `device_request_delete_permission`), status, fetch, checkout,
   commit all ran with no locks left behind. Before any git write,
   check `ls .git/*.lock`; if one exists and no git process is running,
   move it into `.git/_stale_locks/`. Stage explicit paths only, never
   `git add -A`. If permission is declined, fall back to a cloud clone
   and a patch series.
   History of the earlier outage: **(as of 2026-09-13) a Windows update
   released 2026-09-08 stopped the Cowork workspace from mounting
   Jeffrey's connected folders.** Every `device_bash` call failed with
   `sandbox-helper: no Plan9 drive shares mounted`. Anthropic is
   tracking it and states **Claude Code is unaffected**, so the CLI
   is the fallback for anything needing a shell. Do NOT tell Jeffrey
   to reconnect folders — it does not help and this is not a
   permissions problem.
   - **Still works:** `device_list_dir`, `device_stage_files`,
     `device_commit_files`. So the workflow becomes *stage → edit and
     validate in the cloud container (python / esbuild / node all
     available there) → `device_commit_files` back*.
   - **Does not work:** anything executed on his machine — no git, no
     python, no tests, no `py_compile`. **Commits cannot be made from a
     Cowork session while this lasts** — hand Jeffrey the commit message
     to run himself, or do the git work in Claude Code.
   - **Trick:** git state can still be READ without a shell by staging
     `.git` files directly — `.git/HEAD` gives the branch,
     `.git/refs/heads/<branch>` the local tip, and
     `.git/refs/remotes/origin/<branch>` the remote tip. Comparing the
     last two proves whether a branch is pushed.
   - That outage was over by 2026-09-24; item 0 above is current.

1. **Recurring `bad signature 0x00000000` git-index corruption.**
   Fix: `rm -f .git/index .git/index.lock && git read-tree HEAD`
   (or `git reset --mixed HEAD` if read-tree errors). Check the
   `shared` Pinecone records for the deeper recipe.
2. **Edit / Write tool silently truncates files — at ANY size.**
   (2026-06-05: bit a 123-line file, not just >600-line ones.) Do
   ALL repo file edits via short Python scripts using the safe
   pattern: write to `<file>.tmp`, assert `os.path.getsize(tmp)`
   is sane, then `os.replace(tmp, file)`. NEVER `open(path,'w')`
   directly on the target — Python truncates the file before
   constructor errors (e.g. a bad `newline=` arg) are raised;
   MapView.js was zeroed exactly this way (recovered via
   `git show HEAD:<path>`). Parse-check (esbuild) after writes.
3. **`git status --short` can return hundreds of phantom
   deletions** when the index is corrupted. Resolve the
   corruption before trusting status.
4. **Stale file snapshots cut BOTH ways.** The Read tool can
   serve a stale cached version after a sandbox-side edit (verify
   with `wc -l + tail` via bash) — and the bash FUSE mount can
   serve a stale snapshot of a file Jeffrey just edited on
   Windows (2026-06-05: the Keys file showed 24 lines in bash
   while the Read tool saw the real 26-line file). If bash and
   Read disagree, trust whichever reflects the expected recent
   change.
5. **This sandbox's git may not read the repo index**
   (`index uses 'l' extension`, written by newer git on Windows):
   `git status` / `diff`-vs-index fail; `git show` / `log` work
   fine. Run index-touching git on Jeffrey's machine; recover
   clobbered files via `git show HEAD:<path> > <path>`.

## Quick facts you'll be asked

- **Production:** Backend on Render Standard ($25/mo — NO sleep, no
  cold start; the old "sleeps after 15 min" note was stale, corrected
  with #29), frontend on Vercel, Postgres on Render. Public read-only
  API is edge-cached via Cloudflare on `api.civicview.app`.
- **Web push** (2026-10-18): browsers, the iPhone Home Screen app and the
  Windows app get the same pushes as the Android app once the VAPID keys
  are set (README row #118).
- **Distribution:** web (civicview.app) + installable desktop PWA +
  Google Play (v1.1.0 LIVE) + Microsoft Store (LIVE since mid-September
  2026). All four are the ONE live site; only
  native-shell changes need a store release.
- **Repo:** `https://github.com/Jeffreynuez/civicview` (PUBLIC —
  made public pre-Indiegogo for transparency; Jeffrey corrected the
  stale 'private' note 2026-06-10. No secrets live in the repo).
  Branch protection on `main`; PR-only workflow. Jeffrey is the
  sole maintainer — GitHub's "Require approval of the most recent
  reviewable push" MUST be OFF or he can't self-merge.
- **Three identities** can coexist in one browser: citizen / rep /
  candidate. Separate cookies + bearer tokens per identity. The
  engagement-write side uses citizen → rep → candidate precedence.
- **Auto-migrate runs on backend boot** (`backend/app/db.py`).
  BOOLEAN NOT NULL columns must use `server_default=expression.false()`
  or Postgres rejects the migration. See the "Failed to fetch"
  incident notes in the handoff.
- **Requests line up for the database** (2027-01-01, `get_db` in
  `backend/app/db.py`). `REQUEST_DB_SLOTS` requests use it at once and
  the rest wait, holding no thread and no connection; after 20 seconds
  the answer is a 503 that says CivicView is busy. An async endpoint that
  waits on an outside service first (Congress.gov, a geocoder) must not
  take `get_db`: open `with SessionLocal() as db:` after the wait, with
  no `await` inside. `tests/test_database_line.py` checks both.
- **Member votes** (Votes tab, party-line figure, Compare) come from the
  stored House Clerk and Senate roll calls, not a live third-party call;
  `GET /api/admin/roll-calls` shows what is stored.
- **Home page hero stats** are powered by `GET /api/stats/summary`
  (unauthenticated; `backend/app/routers/stats.py`). Returns
  structural constants (Senators=100, Representatives=435, SCOTUS=9)
  plus live `COUNT()`s for `reps_joined` / `verified_citizens` /
  `demo_accounts_created`. The demo-accounts tile retires when
  ID.me ships and `verified_citizens` becomes meaningful.

## File paths in this environment

- Workspace folder: `C:\dev\US apps\CivicLens`
  (Windows-side, as Jeffrey sees it).
- Sandbox mount: `/sessions/<session-id>/mnt/dev/US apps/CivicLens`
  (bash-side). Never expose `/sessions/...` paths to Jeffrey —
  they look like backend infrastructure and cause confusion.
- Keys + secrets live in `C:\dev\US apps\Keys\`
  (sibling to the repo, never inside it). Don't read those files
  unless explicitly asked.

### The 2026-08 move off the Desktop, and the folder conventions it left behind

`US apps` used to live at `C:\Users\jeffr\Desktop\US apps`. It was
moved to `C:\dev\US apps` (same move that took
`App creation business` to `C:\dev\App creation business`) to get
off Windows Search indexing and the thumbnail cache, which were the
suspected source of the long-running mount stale-read problems, and
to buy back 15 characters against the 260-char path limit. The move
was robocopy copy-then-verify-then-rename, never cut-and-paste.

Three conventions came out of that transfer. They are not
housekeeping trivia — a session that misreads any of them will go
edit the wrong copy of the repo.

**A `_old` suffix means "deliberately disconnected, do not read."**
After the copy was verified, the source folder was *renamed* rather
than deleted — `C:\Users\jeffr\Desktop\US apps _old`. The rename is
the mechanism: it breaks the path that Claude projects and Cowork
sessions had connected, so a stale session connection resolves to
nothing instead of silently serving a months-old copy of the repo.
The old tree is intact inside it as a rollback, and it stays that
way on purpose. Never read from, write to, or offer to "restore"
anything under a `_old` folder, and never suggest deleting one.

**Empty folders on the Desktop are session artifacts, not content.**
`C:\Users\jeffr\Desktop\US apps` exists again and looks like a real
folder. It is not. Sessions that still carried the old path
*recreated* the directory shell when they tried to write to it —
so it holds empty stubs (an empty `CivicLens`, for one) plus
whatever genuinely never moved. An empty `CivicLens` on the Desktop
is a decoy; the repo is only ever at `C:\dev\US apps\CivicLens`.
If a folder listing shows two things both labeled "US apps", the
one under `C:\dev` is live.

**`Android Studio` was excluded from the move on purpose, and has
since been relocated properly.** `US apps\Android Studio\` was never
project files — it was the Android Studio IDE installation itself,
3.3 GB of `bin/`, `jbr/`, `lib/`, `modules/`. A program install
cannot be relocated with a file copy, because Windows shortcuts,
uninstaller entries and registry keys all point at the install path,
so the documented instruction was to leave it on the Desktop and
move everything else. That is why it was absent from `C:\dev\US apps`
and why that absence was correct rather than an oversight.

On 2026-09-13 it was moved the right way: uninstalled via its own
`uninstall.exe` with the settings-removal options declined, then
reinstalled fresh from the current stable release. **It now lives at
`C:\Program Files\Android\Android Studio`** and the Desktop copy is
gone. Everything user-side survived untouched, which is the whole
reason uninstall-and-reinstall is the correct method and copying is
not: the SDK at `C:\Users\jeffr\AppData\Local\Android\Sdk`, the IDE
settings under `%APPDATA%\Google\`, the AVDs and debug keystore in
`C:\Users\jeffr\.android`, and the Gradle caches in
`C:\Users\jeffr\.gradle`.

Stale Desktop paths still appear in older Pinecone records and docs
written before the move. Substitute `C:\dev\` mentally; the folder
names below the top level are unchanged.

### The Android toolchain, and the JDK ceiling that will bite again

Verified working 2026-09-13: Gradle sync and `BUILD SUCCESSFUL` on
Android Studio Quail 4 with every Capacitor module resolving.

The build pins Gradle **8.14.3** (`gradle/wrapper/gradle-wrapper.properties`)
and AGP **8.13.0** (`frontend/android/build.gradle`), with `compileSdk`
and `targetSdk` at 36 and `minSdk` 24. Nothing in the build references
the IDE's location: `local.properties` points `sdk.dir` at AppData, and
`gradle.properties` deliberately contains no `org.gradle.java.home`.
Keep it that way — it is why moving the IDE could not break the build.

**The trap.** Gradle 8.14.3 runs only on Java 17 through 24. Android
Studio Quail 4 bundles JetBrains Runtime **25**, so the bundled runtime
is one release too new for the wrapper and a fresh install fails sync
with "Incompatible Gradle JVM version". The fix is always to point the
Gradle JDK at a supported JDK, **never** to bump Gradle — going to
Gradle 9.1+ for Java 25 would drag AGP along with it, and that is a
real migration, not a config tweak. Do not accept the IDE's "Project
update recommended / AGP Upgrade Assistant" or "Migrate to Gradle
Daemon toolchain" prompts casually; they change a build config that
ships to Play.

Current setting: `gradleJvm` is **`ms-21`**, Microsoft OpenJDK 21 in
`C:\Users\jeffr\.jdks`, downloaded through the IDE because no real
JDK 21 remained on the machine after the reinstall. JDK 21 is the
choice because it is the newest LTS under Gradle's ceiling and is what
AGP 8.13 is tested against.

**Two decoys to know about when this recurs.** First, the Gradle JDK
dropdown still lists a `jbr-21` entry left over in
`%APPDATA%\Google\AndroidStudio*\options\jdk.table.xml` from the
previous install. Its label says 21 but its path now resolves to
`C:\Program Files\Android\Android Studio\jbr`, which is **JBR 25**
(`release` reads `JAVA_VERSION="25.0.3"`). Selecting it looks like a
fix and changes nothing. Second, `frontend/android/.gradle/config.properties`
holds `java.home` pointing at that same bundled JBR; it is the value
behind the `GRADLE_LOCAL_JAVA_HOME` entry and applies only while that
macro is the selected `gradleJvm`. It is inert right now, but it is
live again the moment anything reselects `GRADLE_LOCAL_JAVA_HOME`.
Trust the `release` file in a JDK's folder over the name in the
dropdown.

---

If you've read this far, you have enough context to ask Jeffrey
what he wants to work on today. Then read the handoff doc + the
specific files relevant to the task before touching anything.

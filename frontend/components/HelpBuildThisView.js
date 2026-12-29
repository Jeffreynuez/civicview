'use client';

// CivicView — Copyright (c) 2026 Jeffrey De La Nuez. All rights reserved.
// Proprietary and confidential. See LICENSE at the repository root.

/**
 * HelpBuildThisView: full-page overlay for the project's transparent
 * status: what's shipped, what's in progress, what's blocked on
 * real-dollar funding (with exact amounts and source citations so
 * backers can sanity-check the numbers), the future product features
 * list, and a primary CTA to the crowdfund.
 *
 * Why surface this so prominently? Civic-tech projects live or die
 * on trust. Backers need to see specific numbers tied to specific
 * unlocks ("$1,050 → trademark filing" beats "help fund our growth"
 * by a wide margin), and visitors who can't or won't donate should
 * still be able to see exactly where the project is and where it's
 * going. That's the whole pitch of going grassroots over investor.
 *
 * Layout follows the Claude Design export at
 * /Design Exports/civicview-help-build-this-page/. Styles live in
 * ./HelpBuildThisView.css.
 *
 * Props:
 *   onClose()           collapse the overlay
 *   compactNavbarProps  the slim Navbar shown at the top of the
 *                       overlay (forwarded to <Navbar compact ... />)
 */
import { useEffect, useRef, useState } from 'react';
import useFocusTrap from '../lib/useFocusTrap';
import Navbar from './Navbar';
import './HelpBuildThisView.css';

// The crowdfund runs on Indiegogo. CROWDFUND_STAGE moves through three
// stages, and the CTAs, the progress meter and the per-line "Fund this
// line" buttons all branch on it:
//   'soon'     no public Indiegogo page yet: the CTA is a disabled pill
//   'preview'  the Indiegogo preview page is up: the CTA links to it so
//              people can follow the campaign before it launches
//   'live'     pledges are open (planned launch: January 12, 2027)
// CROWDFUND_URL is the project URL from Indiegogo's Settings > General,
// in the new platform's /en/projects/<creator>/<project> form. Check it
// against the real page before moving past 'soon'.
const CROWDFUND_URL = 'https://www.indiegogo.com/en/projects/civicview/civicview';
const CROWDFUND_STAGE = 'preview';
const CROWDFUND_LIVE = CROWDFUND_STAGE === 'live';
const CROWDFUND_FOLLOWABLE = CROWDFUND_STAGE === 'preview' || CROWDFUND_LIVE;

// The campaign's goal. Indiegogo campaigns are all or nothing, so the
// goal is the amount that switches verification on (ID.me setup, the
// attorney review, the DMCA agent, a year of hosting, Indiegogo's fees
// and reserve, the first verifications). Stretch goals then run down
// the lines on this page to the full plan, FUND_GOAL below.
const CAMPAIGN_GOAL = 7000;

// Goal: line-item costs + the operating buffer that bridges us to
// recurring subscription revenue. The 5-year financial model (in
// docs/civicview_financial_model.xlsx) shows cumulative break-even
// at the end of Year 3, once we hit ~50K users and ~1,500 paying
// subscribers at the modeled 3% conversion rate. The buffer covers
// ~6 months of Year-2 operations, legal review and a modest launch
// push so we don't run out of runway while subscription revenue
// ramps from $1.8K in Y1 to $90K in Y3.
//   One-time line items:     2,400 + 1,050 + 6            =  3,456
//   Year-1 recurring (12mo): (100 + 45 + 20)*12 + 15      =  1,995
//                                                         =  5,451
//   + Year-2 runway buffer (6 months)                     ≈  7,000
//   + Legal review + launch outreach                      ≈  2,700
//                                                         ≈ 15,151, shown as 15,000
//                                         (the small overage is absorbed by the buffer)
// 2026-10-03: down from 25,000. The ProPublica Congress API ($500/mo)
// shut down and we use the free Congress.gov API instead; the Google
// Civic API is free (it was listed at $200-500/mo); hosting is the
// real Render bill ($25 Standard web service + $19 Basic Postgres +
// storage, about $45/mo, not $25); CivicView, Inc. is already
// incorporated, so there is no formation fee. Vote Smart stays
// optional and outside the total.
const FUND_GOAL = 15000;

// ────────────────────────────────────────────────────────────────────
// CONTENT: single source of truth. Keep entries concise; long-form
// rationale lives in the README. Each blocked-on-funding line carries
// an exact dollar amount and a source the user can audit, which is
// the whole point of going transparent.
// ────────────────────────────────────────────────────────────────────

// What's shipped: 49 items. AI integration, moderation, appeals,
// /polls feed, self-engagement, reply threading, candidate slice
// (auth + composer + dashboard + engagement parity), bill / vote /
// EO AI summaries, official photos, identity-model spec, plus
// recent Phase 5 / 6 work (in-app notifications, multi-identity
// engagement picker, events as a tab, candidate profile redesign,
// congress photo backfill, feedback triage pipeline, security
// foundation). Volume itself is a trust signal: don't truncate.
const SHIPPED = [
  ['Interactive U.S. map', 'All 50 states + 435 congressional districts, click to drill in.'],
  ['Federal officials directory', 'President, VP, Cabinet, SCOTUS, House + Senate leadership, all 535 Congress members with profile photos.'],
  ['Florida full coverage', 'State senate + house, statewide execs, 2026 candidates, election dates.'],
  ['Address → rep lookup', 'Street / ZIP / city resolves to a specific representative.'],
  ['Rep pages', 'Posts, polls (4 visibility modes), comments, reactions, owner dashboard, scope filter.'],
  ['Citizen-led polls on unclaimed pages', 'Per-user / per-page caps, archive-on-claim.'],
  ['Standalone citizen polls', 'Not tied to any rep page, global rate-limited.'],
  ['Global /polls feed', 'Kind chips, comments, AI-powered semantic filter.'],
  ['AI integration', 'Claude Haiku 4.5: comment sentiment + tone, semantic filter chips, post summarization, poll classification.'],
  ['Bill / vote / executive-order / ballot measure AI summaries', 'CRS summary + Haiku plain-English translation on every bill, "What was this vote?" explainer, EO abstract + Haiku translation on every EO, and "Explain in plain English" on every ballot measure (what it does, and what a Yes and a No vote mean). Cached per-bill, per-vote, per-EO, per-measure.'],
  ['Moderation system', 'Report flow on every surface, auto-hide threshold, admin queue: Dismiss / Hide / Unhide / Suspend, cascade-hide on suspension.'],
  ['Appeals system', 'Citizens and reps can appeal hidden content + suspensions; admin queue with Grant / Deny + reason logging.'],
  ['Email notifications', 'Built on Resend: moderation events, appeal submissions, decisions, suspension notices. Switches on with the launch email setup.'],
  ['Three-identity auth', 'Rep / citizen / candidate sessions with distinct cookies + bearer tokens. One person can be signed in as all three at once, with cross-origin-safe cookies.'],
  ['Candidate accounts', 'Self-serve login modal, admin-approved claim flow, dedicated dashboard. Shipped alongside the identity-model spec doc.'],
  ['Candidate page composer', 'Verified candidates can post + manage polls + run events on their own candidate page.'],
  ['Self-engagement', 'Reps + candidates can like, vote, and comment on their own posts and polls. Author badge surfaces page-owner voice in comment threads.'],
  ['Reply threading with guests', 'Top-level comments are open to all citizens; replies are for the post creator + the original commenter. Either of them can bring in up to 3 other citizens, by invitation or by accepting a request, and every guest reply says how they got in. Always public to read. Prevents citizen-vs-citizen pile-ons while keeping the rep ↔ constituent conversation flowing.'],
  ['"On the ballot" home surface', 'Key election dates + a featured race.'],
  ['"Popular polls" home surface', 'Rep-authored and citizen-authored polls, mixed.'],
  ['"National activity" home surface', 'The most engaged posts from reps and candidates.'],
  ['Demo citizen accounts', 'Pick a name + state + district and try the engagement features end-to-end.'],
  ['Constituent dashboard', 'My tracked pages, my polls, my comments, my hidden-by-moderation with one-click appeals.'],
  ['Responsive layouts', 'Mobile + desktop, including a draggable map / panel split on phones.'],
  ['Installable PWA', 'Pin to home screen on Android + iOS for a near-app-store feel.'],
  ['Light-only theme', 'Respects each component’s design; OS dark mode handled at the chrome level.'],
  ['Two waitlists', 'Address verification + "Claim this page" for real reps.'],
  ['Identity model spec', 'Source-of-truth PDF in docs/identity-model.pdf covering the three-tier engagement ladder, verification gates, lifecycle transitions, and the election-win promotion path.'],
  ['Phase 5 polish: in-app notifications, image uploads, long-post collapse', 'Notification bell + dropdown menu with cross-identity inbox; reps and candidates can attach images to posts; posts longer than ~400 characters collapse to a preview with an "Expand" pill in the corner; body is now optional so poll-only and image-only posts are supported.'],
  ['Multi-identity engagement picker (Phase 6)', 'Users signed into multiple accounts (citizen + rep, or all three) see a small picker when reacting, voting, or commenting so they choose which identity engages. Per-identity ✓ markers on reactions and votes, edge-aware popover positioning, reply threading enforced per the two-party rule.'],
  ['Events as a tab on rep + candidate pages', 'Upcoming events moved out of the bottom-of-feed position into a top tab strip alongside Feed (and Dashboard for owners), so events stay one tap from the hero regardless of post volume on mobile.'],
  ['Candidate profile centered hero + collapse toggle', 'Candidates now have the same centered-hero layout + chevron-collapse treatment as reps, with their signature dark color preserved so the two profile types stay visually distinct at a glance.'],
  ['Congress photo coverage backfill', 'Wikipedia-sourced portraits added for 91 sitting members of Congress missing from the community photo mirror: the entire new 119th Congress class + mid-cycle appointees (Ashley Moody, John James, Mike Lawler, Nick Begich III, and ~87 others) now render with real photos instead of initials.'],
  ['Feedback button + triage pipeline', 'Users tap Feedback from the navbar menu → embedded Google Form opens in an overlay → submission lands in a linked Sheet. From there: an Apps Script trigger sends an instant acknowledgement to submitters who included an email, and a weekly Monday digest classifies new submissions (bug / feature / correction / praise / general) + drafts personalized reply emails for review.'],
  ['Security foundation', 'Cloudflare WAF + DDoS protection + rate-limiting on /api/admin/* sits in front of the FastAPI backend; GitHub Dependabot security updates + CodeQL static analysis + Secret Scanning with Push Protection are active on the public source repo; automated daily Postgres backups on the paid Render plan; documented incident-response runbook (docs/INCIDENT-RESPONSE.md) and security-posture doc (docs/SECURITY.md) covering setup, rotation cadences, and the playbook for compromised-admin / DB-breach / DDoS / credential-leak scenarios.'],
  ['Bills & Votes', 'Interactive bills page with a selectable House / Senate seat chart, recent roll-call votes, a slate tally, an inline "What was this vote?" AI explainer, deep-linkable votes, and a full voting record on every member profile.'],
  ['Compare officials & candidates', 'Side-by-side compare of any reps and/or candidates: party-line %, top-issue stances, experience, recent bills, and shared roll-call votes with an agreement-rate bar and agree / disagree filters. Swipeable cards on mobile.'],
  ['Track reps, candidates, bills & elections', 'Follow anything from a bookmark on its card. One short notification settings list decides what reaches the bell, the phone and email, with Mute per official. Tracked federal bills are checked on Congress.gov every day.'],
  ['My Tracked center', 'One place to view and manage everything you follow, grouped by type with per-category search / filter and a Mute button per official.'],
  ['Save / bookmark posts & polls', 'Bookmark any post or poll to a Saved section on your dashboard.'],
  ['Optional poll demographic forms', 'Poll creators can attach standardized demographic questions; results display aggregate-only with k-anonymity suppression, geography and demographic cross-tabs, inline charts, and CSV export. Reusable opt-in citizen demographic profile, with sensitive categories consent-gated.'],
  ['Two-factor authentication', 'TOTP 2FA with encrypted secrets and bcrypt-hashed recovery codes, enforced at first login for rep / candidate / admin identities.'],
  ['Password reset', 'Single-use, time-limited email reset links, with anti-enumeration on the request step.'],
  ['Self-serve account deletion', 'Soft delete with a 30-day recovery window, or immediate hard delete; verified identities archive a one-way hash so re-signup skips re-verification.'],
  ['Weekly civic digest email', 'Opt-in weekly roundup of your tracked officials’ posts and polls, polls closing soon, and upcoming district events. Built and ready to switch on at launch.'],
  ['Engagement rate limiting', 'Sliding-window limits on comments, reactions, votes, reports, and poll / post creation to curb spam and abuse.'],
  ['Public stats page', 'Live transparency dashboard: government-structure counts, identity / engagement / content totals, and 8-week signup and poll-vote trend charts.'],
  ['Start-page preference', 'Citizens choose which surface CivicView opens on: Home, Polls, Posts, Bills, Dashboard, or Stats.'],
  ['Android and Windows apps', 'Live on Google Play and the Microsoft Store. Both are thin shells around the live site, so a web deploy updates the apps instantly.'],
];

const IN_PROGRESS = [
  ['Deeper coverage beyond Florida', 'State legislators and statewide officials are in for all 50 states. Candidates, local officials, photos and issue summaries for the other 49 states are ongoing content work.'],
  ['Email deliverability hardening', 'Adding SPF / DKIM / DMARC records on civicview.app so acknowledgement and notification emails clear Yahoo / Gmail / Outlook spam filters reliably. Setup happens in the Workspace admin console + DNS provider.'],
  ['Election-win promotion flow (UI)', 'Backend endpoint shipped (admin can promote a winning candidate to a rep account and archive the defeated incumbent). UI surface for triggering the promotion + a confirmation flow still pending.'],
  ['Crowdfunding launch', 'CivicView, Inc. is incorporated as a Florida benefit corporation. The Indiegogo campaign that pays for the lines below is planned for January 2027.'],
];

// Funding: grouped one-time vs recurring with cluster subtotals.
const FUNDING_ONETIME = [
  {
    title: 'Verified citizen identity (ID.me Relying Party contract)',
    cost: '$2,400',
    costSuffix: 'setup + $1.50/verified user',
    body: 'Real "Verified citizen" badges replace today’s "Unverified" labels. Vote integrity, district-scoped engagement, and abuse moderation all become meaningfully reliable.',
    source: 'ID.me business pricing for civic-tech Relying Parties, id.me/business',
  },
  {
    title: 'Federal trademark filing (CivicView, 3 classes)',
    cost: '$1,050',
    costSuffix: 'one-time',
    body: 'Protects the CivicView name from copycats once the user base grows. Three classes cover software (9), SaaS (42), and online community services (45).',
    source: 'USPTO fee schedule, uspto.gov/learning-and-resources/fees-and-payment',
  },
  {
    title: 'DMCA agent registration',
    cost: '$6',
    costSuffix: 'every 3 years',
    body: 'Required for §512 safe-harbor protection now that citizens can post polls and comments. Without it, the project carries personal liability for any user-generated content.',
    source: 'dmca.copyright.gov',
  },
];

const FUNDING_RECURRING = [
  {
    title: 'Open States API (higher-volume access)',
    cost: '$100',
    costSuffix: '/ month, estimate',
    body: 'Live state legislature bills and votes for all 50 states at production volume. State legislator rosters are already curated for every state; this keeps their bills and votes current. An estimate until Plural, which now runs Open States, quotes it.',
    source: 'docs.openstates.org/api-v3 (Open States, now run by Plural)',
  },
  {
    title: 'Domain renewal: civicview.app',
    cost: '$15',
    costSuffix: '/ year',
    body: 'Keeps the project at its primary domain.',
    source: 'Cloudflare Registrar at-cost pricing',
  },
  {
    title: 'Hosting: Render web service + Postgres',
    cost: '$45',
    costSuffix: '/ month combined',
    body: 'A Standard web service ($25) and a Basic Postgres database ($19 plus storage): no cold start on first visit, and the database stays warm with daily backups. Paid out of pocket today; the campaign moves it onto the project so it doesn’t depend on the founder absorbing it.',
    source: 'render.com/pricing: Standard web service $25/mo, Basic-1GB Postgres $19/mo, storage $0.30/GB',
  },
  {
    title: 'Vercel Pro (frontend)',
    cost: '$20',
    costSuffix: '/ month, only if free tier hits limits',
    body: 'Higher bandwidth + analytics. Held in reserve; the free tier is fine for now.',
    source: 'vercel.com/pricing',
  },
  {
    title: 'Vote Smart API: issue positions (optional, future add-on)',
    cost: '$4,850',
    costSuffix: '/ year (Public-Facing Platform License)',
    body: 'Non-partisan, candidate-submitted issue positions (Political Courage Test) for officials and candidates: the one profile field no free API fully provides. Strictly optional: today we ship neutral, sourced issue summaries derived from each official\u2019s legislative record, and that stays free. This license would layer in stated stances where available. Deferred until post-launch budget allows; quoted June 2026.',
    source: 'votesmart.org/votesmart-api: Public-Facing Platform License, 1-year subscription',
  },
];

// Buffer cluster: bridges the gap between Year-1 line items and the
// point at which subscription revenue covers recurring costs. The
// 5-year financial model projects cumulative break-even at the end
// of Year 3; raising buffer here means we don't have to do an
// emergency top-up campaign in Y2 when paid-user count is still
// climbing toward break-even.
const FUNDING_BUFFER = [
  {
    title: 'Year-2 operating runway (6 months)',
    cost: '$7,000',
    costSuffix: 'one-time buffer',
    body: 'Subscription revenue at the modeled 3% conversion is $1.8K in Y1 and $18K in Y2, not enough to fully cover the growing ID.me verification bill + Render hosting yet. This 6-month cushion buys us through the ramp until paid users cross break-even (~end of Y2 at 300 paying subscribers).',
    source: '5-year financial model: docs/civicview_financial_model.xlsx',
  },
  {
    title: 'Legal review + launch outreach',
    cost: '$2,700',
    costSuffix: 'one-time',
    body: 'Registered agent, an attorney review of the terms of service + privacy policy (required before holding subscription funds or signing the ID.me Relying Party contract), plus a modest civic-tech press / event budget for launch. CivicView, Inc. is already incorporated, so there is no formation fee.',
    source: 'LegalZoom comparable pricing + civic-tech event fee schedules',
  },
];

// Roadmap: aspirational features, no cost estimates yet. Dropped
// the standalone "AI integration" entry because AI shipped (it now
// lives in SHIPPED).
const ROADMAP = [
  {
    title: 'Video posts on rep / candidate pages',
    body: 'Needs a transcoding pipeline (Mux or Cloudflare Stream), a sane size cap, and a moderation queue tied into the existing DMCA flow.',
    icon: 'video',
    tag: 'Needs infra',
  },
  {
    title: 'Live-streamed town halls',
    body: 'A rep goes live, citizens get a PWA push notification, the stream archives back into the post feed when it ends.',
    icon: 'live',
    tag: 'Wish list',
  },
  {
    title: '1-on-1 live debates between reps / candidates',
    body: 'Request / accept flow, surfaced on both pages and the On-the-ballot section while live. The high-trust use case for the streaming pipeline.',
    icon: 'debate',
    tag: 'Wish list',
  },
  {
    title: 'Optional citizen nicknames',
    body: 'Verified citizens can choose a display nickname instead of their legal name on public surfaces. Identity verification still happens against the real name underneath.',
    icon: 'nickname',
    tag: 'Privacy',
  },
];

const ONETIME_TOTAL_LABEL = '$3,456 total one-time';
const RECURRING_TOTAL_LABEL = '~$2,000 / first year';
const BUFFER_TOTAL_LABEL = '$9,700 operating buffer';
const LARGEST_PENDING = 'ID.me · $2,400';
const LARGEST_PENDING_SUB = 'unlocks verified citizen accounts';

const fmt$ = (n) => '$' + n.toLocaleString('en-US');

export default function HelpBuildThisView({ onClose, compactNavbarProps = {} }) {
  // Keep Tab inside this dialog; give focus back when it closes (audit F6).
  const dialogRef = useRef(null);
  useFocusTrap(dialogRef, true);
  // Lock background scroll while the overlay is up, same pattern as
  // PageView. Prevents iOS rubber-band from exposing the map behind.
  useEffect(() => {
    if (typeof document === 'undefined') return;
    const prev = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => { document.body.style.overflow = prev; };
  }, []);

  // Section open/close state. The funding section opens by default
  // (it's the trust artifact; receipts visible on first paint).
  const [open, setOpen] = useState(new Set(['money']));
  const toggle = (k) => setOpen((prev) => {
    const next = new Set(prev);
    if (next.has(k)) next.delete(k);
    else next.add(k);
    return next;
  });

  return (
    <div
      ref={dialogRef}
      role="dialog"
      aria-modal="true"
      aria-label="Help build CivicView"
      style={{
        position: 'fixed',
        top: 0, left: 0, right: 0, bottom: 0,
        zIndex: 1200,
      }}
    >
      <div className="hb-page">
        {/* Compact navbar, same chrome as PageView. */}
        <Navbar compact {...compactNavbarProps} onHome={onClose} />

        {/* Page top bar: back to map, page title, spacer. */}
        <div className="hb-topbar">
          <button type="button" className="hb-topbar__back" onClick={onClose}>
            <ArrowLeftIcon size={14} />
            <span>Back</span>
          </button>
          <div className="hb-topbar__title">Help build CivicView</div>
          <div className="hb-topbar__spacer" aria-hidden />
        </div>

        <div className="hb-scroll">
          <main className="hb-main" data-tutorial="helpbuild-content">
            <Hero />
            <ProgressMeter />

            <Section
              eyebrow="What's shipped"
              title="Already built"
              count={SHIPPED.length}
              isOpen={open.has('shipped')}
              onToggle={() => toggle('shipped')}
              sub={open.has('shipped') ? null : 'Every feature already in production. The volume itself is the trust signal; expand to read the list.'}
            >
              <Checklist items={SHIPPED} kind="shipped" />
            </Section>

            <Section
              eyebrow="What's next"
              title="In progress"
              count={IN_PROGRESS.length}
              isOpen={open.has('progress')}
              onToggle={() => toggle('progress')}
            >
              <Checklist items={IN_PROGRESS} kind="progress" />
            </Section>

            <Section
              modifier="hb-section--money"
              eyebrow="Where the money goes"
              title="Blocked on funding"
              count={FUNDING_ONETIME.length + FUNDING_RECURRING.length + FUNDING_BUFFER.length}
              isOpen={open.has('money')}
              onToggle={() => toggle('money')}
              sub="Every line below is an exact cost with a citation. Backers can verify the numbers themselves; we'd rather over-disclose than handwave."
            >
              <div className="hb-money-intro">
                <span className="hb-money-intro__icon"><InfoIcon size={16} /></span>
                <div>
                  <strong>How to read this.</strong> Each row is one thing we can&rsquo;t ship without funding,
                  paired with the actual contract or pricing page. Grouped into one-time costs (paid once),
                  recurring (paid every month or year, on top), and an operating buffer that bridges us to
                  subscription-revenue break-even per our 5-year financial model.
                </div>
              </div>
              <MoneyCluster
                title="One-time costs"
                sub="paid once, then done"
                items={FUNDING_ONETIME}
                total={ONETIME_TOTAL_LABEL}
              />
              <MoneyCluster
                title="Recurring costs"
                sub="ongoing infra + data licenses"
                items={FUNDING_RECURRING}
                total={RECURRING_TOTAL_LABEL}
              />
              <MoneyCluster
                title="Operating buffer"
                sub="bridges us to subscription break-even"
                items={FUNDING_BUFFER}
                total={BUFFER_TOTAL_LABEL}
              />
            </Section>

            <Section
              eyebrow="On the roadmap"
              title="Future product features"
              count={ROADMAP.length}
              isOpen={open.has('roadmap')}
              onToggle={() => toggle('roadmap')}
              sub={open.has('roadmap') ? 'Aspirational, no costs yet. These get a "Fund this" treatment only after we scope the infra.' : null}
            >
              <Roadmap />
            </Section>

            <Footer />
          </main>
        </div>

        <StickyMobileCTA />
      </div>
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────
// HERO
// ─────────────────────────────────────────────────────────────────────
function Hero() {
  return (
    <section className="hb-hero">
      {/* Faint watermark behind the headline: radial circles forming a
          large CIVIC·TECH glyph at low opacity. */}
      <svg className="hb-hero__watermark" viewBox="0 0 100 100" aria-hidden="true">
        <circle cx="50" cy="50" r="48" fill="none" stroke="white" strokeWidth="0.8" />
        <path d="M50 4 V96 M4 50 H96" stroke="white" strokeWidth="0.4" />
        <circle cx="50" cy="50" r="32" fill="none" stroke="white" strokeWidth="0.4" />
        <circle cx="50" cy="50" r="16" fill="none" stroke="white" strokeWidth="0.4" />
        <text x="50" y="56" textAnchor="middle" fontSize="11" fontWeight="800" fill="white" fontFamily="Geist">
          CIVIC&middot;TECH
        </text>
      </svg>

      <div className="hb-hero__inner">
        <div className="hb-hero__eyebrow">Grassroots Civic Tech</div>
        <h1 className="hb-hero__headline">
          Every civic app stops at <em>&ldquo;here&rsquo;s your rep.&rdquo;</em><br />
          We&rsquo;re making politicians actually accessible.
        </h1>
        <p className="hb-hero__body">
          CivicView gives every U.S. citizen a direct line to their representatives:
          track their votes, see their posts, ask them questions in polls, push back in comments,
          all scoped to the district they actually represent. Below is a transparent breakdown
          of what&rsquo;s built, what&rsquo;s in progress, and what specific dollar amounts unlock the rest.
          {' '}<strong>No equity, no ads, no investor carve-outs</strong>, just citizens funding citizen infrastructure.
        </p>

        <div className="hb-hero__cta-row">
          <CampaignCTA iconSize={16} />
          <a href="#money" className="hb-cta hb-cta--ghost">See where the money goes &rarr;</a>
        </div>

        <div className="hb-hero__assurance">
          <span>Costs + buffer to break-even</span>
          <span className="hb-hero__dot" />
          <span>Every line cited</span>
          <span className="hb-hero__dot" />
          <span>Operated by one person, for now</span>
        </div>
      </div>
    </section>
  );
}

// ─────────────────────────────────────────────────────────────────────
// PROGRESS METER
// Pre-launch: hatched bar, "$X to fully unlock" framing, "Pre launch"
// tile copy. Live: yellow fill, raised-amount, day countdown. The
// raised amount + backers + days-left wire to the backend when the
// crowdfund opens; today they're zero/placeholder.
// ─────────────────────────────────────────────────────────────────────
function ProgressMeter() {
  const goal = FUND_GOAL;
  const raised = CROWDFUND_LIVE ? 0 : 0;
  const pct = CROWDFUND_LIVE && goal > 0 ? Math.round((raised / goal) * 100) : 0;
  return (
    <section className={`hb-progress ${CROWDFUND_LIVE ? '' : 'hb-progress--prelaunch'}`} data-tutorial="helpbuild-meter">
      <div>
        <div className="hb-progress__nums">
          {CROWDFUND_LIVE ? (
            <>
              <span className="hb-progress__raised">{fmt$(raised)}</span>
              <span className="hb-progress__goal">
                raised of <strong>{fmt$(goal)}</strong> to fully unlock CivicView
              </span>
            </>
          ) : (
            <>
              <span className="hb-progress__raised hb-progress__raised--muted">{fmt$(goal)}</span>
              <span className="hb-progress__goal">
                to fully unlock CivicView: <strong>one-time costs, the first year of recurring costs, and the operating buffer</strong>
              </span>
            </>
          )}
        </div>
        <div className="hb-progress__subline">
          {CROWDFUND_LIVE
            ? <>Covers ID.me setup, federal trademark, DMCA agent, 12 months of Open States, hosting and domain, and the operating buffer. Surplus rolls into year&nbsp;2. The campaign&rsquo;s goal is {fmt$(CAMPAIGN_GOAL)}, the part that switches verification on; past that, stretch goals run to the full {fmt$(goal)}.</>
            : <>Bar fills in once the campaign opens. The Indiegogo campaign&rsquo;s goal is {fmt$(CAMPAIGN_GOAL)}, the part that switches verification on; past that, pledges go down this list to the full {fmt$(goal)}. The total below is itemized, sourced, and broken into <em>&ldquo;fund this line&rdquo;</em>&nbsp;buttons.</>}
        </div>
        <div className="hb-progress__bar">
          {CROWDFUND_LIVE && (
            <>
              <span
                className="hb-progress__pct"
                style={{ left: `${Math.min(Math.max(pct, 6), 94)}%` }}
              >
                {pct}%
              </span>
              <div className="hb-progress__fill" style={{ width: `${pct}%` }} />
            </>
          )}
        </div>
      </div>

      <div className="hb-progress__tiles">
        <div className="hb-tile">
          <span className="hb-tile__eye">Backers</span>
          {CROWDFUND_LIVE
            ? <span className="hb-tile__num">0</span>
            : <span className="hb-tile__num hb-tile__num--sm" style={{ color: 'var(--cl-text-muted)' }}>Not yet</span>}
          <span className="hb-tile__sub">
            {CROWDFUND_LIVE ? 'across the campaign' : 'opens with the campaign'}
          </span>
        </div>
        <div className="hb-tile">
          <span className="hb-tile__eye">Days remaining</span>
          {CROWDFUND_LIVE
            ? <span className="hb-tile__num">TBA</span>
            : <span className="hb-tile__num hb-tile__num--sm" style={{ color: 'var(--cl-text-muted)' }}>Pre&nbsp;launch</span>}
          <span className="hb-tile__sub">
            {CROWDFUND_LIVE
              ? 'until campaign close'
              : CROWDFUND_FOLLOWABLE
                ? 'launching January 2027; follow it on Indiegogo'
                : 'launching January 2027'}
          </span>
        </div>
        <div className="hb-tile">
          <span className="hb-tile__eye">Largest unlock pending</span>
          <span className="hb-tile__num hb-tile__num--sm">{LARGEST_PENDING}</span>
          <span className="hb-tile__sub">{LARGEST_PENDING_SUB}</span>
        </div>
      </div>
    </section>
  );
}

// ─────────────────────────────────────────────────────────────────────
// COLLAPSIBLE SECTION SHELL
// ─────────────────────────────────────────────────────────────────────
function Section({ eyebrow, title, count, sub, isOpen, onToggle, modifier = '', children }) {
  const headerId = `${title.replace(/\s+/g, '-').toLowerCase()}-header`;
  const panelId = `${title.replace(/\s+/g, '-').toLowerCase()}-panel`;
  return (
    <section
      id={modifier === 'hb-section--money' ? 'money' : undefined}
      className={`hb-section ${modifier} ${isOpen ? 'is-open' : ''}`}
    >
      <button
        type="button"
        id={headerId}
        aria-expanded={isOpen}
        aria-controls={panelId}
        className="hb-section__head"
        onClick={onToggle}
      >
        <div className="hb-section__head-text">
          <div className="hb-section__eyebrow">{eyebrow}</div>
          <div className="hb-section__title-row">
            <h2 className="hb-section__title">{title}</h2>
            {typeof count === 'number' && <span className="hb-section__count cl-num">{count}</span>}
          </div>
          {sub && <p className="hb-section__sub">{sub}</p>}
        </div>
        <span className="hb-section__chev" aria-hidden>
          <ChevronDownIcon size={18} />
        </span>
      </button>
      <div id={panelId} role="region" aria-labelledby={headerId} className="hb-section__body">
        {children}
      </div>
    </section>
  );
}

// ─────────────────────────────────────────────────────────────────────
// CHECKLIST (shipped + in-progress)
// ─────────────────────────────────────────────────────────────────────
function Checklist({ items, kind }) {
  const Icon = kind === 'shipped' ? CheckIcon : GearIcon;
  return (
    <ul className="hb-checklist">
      {items.map(([title, detail], i) => (
        <li key={i} className={`hb-check hb-check--${kind}`}>
          <span className="hb-check__icon"><Icon size={12} /></span>
          <div className="hb-check__body">
            <strong>{title}</strong>
            <div className="hb-check__detail">{detail}</div>
          </div>
        </li>
      ))}
    </ul>
  );
}

// ─────────────────────────────────────────────────────────────────────
// MONEY CLUSTER (one-time / recurring)
// ─────────────────────────────────────────────────────────────────────
function MoneyCluster({ title, sub, items, total }) {
  return (
    <div className="hb-money-cluster">
      <div className="hb-money-cluster__head">
        <div className="hb-money-cluster__title">
          {title}
          {sub && <span className="hb-money-cluster__title-sub">&middot; {sub}</span>}
        </div>
        <div className="hb-money-cluster__total">{total}</div>
      </div>
      {items.map((item, i) => (
        <article key={i} className="hb-money">
          <div className="hb-money__title">{item.title}</div>
          <div className="hb-money__cost">
            {item.cost}
            <span className="hb-money__cost-suffix">{item.costSuffix}</span>
          </div>
          <p className="hb-money__body">{item.body}</p>
          <div className="hb-money__footer">
            <div className="hb-money__source">
              <span className="hb-money__source-label">Source:</span>{item.source}
            </div>
            {CROWDFUND_LIVE ? (
              <a
                href={CROWDFUND_URL}
                target="_blank"
                rel="noopener noreferrer"
                className="hb-money__fund"
              >
                <HeartIcon size={12} />
                <span>Fund this line</span>
              </a>
            ) : (
              <span
                className="hb-money__fund hb-money__fund--pending"
                title="We'll route your donation here once the crowdfund opens"
              >
                Fund this line at launch
              </span>
            )}
          </div>
        </article>
      ))}
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────
// ROADMAP
// ─────────────────────────────────────────────────────────────────────
function Roadmap() {
  return (
    <div className="hb-roadmap">
      {ROADMAP.map((feat, i) => {
        const IconComp = ROADMAP_ICONS[feat.icon] || VideoIcon;
        return (
          <article key={i} className="hb-feature">
            <span className="hb-feature__tag">{feat.tag}</span>
            <div className="hb-feature__head">
              <span className="hb-feature__icon"><IconComp size={18} /></span>
              <div className="hb-feature__title">{feat.title}</div>
            </div>
            <p className="hb-feature__body">{feat.body}</p>
          </article>
        );
      })}
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────
// FOOTER + STICKY MOBILE CTA
// ─────────────────────────────────────────────────────────────────────
function Footer() {
  return (
    <div className="hb-footer">
      <CampaignCTA iconSize={16} light />
      <p className="hb-footer__caption">
        Questions or feedback? Use the Feedback tab in the navbar.
        We read every submission and either turn it into a fix, an
        update, or a new entry on the future-features list.
      </p>
    </div>
  );
}

// The one campaign button, used in the hero, the footer and the sticky
// mobile bar, so every place follows CROWDFUND_STAGE the same way.
// "Fund this line" stays live-only: a preview page can't take pledges.
function CampaignCTA({ iconSize = 16, light = false }) {
  if (CROWDFUND_LIVE) {
    return (
      <a href={CROWDFUND_URL} target="_blank" rel="noopener noreferrer" className="hb-cta hb-cta--primary">
        <HeartIcon size={iconSize} />
        <span>Back the crowdfund</span>
      </a>
    );
  }
  if (CROWDFUND_FOLLOWABLE) {
    return (
      <a href={CROWDFUND_URL} target="_blank" rel="noopener noreferrer" className="hb-cta hb-cta--primary">
        <HeartIcon size={iconSize} />
        <span>Follow the campaign on Indiegogo</span>
      </a>
    );
  }
  return (
    <span className={`hb-cta hb-cta--pending${light ? ' hb-cta--pending-light' : ''}`} aria-disabled="true">
      Crowdfund launching soon
    </span>
  );
}

function StickyMobileCTA() {
  return (
    <div className="hb-sticky-cta">
      <div className="hb-sticky-cta__inner">
        <CampaignCTA iconSize={14} light />
      </div>
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────
// GLYPHS: lifted from /Design Exports/civicview-help-build-this-page/
// project/help-build/Icons.jsx. Inlined here so the file is
// self-contained.
// ─────────────────────────────────────────────────────────────────────
function ArrowLeftIcon({ size = 14 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true" fill="none">
      <path d="M14 6 L8 12 L14 18" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
function ChevronDownIcon({ size = 18 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true" fill="none">
      <path d="M6 9l6 6 6-6" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
function CheckIcon({ size = 12 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true" fill="none">
      <path d="M5 12 l5 5 l9 -10" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
function GearIcon({ size = 12 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true" fill="none">
      <circle cx="12" cy="12" r="3.2" stroke="currentColor" strokeWidth="2" />
      <path d="M12 2.5 V5.5 M12 18.5 V21.5 M2.5 12 H5.5 M18.5 12 H21.5 M5.4 5.4 L7.5 7.5 M16.5 16.5 L18.6 18.6 M5.4 18.6 L7.5 16.5 M16.5 7.5 L18.6 5.4" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
    </svg>
  );
}
function HeartIcon({ size = 14 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true" fill="currentColor">
      <path d="M12 21s-7-4.5-9.5-9C.5 8 3 4 7 4c2 0 3.5 1 5 3 1.5-2 3-3 5-3 4 0 6.5 4 4.5 8C19 16.5 12 21 12 21Z" />
    </svg>
  );
}
function InfoIcon({ size = 16 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true" fill="none">
      <circle cx="12" cy="12" r="9" stroke="currentColor" strokeWidth="1.8" fill="rgba(255,186,8,0.18)" />
      <path d="M12 8 v.01 M12 11 v6" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
    </svg>
  );
}
function VideoIcon({ size = 18 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true" fill="none">
      <rect x="3" y="6" width="13" height="12" rx="2" stroke="currentColor" strokeWidth="1.8" fill="rgba(65,90,119,0.18)" />
      <path d="M16 10 L21 7 V17 L16 14 Z" fill="rgba(65,90,119,0.32)" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" />
    </svg>
  );
}
function LiveIcon({ size = 18 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true" fill="none">
      <circle cx="12" cy="12" r="3" fill="currentColor" />
      <path d="M7.5 7.5 a6 6 0 0 0 0 9 M16.5 7.5 a6 6 0 0 1 0 9" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" fill="none" />
      <path d="M4.5 4.5 a10 10 0 0 0 0 15 M19.5 4.5 a10 10 0 0 1 0 15" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" fill="none" opacity="0.55" />
    </svg>
  );
}
function DebateIcon({ size = 18 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true" fill="none">
      <path d="M3 5 H12 V13 H7 L4 16 V13 H3 Z" fill="rgba(65,90,119,0.22)" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" />
      <path d="M21 9 H12 V17 H17 L20 20 V17 H21 Z" fill="rgba(45,106,79,0.22)" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" />
    </svg>
  );
}
function NicknameIcon({ size = 18 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true" fill="none">
      <circle cx="12" cy="9" r="3.5" stroke="currentColor" strokeWidth="1.8" fill="rgba(45,106,79,0.18)" />
      <path d="M5 20c0-3 3-5.5 7-5.5s7 2.5 7 5.5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" fill="rgba(45,106,79,0.18)" />
      <circle cx="12" cy="9" r="1.4" fill="currentColor" />
    </svg>
  );
}

const ROADMAP_ICONS = {
  video: VideoIcon,
  live: LiveIcon,
  debate: DebateIcon,
  nickname: NicknameIcon,
};

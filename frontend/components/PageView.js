'use client';

// CivicView — Copyright (c) 2026 Jeffrey De La Nuez. All rights reserved.
// Proprietary and confidential. See LICENSE at the repository root.

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { fetchPage, fetchPagePosts } from '../lib/pagesApi';
// Page-level tracking (2026-07-25): pages were only trackable through
// their registry profiles (congress lists / candidate rosters), which
// left page-only accounts — the internal test rep + test candidate,
// and any future page without a registry entry — with no way to be
// followed at all. The header Track button below closes that gap for
// every page, registry-backed or not. Key = officialKey(member) with
// the page's official_id, which matches how registry tracking keys
// real officials (bioguide-first falls through to id).
import {
  isOfficialTracked,
  toggleOfficial,
  useTrackedOfficials,
} from '../lib/trackedOfficials';
import useScrollRestoration from '../lib/useScrollRestoration';
import { useAuth } from '../lib/auth';
import { useCandidateAuth } from '../lib/candidateAuth';
import { getVoterToken } from '../lib/voterToken';
import { readDeepHash } from '../lib/deepLinks';
import PostCard from './PostCard';
import PostComposer from './PostComposer';
import LifecycleBanner from './LifecycleBanner';
import FormerAccountPanel from './FormerAccountPanel';
import RepEventComposer from './RepEventComposer';
import OwnerScopeFilter from './OwnerScopeFilter';
import ViewerScopeFilter from './ViewerScopeFilter';
import Dashboard from './Dashboard';
import CitizenPollsSection from './CitizenPollsSection';
import Navbar from './Navbar';
import PhotoCredit from './PhotoCredit';
import TwoFactorSection from './TwoFactorSection';
import { Skeleton, EmptyState, ErrorState, Newspaper } from './ui';
import { useIsCompact } from '@/lib/useViewport';

/**
 * Derive the page-context kind (rep vs candidate) from the official_id
 * URL slug. Candidate IDs in our registry use `fl-cand-…` or `…-candidate`
 * suffixes; everything else is a rep page. Used to drive which
 * contextual login button shows in the navbar (navy 'Rep Login' on
 * rep pages, purple 'Candidate Login' on candidate pages).
 */
function inferPageKind(officialId) {
  if (!officialId) return 'rep';
  // The two patterns currently in use:
  //   • State + cand prefix:   fl-cand-byron-donalds, fl-cand-test-…
  //   • Test/internal suffix:  test-civicview-internal-candidate
  // A future change to the registry naming conventions can override
  // this via the parent passing `pageKind` explicitly.
  if (/(^|-)cand(idate)?(-|$)/i.test(officialId)) return 'candidate';
  return 'rep';
}

/**
 * Full-viewport page view for a single rep or candidate.
 *
 * Layout (covers everything below the Navbar):
 *   ┌───────────────────────────────────────────┐
 *   │  ←  Back    Byron Donalds  [Rep login]    │   ← header strip
 *   ├───────────────────────────────────────────┤
 *   │  Page header: avatar • name • role •       │
 *   │  Claim status / "This page is unclaimed"   │
 *   │                                            │
 *   │  [Composer — owner only]                   │
 *   │                                            │
 *   │  Posts feed (newest first)                 │
 *   │  Upcoming Events (rep-created) — side col  │
 *   └───────────────────────────────────────────┘
 *
 * Props:
 *   officialId — the target page id
 *   displayName — string; shown in header while the payload loads
 *   role        — string; optional
 *   photoUrl    — string; optional
 *   onClose()   — user pressed Back / ×
 *   onRequestLogin() — user clicked "Rep login" (opens modal)
 *   onRequestClaim() — user clicked "Claim this page" (unclaimed flow)
 *   onRequestCitizenWaitlist() — comment CTA (citizen waitlist modal)
 *   me          — { id, official_id, display_name, role } | null (from auth hook)
 *   onLogout()  — user clicked sign-out in the header strip
 */
export default function PageView({
  officialId,
  displayName,
  role,
  photoUrl,
  onClose,
  onRequestLogin,
  onRequestClaim,
  onRequestCitizenWaitlist,
  me,
  onLogout,
  // Phase 1.5 — citizen-auth. When non-null, the current citizen can
  // like, dislike, comment, and vote in polls. When null, any
  // engagement action routes to onCitizenLoginRequired().
  citizen,
  onCitizenLoginRequired,
  // Compact-navbar wires (citizen-poll feature, Phase 2). Forwarded
  // to the slim Navbar shown at the top of the PageView overlay so
  // a user looking at a rep page can sign in / out, jump to their
  // dashboard, open their tracked list, or hit Subscribe without
  // having to back out of the page first. All optional — if a
  // handler is missing the corresponding button is inert (or just
  // doesn't render).
  onCitizenLogout,
  onCitizenDashboard,
  onOpenTracked,
  onSubscribe,
  // Help-build + Feedback overlays — same progressive-rollout pattern;
  // forwarded to the embedded Navbar's hamburger so a user reading a
  // rep page can hit "Help build this" or "Feedback" without backing
  // out first. Both optional — if not wired, the items don't render.
  onOpenHelpBuild,
  onOpenFeedback,
  // Unified navbar identity slot (Task #70) — pass the candidate
  // session through so IdentitySwitcher can render its row alongside
  // the citizen + rep entries. The rep `me` already flows through;
  // candidate is new. Logout + open-dashboard handlers forwarded
  // from the parent.
  candidate,
  onCandidateLogout,
  onOpenRepDashboard,
  onOpenCandidateDashboard,
  // Page-contextual login buttons — wired from the parent. The navbar
  // renders only the one matching the current page type (rep on a
  // rep page, candidate on a candidate page). On a candidate page
  // the existing `onRequestLogin` (rep login) is still used by the
  // unclaimed-page CTA in the page body, so we keep that wire too.
  onRequestCandidateLogin,
  // Override the default 'feed' active tab — used when the parent
  // opens the page in response to a dashboard click (e.g. user
  // selected their rep identity from the navbar's IdentitySwitcher).
  initialActiveView,
  // Optional override — when the parent already knows whether this
  // is a rep or candidate page, pass it. Falls back to the
  // inferPageKind() heuristic on the official_id otherwise.
  pageKind: pageKindOverride,
}) {
  const [payload, setPayload] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const reqIdRef = useRef(0);
  // Set when a later page of posts failed to load (see loadMorePosts).
  const [postsLoadError, setPostsLoadError] = useState(false);
  // Infinite-scroll state for the page's post feed. The advancing
  // keyset cursor + has_more live in `payload` (posts_next_cursor /
  // posts_has_more), seeded by the page payload and updated as more
  // pages are appended — same pattern as the in-place patch helpers.
  const [loadingMorePosts, setLoadingMorePosts] = useState(false);
  // Callback ref (state, not useRef) so the observer effect re-runs
  // when the sentinel mounts after the payload arrives.
  const [postsSentinelEl, setPostsSentinelEl] = useState(null);
  // Two scope states — only one is visible at a time depending on who's
  // looking. `ownerScope` drives the OwnerScopeFilter and affects
  // polls + reactions + comment_count (the engagement filter is
  // owner-only server-side). `viewerScope` drives the ViewerScopeFilter
  // shown to everyone else, and affects polls only. We send at most one
  // to the backend per request; see `effectiveScope` below.
  const [ownerScope, setOwnerScope] = useState(null);
  const [viewerScope, setViewerScope] = useState(null);
  // Top-level view tab for the page main column. Three states:
  //   'feed'      — composer (owner) + posts + citizen polls (default)
  //   'events'    — upcoming events list + RepEventComposer (owner)
  //   'dashboard' — engagement rollup (owner-only — citizens can't pick it)
  // Feed/Events are visible to everyone; Dashboard is gated to the
  // page owner in the tab strip render. 'feed' stays the default so
  // citizens and unclaimed pages keep their current first impression.
  const [activeView, setActiveView] = useState(initialActiveView || 'feed');
  const [wantModeration, setWantModeration] = useState(false);
  // When the owner clicks a post in the dashboard, we flip back to
  // the feed and tag the post id so PostCard highlighting can pulse
  // it into view. Cleared after highlight consumed.
  const [highlightPostId, setHighlightPostId] = useState(null);
  const [highlightPollId, setHighlightPollId] = useState(null);
  // The conversation a tapped notification is about (2026-12-28), from
  // '#post-9-c34' or '#poll-4-c7': its card opens its comments there.
  const [deepFocus, setDeepFocus] = useState(null);
  const feedScrollRef = useRef(null);
  // Restore the rep/candidate page scroll on native-WebView Back (no
  // bfcache). Keyed per official so different pages don't collide.
  useScrollRestoration(feedScrollRef, 'pageview-' + (officialId || ''));
  // Compact viewports (mobile + tablet) drop the right-side Upcoming
  // Events sticky sidebar to a single inline section after the main
  // column. The sticky sidebar overlapped the main content on narrow
  // viewports because the 300px reserved column was wider than the
  // remaining horizontal room.
  const isCompact = useIsCompact();
  // Scroll-driven collapse for the OwnerScopeFilter / ViewerScopeFilter
  // so the "POLL VIEW" / "FILTER constituent feedback" copy hides once
  // the user has started reading the feed. The chip row stays visible.
  const [scopeFilterCollapsed, setScopeFilterCollapsed] = useState(false);

  // Pick which scope to send with the page fetch. `is_owner` isn't
  // known here (it comes back in the payload), so we optimistically
  // prefer ownerScope when set — if the caller turns out not to be
  // the owner the backend just ignores engagement-scope filtering and
  // still applies the scope to polls, which is the correct viewer
  // behavior anyway. In practice only the relevant filter is rendered
  // at any one time, so only one of these is non-null.
  const effectiveScope = ownerScope || viewerScope || null;

  const loadPage = useCallback(async () => {
    if (!officialId) return;
    const rid = ++reqIdRef.current;
    setLoading(true);
    setError(null);
    setPostsLoadError(false);
    const { data, error: err } = await fetchPage(officialId, {
      voterToken: getVoterToken(),
      scope: effectiveScope || undefined,
    });
    if (rid !== reqIdRef.current) return; // stale
    setLoading(false);
    if (err) {
      setError(err);
      setPayload(null);
      return;
    }
    setPayload(data);
  }, [officialId, effectiveScope]);

  // Append the next page of posts (infinite scroll). Keyset cursor +
  // has_more come from the payload; we fold the new page back into
  // payload.posts and advance the cursor so the next scroll continues.
  //
  // A failed page stops the sentinel from loading on its own (audit B8):
  // the observer is rebuilt whenever this callback changes and reports
  // the still-visible sentinel at once, so an API error used to loop
  // forever. The retry button passes { retry: true }.
  const loadMorePosts = useCallback(async ({ retry = false } = {}) => {
    if (loadingMorePosts || loading) return;
    if (postsLoadError && !retry) return;
    if (!officialId || !payload?.posts_has_more || !payload?.posts_next_cursor) return;
    const rid = reqIdRef.current;
    const cursorUsed = payload.posts_next_cursor;
    setLoadingMorePosts(true);
    const { data, error: err } = await fetchPagePosts(officialId, {
      cursor: payload.posts_next_cursor,
      voterToken: getVoterToken(),
      scope: effectiveScope || undefined,
    });
    // The page reloaded (another official, scope, or sign-in) while
    // this page of posts was in flight; it belongs to the old list.
    if (rid !== reqIdRef.current) {
      setLoadingMorePosts(false);
      return;
    }
    setLoadingMorePosts(false);
    if (err || !data) {
      setPostsLoadError(true);
      return;
    }
    setPostsLoadError(false);
    // Append only onto the list this page continues; if the payload was
    // replaced meanwhile, its cursor no longer matches and we drop it.
    setPayload((p) => (p && p.posts_next_cursor === cursorUsed ? {
      ...p,
      posts: [...p.posts, ...(data.items || [])],
      posts_next_cursor: data.next_cursor || null,
      posts_has_more: !!data.has_more,
    } : p));
  }, [loadingMorePosts, loading, postsLoadError, officialId, payload, effectiveScope]);

  // Sentinel observer — fetch the next page when the bottom marker
  // scrolls within 600px of the viewport.
  useEffect(() => {
    const el = postsSentinelEl;
    if (!el) return undefined;
    const io = new IntersectionObserver(
      (entries) => { if (entries[0]?.isIntersecting) loadMorePosts(); },
      { rootMargin: '600px' },
    );
    io.observe(el);
    return () => io.disconnect();
  }, [loadMorePosts, postsSentinelEl]);

  // Deep-link target — a '#post-<id>' hash on the URL (set by the
  // bell-notification click and by a push-notification tap via
  // initPushTapNavigation) feeds the same highlight machinery the
  // owner dashboard uses, so notification taps land ON the post
  // instead of merely near the page (2026-07-25).
  // A new '#post-' hash on the page that is already open (a bell click
  // for another post on the same page, 2026-10-16) fires hashchange
  // without a reload, so listen for it too.
  useEffect(() => {
    if (typeof window === 'undefined') return undefined;
    const readHash = () => {
      try {
        // A post, or a citizen poll (2026-10-17): a reply on it, or
        // its results.
        const target = readDeepHash(window.location.hash);
        if (target) {
          setActiveView('feed');
          if (target.surface === 'post') setHighlightPostId(target.id);
          else setHighlightPollId(target.id);
          setDeepFocus(target.commentId ? { ...target, at: Date.now() } : null);
        }
        // The owner's hidden content (2026-10-26): the bell's "was
        // hidden" notice opens the Dashboard, where the list is. Held
        // until ownership is known; see the effect after isOwner.
        if (window.location.hash === '#moderation') setWantModeration(true);
      } catch { /* malformed hash: ignore */ }
    };
    readHash();
    window.addEventListener('hashchange', readHash);
    return () => window.removeEventListener('hashchange', readHash);
  }, [officialId]);

  // Jump-to-post effect — triggered by the dashboard when the owner
  // clicks a top-engaged post, and by the URL-hash deep link above.
  // The dashboard path finds the element immediately (feed already
  // rendered); the deep-link path may fire before the feed fetch has
  // mounted the article, so retry briefly (bounded) instead of the
  // old single 80ms attempt. The pulse uses the same soft highlight
  // PostCard's return-to-list uses.
  useEffect(() => {
    if (!highlightPostId || activeView !== 'feed') return undefined;
    let timer = null;
    let attempts = 0;
    const tryScroll = () => {
      const el = typeof document !== 'undefined'
        ? document.getElementById(`post-${highlightPostId}`)
        : null;
      if (el) {
        try { el.scrollIntoView({ behavior: 'smooth', block: 'center' }); } catch {}
        el.style.boxShadow = '0 0 0 3px rgba(255, 196, 64, 0.55)';
        setTimeout(() => { el.style.boxShadow = ''; }, 1500);
        setHighlightPostId(null);
        return;
      }
      attempts += 1;
      if (attempts < 12) {           // ~3.6s of patience for the feed fetch
        timer = setTimeout(tryScroll, 300);
      } else {
        setHighlightPostId(null);    // post not on this page/window — give up quietly
      }
    };
    timer = setTimeout(tryScroll, 80);
    return () => clearTimeout(timer);
  }, [highlightPostId, activeView]);

  // The same for a citizen poll card ('#poll-<id>', 2026-10-17). The
  // citizen polls load after the posts, so it waits a little longer.
  useEffect(() => {
    if (!highlightPollId || activeView !== 'feed') return undefined;
    let timer = null;
    let attempts = 0;
    const tryScroll = () => {
      const el = typeof document !== 'undefined'
        ? document.getElementById(`poll-${highlightPollId}`)
        : null;
      if (el) {
        try { el.scrollIntoView({ behavior: 'smooth', block: 'center' }); } catch {}
        el.style.boxShadow = '0 0 0 3px rgba(255, 196, 64, 0.55)';
        setTimeout(() => { el.style.boxShadow = ''; }, 1500);
        setHighlightPollId(null);
        return;
      }
      attempts += 1;
      if (attempts < 20) timer = setTimeout(tryScroll, 300);
      else setHighlightPollId(null);
    };
    timer = setTimeout(tryScroll, 120);
    return () => clearTimeout(timer);
  }, [highlightPollId, activeView]);

  // Re-fetch whenever the page id OR the signed-in rep id OR the
  // signed-in citizen id changes. `is_owner` + reaction summary (my
  // reaction) + poll voter_choice_id are all computed server-side from
  // session cookies; without these deps the payload would stay stale
  // after a mid-flow sign-in and the composer / "your vote" / "your
  // like" badges would all be wrong.
  useEffect(() => {
    loadPage();
  }, [loadPage, me?.id, citizen?.id, candidate?.id]);

  // ── Optimistic mutations keep the feed snappy ─────────────────────
  const handlePostCreated = useCallback((post) => {
    setPayload((p) => (p ? { ...p, posts: [post, ...p.posts] } : p));
  }, []);

  const handlePostDeleted = useCallback((postId) => {
    setPayload((p) => (p ? { ...p, posts: p.posts.filter((x) => x.id !== postId) } : p));
  }, []);

  const handlePollUpdated = useCallback((postId, updatedPoll) => {
    setPayload((p) => {
      if (!p) return p;
      return {
        ...p,
        posts: p.posts.map((x) => (x.id === postId ? { ...x, poll: updatedPoll } : x)),
      };
    });
  }, []);

  const handleEventCreated = useCallback((evt) => {
    setPayload((p) => {
      if (!p) return p;
      // Keep the sidebar list sorted by start_at ascending so the nearest
      // event floats to the top regardless of creation order.
      const next = [...(p.upcoming_events || []), evt].sort((a, b) => {
        const ta = a?.start_at ? new Date(a.start_at).getTime() : 0;
        const tb = b?.start_at ? new Date(b.start_at).getTime() : 0;
        return ta - tb;
      });
      return { ...p, upcoming_events: next };
    });
  }, []);

  const handleEventDeleted = useCallback((eventId) => {
    setPayload((p) => (
      p ? { ...p, upcoming_events: (p.upcoming_events || []).filter((x) => x.id !== eventId) } : p
    ));
  }, []);

  // Reaction summary comes back from POST /reactions — merge it into the
  // matching post so the counts + "my reaction" badge refresh without a
  // full page reload.
  const handleReactionChanged = useCallback((postId, summary) => {
    setPayload((p) => {
      if (!p) return p;
      return {
        ...p,
        posts: p.posts.map((x) => (x.id === postId ? { ...x, reactions: summary } : x)),
      };
    });
  }, []);

  // Lightweight comment_count bookkeeping so the "(N)" label on the
  // Comments toggle stays in sync without re-fetching the whole list.
  const handleCommentCountChanged = useCallback((postId, delta) => {
    setPayload((p) => {
      if (!p) return p;
      return {
        ...p,
        posts: p.posts.map((x) => (
          x.id === postId
            ? { ...x, comment_count: Math.max(0, (x.comment_count || 0) + delta) }
            : x
        )),
      };
    });
  }, []);

  // ── Derived ───────────────────────────────────────────────────────
  // Defensive owner gate: the backend reports is_owner=true whenever
  // the rep OR candidate session validates against the page owner,
  // BUT if the browser carries a stale token from a previous session
  // the backend can still report is_owner=true and the UI would
  // surface owner-only affordances (post composer, Dashboard tab,
  // comment Delete) to someone the user-facing app doesn't consider
  // signed-in. We double-check against useAuth + useCandidateAuth so
  // the UI gates strictly on the active client-side session.
  //
  // Phase 4a fix: the original gate was rep-only, which broke the
  // Dashboard tab on the candidate page — even with the backend
  // correctly reporting is_owner=true via the candidate path, the
  // frontend would force isOwner=false because repMe was null.
  // Either matching identity is now sufficient; the explicit slug
  // match still keeps stale-token sessions from leaking owner
  // affordances onto a page they don't own.
  const { me: repMe } = useAuth();
  const { candidate: candidateMe } = useCandidateAuth();
  const repOwnerMatch  = !!repMe && repMe.official_id === officialId;
  const candOwnerMatch = !!candidateMe && candidateMe.candidate_id === officialId;
  const isOwner = (!!payload?.is_owner && (repOwnerMatch || candOwnerMatch))
    // Belt-and-suspenders: even if the backend's is_owner is false
    // (e.g. seed-drift edge cases where the DB row's candidate_id
    // hasn't been re-pointed yet), trust the client-side session
    // match so the owner can still reach their Dashboard tab.
    || repOwnerMatch
    || candOwnerMatch;

  // #moderation (2026-10-26): switch to the Dashboard once we know this
  // viewer owns the page. Anyone else stays on the feed.
  useEffect(() => {
    if (wantModeration && isOwner) {
      setWantModeration(false);
      setActiveView('dashboard');
    }
  }, [wantModeration, isOwner]);
  const claimed = !!payload?.claimed;
  const ownerName = payload?.owner?.display_name || displayName || 'This official';
  // Former officials and candidates (2026-10-15): the page's stage,
  // title and what still works, from services/page_lifecycle.py.
  const lifecycle = payload?.lifecycle || null;
  const isFormer = !!lifecycle?.former;
  const ownerRole = (lifecycle?.title && lifecycle.stage !== 'active')
    ? lifecycle.title
    : (payload?.owner?.role || role || '');
  const initials = useMemo(() => (
    (ownerName || '').split(' ').map((w) => w[0]).filter(Boolean).slice(0, 2).join('')
  ), [ownerName]);

  // Header Track button (2026-07-25). Member object mirrors what the
  // registry surfaces pass to trackOfficial, keyed by this page's
  // official_id — for registry-backed rep pages the id IS the
  // (lowercased) bioguide, so this stays the same tracked entry as
  // tracking them from the congress list. useTrackedOfficials
  // subscribes this component to store changes so the button flips
  // between Track/Tracking wherever the change originates.
  useTrackedOfficials();
  const pageKindForTrack = pageKindOverride || inferPageKind(officialId);
  const trackMember = useMemo(() => ({
    id: officialId,
    bioguide_id: null,
    name: ownerName,
    title: ownerRole,
    role: ownerRole,
    role_type: pageKindForTrack === 'candidate' ? 'candidate' : 'rep',
    photoUrl: photoUrl || null,
  }), [officialId, ownerName, ownerRole, pageKindForTrack, photoUrl]);
  const pageTracked = isOfficialTracked(trackMember);

  const events = payload?.upcoming_events || [];
  const posts = payload?.posts || [];
  // Scopes the composer's "Default visibility" chips offer. The page
  // payload already carries them (allowed_engagement_scopes, derived
  // server-side from the owner's state / district / city), so read
  // them from there. This used to read the newest poll's
  // allowed_scopes instead, which left a page with no polls yet on
  // Country only, the exact moment an owner is choosing a scope for
  // the first time. The newest-poll value stays as a fallback for an
  // older backend response, and the backend clamps on save anyway.
  const composerAllowedScopes = useMemo(() => {
    const fromPayload = payload?.allowed_engagement_scopes;
    if (Array.isArray(fromPayload) && fromPayload.length) return fromPayload;
    const fromPost = posts.find((p) => p?.poll?.allowed_scopes?.length)?.poll?.allowed_scopes;
    if (fromPost && fromPost.length) return fromPost;
    return ['country'];
  }, [payload, posts]);

  // Prevent background scroll while the overlay is up
  useEffect(() => {
    if (typeof document === 'undefined') return;
    const prev = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => { document.body.style.overflow = prev; };
  }, []);

  // The owner's Your view rail, shown on the Feed and Dashboard tabs.
  const ownerScopeRail = (
    <OwnerScopeFilter
      scopes={payload?.allowed_engagement_scopes || []}
      labels={payload?.engagement_scope_labels || {}}
      value={ownerScope || 'country'}
      onChange={(next) => setOwnerScope(next === 'country' ? null : next)}
      collapsed={scopeFilterCollapsed}
    />
  );

  return (
    <div
      role="dialog"
      aria-label={`Page for ${ownerName}`}
      style={{
        position: 'fixed',
        top: 0, left: 0, right: 0, bottom: 0,
        zIndex: 1200,
        background: 'var(--cl-bg)',
        display: 'flex', flexDirection: 'column',
        overflow: 'hidden',
      }}
    >
      {/* Compact app navbar — same chrome as the home page minus
          the rep search and the Committees button (the user has
          already drilled into a specific rep, so global rep search
          + browse-by-committee aren't useful here). Citizen identity,
          Subscribe, My Tracked stay reachable so a citizen can sign
          in / out without backing out of the page first. The logo
          click also calls onClose so it doubles as a "go home"
          escape hatch. */}
      <div style={{ flex: '0 0 auto' }}>
        <Navbar
          compact
          citizen={citizen}
          onCitizenLogin={onCitizenLoginRequired}
          onCitizenLogout={onCitizenLogout}
          onCitizenDashboard={onCitizenDashboard}
          /* Rep + candidate identities now flow through the unified
             IdentitySwitcher inside the navbar (Task #70). The
             below-navbar rep-identity pill row has been removed; its
             Back button + centered page name stay below. */
          rep={me}
          onRepLogout={onLogout}
          onOpenRepDashboard={onOpenRepDashboard}
          candidate={candidate}
          onCandidateLogout={onCandidateLogout}
          onOpenCandidateDashboard={onOpenCandidateDashboard}
          /* Page context — drives whether 'Rep Login' or 'Candidate
             Login' shows in the navbar. Inferred from the official_id
             slug when not explicitly overridden by the parent. */
          pageContext={{
            kind: pageKindOverride || inferPageKind(officialId),
            label: ownerName,
          }}
          onRepLogin={onRequestLogin}
          onCandidateLogin={onRequestCandidateLogin}
          onOpenTracked={onOpenTracked}
          onSubscribe={onSubscribe}
          onOpenHelpBuild={onOpenHelpBuild}
          onOpenFeedback={onOpenFeedback}
          onHome={onClose}
        />
      </div>

      {/* Page-level top bar — back to map, current rep name, Rep login. */}
      <div
        style={{
          flex: '0 0 auto',
          display: 'flex', alignItems: 'center', justifyContent: 'space-between',
          gap: '10px', padding: '10px 18px',
          background: 'white',
          borderBottom: '1px solid var(--cl-border)',
        }}
      >
        <button
          type="button"
          onClick={onClose}
          style={{
            display: 'inline-flex', alignItems: 'center', gap: '6px',
            padding: '6px 10px', borderRadius: '8px',
            border: '1px solid var(--cl-border)', background: 'white',
            color: 'var(--cl-text)', fontSize: '0.85rem', cursor: 'pointer',
          }}
        >
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <polyline points="15 18 9 12 15 6" />
          </svg>
          Back
        </button>
        <div
          style={{
            fontSize: '0.9rem', fontWeight: 700, color: 'var(--cl-text)',
            textAlign: 'center', flex: 1, minWidth: 0,
            whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
          }}
        >
          {ownerName}
        </div>
        {/* Identity slot (signed-in name + sign-out, or the page-typed
            login button) now lives in the navbar — see IdentitySwitcher
            and the contextual Rep / Candidate Login buttons above. This
            div is kept as an empty right spacer so the centered page
            name stays centered between the Back button and the right
            edge of the below-navbar strip. */}
        <div style={{ display: 'flex', gap: '8px', alignItems: 'center', minWidth: 80 }} />
      </div>

      {/* Content */}
      <div
        ref={feedScrollRef}
        onScroll={(e) => {
          // Collapse the scope filter once the user has scrolled past
          // 60px in the feed. Restores when scrolled back near the
          // top. Single listener, no rAF — this runs cheap (couple
          // setState calls per tick) and React batches the no-op
          // updates when the threshold isn't crossed.
          const top = e.currentTarget.scrollTop;
          setScopeFilterCollapsed(top > 60);
        }}
        style={{
          flex: '1 1 auto', overflowY: 'auto',
          padding: '24px 18px',
        }}
      >
        <div
          style={{
            maxWidth: '980px', margin: '0 auto',
            // Compact viewports stack to a single column - the 300px
            // sidebar was overlapping the main column when there
            // wasn't horizontal room for both. The events block
            // renders inline at the bottom of the main column on
            // compact (see "Events inline" further below) instead of
            // as a sticky sidebar.
            display: 'grid',
            gridTemplateColumns: isCompact ? '1fr' : 'minmax(0, 1fr) 300px',
            gap: '24px',
          }}
        >
          {/* Main column */}
          <main style={{ minWidth: 0 }}>
            {/* Owner header card.
                Compact viewports stack vertically: the photo+name+role
                row sits on top, then the 'Claim this page' button
                spans full width below. On desktop the Claim button
                stays inline to the right of the info column so the
                hero stays a single row at comfortable widths.

                Without this restructure on mobile, the Claim button
                stole horizontal space from the name column and
                squeezed long titles like 'Byron Donalds' down to
                'Byron …'. */}
            <div
              style={{
                display: 'flex',
                flexDirection: isCompact ? 'column' : 'row',
                alignItems: isCompact ? 'stretch' : 'center',
                gap: '14px',
                padding: '18px',
                background: 'white',
                border: '1px solid var(--cl-border)',
                borderRadius: '14px',
                marginBottom: '16px',
              }}
            >
              <div style={{
                display: 'flex', alignItems: 'center', gap: '14px',
                minWidth: 0, flex: isCompact ? '0 0 auto' : 1,
              }}>
              {photoUrl ? (
                <img
                  src={photoUrl}
                  alt={ownerName}
                  style={{
                    width: '72px', height: '72px', borderRadius: '50%',
                    objectFit: 'cover', border: '2px solid var(--cl-border)',
                    flexShrink: 0, background: 'var(--cl-bg)',
                  }}
                />
              ) : (
                <div
                  aria-hidden="true"
                  style={{
                    width: '72px', height: '72px', borderRadius: '50%',
                    background: 'var(--cl-bg)',
                    display: 'flex', alignItems: 'center', justifyContent: 'center',
                    fontSize: '1.6rem', fontWeight: 700, color: 'var(--cl-accent)',
                    border: '2px solid var(--cl-border)', flexShrink: 0,
                  }}
                >
                  {initials || '•'}
                </div>
              )}
              <div style={{ flex: 1, minWidth: 0 }}>
                <div
                  style={{
                    fontSize: '1.25rem', fontWeight: 700, color: 'var(--cl-text)',
                    whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
                  }}
                >
                  {ownerName}
                </div>
                {ownerRole && (
                  <div style={{ fontSize: '0.85rem', color: 'var(--cl-text-light)', marginTop: '2px' }}>
                    {ownerRole}
                  </div>
                )}
                <div
                  data-tutorial="page-claim-status"
                  data-tour-busy={loading ? '1' : undefined}
                  style={{
                    fontSize: '0.72rem', marginTop: '6px',
                    color: claimed ? '#27ae60' : 'var(--cl-text-light)',
                    display: 'inline-flex', alignItems: 'center', gap: '6px',
                  }}
                >
                  {claimed ? (
                    <>
                      <span aria-hidden="true">●</span> Claimed page — posts are from {ownerName}
                    </>
                  ) : (
                    <>
                      <span aria-hidden="true">○</span> This page isn&rsquo;t claimed yet
                    </>
                  )}
                </div>
                {photoUrl && (
                  <PhotoCredit url={photoUrl} style={{ margin: '4px 0 0', maxWidth: 'none' }} />
                )}
              </div>
              </div>{/* /photo + info row */}
              {/* Track this page (2026-07-25) — every page is followable
                  from its own header, including page-only accounts with
                  no registry profile (the internal test rep/candidate
                  were previously unfollowable anywhere). Hidden for the
                  page owner: following yourself is noise. */}
              {/* No new tracking once someone leaves office or a campaign
                  ends; people already tracking can still stop. */}
              {!isOwner && (pageTracked || !lifecycle || lifecycle.accepts_tracking !== false) && (
                <button
                  type="button"
                  onClick={() => toggleOfficial(trackMember)}
                  aria-pressed={pageTracked}
                  style={{
                    padding: '8px 14px', borderRadius: '8px',
                    border: '1px solid var(--cl-accent)',
                    background: pageTracked ? 'var(--cl-accent-soft, #e6f4ea)' : 'white',
                    color: 'var(--cl-accent)',
                    fontSize: '0.82rem', fontWeight: 700, cursor: 'pointer',
                    width: isCompact ? '100%' : 'auto',
                    flexShrink: 0,
                  }}
                >
                  {pageTracked ? '✓ Tracking' : '+ Track'}
                </button>
              )}
              {!claimed && !isFormer && (
                <button
                  type="button"
                  onClick={onRequestClaim}
                  style={{
                    padding: '8px 14px', borderRadius: '8px',
                    border: '1px solid var(--cl-accent)', background: 'var(--cl-accent)',
                    color: 'white', fontSize: '0.82rem', fontWeight: 700, cursor: 'pointer',
                    /* Full-width below the info row on mobile; auto
                       width inline to the right of the info row on
                       desktop (default flex-item sizing). */
                    width: isCompact ? '100%' : 'auto',
                    flexShrink: 0,
                  }}
                >
                  Claim this page
                </button>
              )}
              {/* Delete account link — Task #81. Renders only when the
                  signed-in user owns this page (isOwner) so non-owners
                  never see a destructive control attached to a page
                  that isn't theirs. Positioned bottom-right of the
                  hero per design feedback; same subtle dotted-
                  underline treatment as the citizen dashboard link.
                  Routes to /account/delete which handles the full
                  warning + email-confirmation flow for whichever
                  identity (rep or candidate) is acting. */}
              {claimed && isOwner && (
                <a
                  href="/account/delete"
                  style={{
                    fontSize: '0.72rem',
                    color: '#a3261c',
                    textDecoration: 'underline',
                    textDecorationStyle: 'dotted',
                    textUnderlineOffset: '3px',
                    fontWeight: 600,
                    alignSelf: isCompact ? 'flex-end' : 'flex-end',
                    marginTop: isCompact ? -4 : 'auto',
                    marginLeft: isCompact ? 'auto' : 'auto',
                    whiteSpace: 'nowrap',
                  }}
                >
                  Delete account
                </a>
              )}
            </div>

            {/* Contact-us line for real reps. Visible on every
                unclaimed page so a rep / staffer / comms director
                who lands on their own page has a direct path to
                claim it manually while the automated verified-rep
                flow is still pre-launch. Hidden once the page is
                claimed (the rep is already onboard). */}
            <LifecycleBanner lifecycle={lifecycle} isOwner={isOwner} />
            {!claimed && !isFormer && (
              <div
                style={{
                  marginTop: 10,
                  marginBottom: 6,
                  padding: '8px 12px',
                  background: 'var(--cl-bg-soft)',
                  border: '1px solid var(--cl-border)',
                  borderRadius: 'var(--cl-radius-md)',
                  fontSize: '0.78rem',
                  lineHeight: 1.5,
                  color: 'var(--cl-text-light)',
                }}
              >
                Are you{' '}
                <strong style={{ color: 'var(--cl-text)' }}>
                  {ownerName}
                </strong>{' '}
                (or working with their office)? Email{' '}
                <a
                  href={`mailto:civicview@civicview.app?subject=Claim%20${encodeURIComponent(
                    ownerName,
                  )}'s%20CivicView%20page`}
                  style={{
                    color: 'var(--cl-accent)',
                    fontWeight: 700,
                    textDecoration: 'none',
                  }}
                >
                  civicview@civicview.app
                </a>{' '}
                to claim this page until automated verified-rep
                sign-in ships.
              </div>
            )}

            {/* Page view selector — always rendered for everyone.
                Feed and Events are visible to all visitors; Dashboard
                is appended only for the page owner (engagement rollup
                across all posts). Moving Events into the tab strip
                meant the events section no longer sits below an
                ever-growing post list on mobile — selecting Events
                swaps the main column to the events list instead. */}
            <div
              style={{
                display: 'flex', gap: '6px', marginBottom: '10px',
                padding: '4px',
                background: 'white', border: '1px solid var(--cl-border)',
                borderRadius: '999px',
                width: 'fit-content',
              }}
              role="tablist"
              aria-label="Page view"
              data-tutorial="page-tabs"
              data-tour-busy={loading ? '1' : undefined}
            >
              {[
                { key: 'feed',   label: 'Feed' },
                { key: 'events', label: 'Events' },
                ...(isOwner ? [{ key: 'dashboard', label: 'Dashboard' }] : []),
              ].map(({ key, label }) => {
                const active = activeView === key;
                return (
                  <button
                    key={key}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    onClick={() => setActiveView(key)}
                    style={{
                      padding: '5px 14px', borderRadius: '999px',
                      border: 'none',
                      background: active ? 'var(--cl-accent)' : 'transparent',
                      color: active ? 'white' : 'var(--cl-text-light)',
                      fontSize: '0.8rem', fontWeight: 700,
                      cursor: 'pointer',
                      transition: 'background 0.15s, color 0.15s',
                    }}
                  >
                    {label}
                  </button>
                );
              })}
            </div>

            {/* Owner-only scope filter rail. Scope filters drive
                engagement-metric slicing, which applies to the feed and
                the dashboard. On the feed it sits above the composer so
                it's the first thing an owner sees; on the dashboard it
                sits under Account security (below). Filter state changes
                trigger a page refetch, which recomputes poll counts +
                reactions + comment_count server-side. */}
            {isOwner && activeView === 'feed' && ownerScopeRail}

            {/* Dashboard takes over the main column when the owner
                toggles into it. Feed content (composer + posts) is
                hidden but not unmounted below the dashboard — we just
                branch on activeView to render one or the other.

                Account security (TwoFactorSection) renders ABOVE the
                engagement stats so it sits directly under the tab
                strip — per design feedback the 2FA panel should be
                between Feed/Events/Dashboard and the stats section
                rather than buried below them. Backend's
                resolve_caller uses rep > candidate > citizen priority
                so this panel manages whichever identity is active on
                the page they own. */}
            {isOwner && activeView === 'dashboard' && (
              <>
                {isFormer && <FormerAccountPanel />}
                <div style={{ marginBottom: 18 }}>
                  <TwoFactorSection />
                </div>
                {/* The same Your view rail as the feed's (2026-10-28): the
                    dashboard's numbers follow it, so the owner can pick the
                    area here instead of going back to the Feed tab. */}
                {ownerScopeRail}
                <Dashboard
                  officialId={officialId}
                  ownerIdentity={candOwnerMatch ? 'candidate' : 'rep'}
                  scope={ownerScope}
                  onJumpToPost={(postId) => {
                    setActiveView('feed');
                    setHighlightPostId(postId);
                  }}
                />
              </>
            )}

            {/* Composer: owner only, feed view only. After leaving office
                or ending a campaign: posts only during the 30-day
                farewell window, no polls; nothing after it. */}
            {isOwner && activeView === 'feed' && (!lifecycle || lifecycle.can_post !== false) && (
              <PostComposer
                officialId={officialId}
                onCreated={handlePostCreated}
                allowedScopes={composerAllowedScopes}
                allowPoll={!lifecycle || lifecycle.can_poll !== false}
              />
            )}

            {/* Viewer-side poll filter — shown to everyone who ISN'T
                the page owner (owners get OwnerScopeFilter instead,
                which is strictly more powerful). Feed-view only —
                same reasoning as OwnerScopeFilter. Lets citizens and
                anonymous viewers re-slice poll counts to their fellow
                constituents' level without touching reactions or
                comment counts. */}
            {!isOwner && activeView === 'feed' && (
              <ViewerScopeFilter
                scopes={payload?.allowed_engagement_scopes || []}
                labels={payload?.engagement_scope_labels || {}}
                value={viewerScope}
                // Country is a choice like the others and is sent as
                // scope=country. Mapping it to null (no choice) let each
                // poll fall back to its own default, so a House member's
                // district counts showed under a highlighted Country.
                // null stays the state before any choice is made.
                onChange={(next) => setViewerScope(next)}
                ownerName={ownerName}
                collapsed={scopeFilterCollapsed}
              />
            )}

            {/* Events panel — shown when the user picks the Events
                tab. Renders the full list (no "show first 2" preview)
                since clicking the tab signals the user wants to see
                events; for the owner it also surfaces RepEventComposer
                so they can add upcoming events without leaving this
                view. Replaces the old bottom-of-feed inline events
                section on mobile, which used to get buried below an
                ever-growing post list. */}
            {activeView === 'events' && (
              <div
                style={{
                  background: 'white',
                  border: '1px solid var(--cl-border)',
                  borderRadius: 14,
                  padding: 16,
                }}
              >
                <div
                  style={{
                    fontSize: '0.78rem',
                    fontWeight: 700,
                    textTransform: 'uppercase',
                    letterSpacing: '0.4px',
                    color: 'var(--cl-text-light)',
                    marginBottom: 10,
                  }}
                >
                  Upcoming Events
                </div>
                {events.length === 0 ? (
                  <div style={{ fontSize: '0.82rem', color: 'var(--cl-text-light)' }}>
                    No upcoming events posted.
                  </div>
                ) : (
                  <ul style={{ listStyle: 'none', padding: 0, margin: 0 }}>
                    {events.map((evt) => {
                      const d = evt.start_at ? new Date(evt.start_at) : null;
                      const when = d && !Number.isNaN(d.getTime())
                        ? d.toLocaleString(undefined, {
                            month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit',
                          })
                        : evt.start_at;
                      return (
                        <li
                          key={evt.id}
                          style={{
                            padding: '10px 0',
                            borderBottom: '1px solid var(--cl-border)',
                          }}
                        >
                          <div style={{ fontSize: '0.86rem', fontWeight: 600, color: 'var(--cl-text)' }}>
                            {evt.title}
                          </div>
                          <div style={{ fontSize: '0.76rem', color: 'var(--cl-text-light)', marginTop: '2px' }}>
                            {when}
                            {evt.location ? ` · ${evt.location}` : ''}
                          </div>
                          {/^https?:\/\//i.test(evt.url || '') && (
                            <a
                              href={evt.url}
                              target="_blank"
                              rel="noopener noreferrer"
                              style={{
                                fontSize: '0.76rem',
                                color: 'var(--cl-accent)',
                                textDecoration: 'none',
                                marginTop: '4px',
                                display: 'inline-block',
                              }}
                            >
                              RSVP →
                            </a>
                          )}
                        </li>
                      );
                    })}
                  </ul>
                )}
                {isOwner && (!lifecycle || lifecycle.can_act_as_owner !== false) && (
                  <RepEventComposer
                    officialId={officialId}
                    events={events.filter((e) => e?.source === 'rep')}
                    onCreated={handleEventCreated}
                    onDeleted={handleEventDeleted}
                  />
                )}
              </div>
            )}

            {/* Feed — only when activeView === 'feed' (for everyone). */}
            {activeView === 'feed' && (
              <>
                {loading && (
                  <div style={{ padding: '8px 0' }}>
                    <Skeleton variant="list" count={3} />
                  </div>
                )}
                {error && !loading && (
                  <ErrorState
                    kind="network"
                    headline="Couldn't load this page"
                    body={error}
                    cta={{ label: 'Retry', onClick: () => loadPage() }}
                  />
                )}
                {!loading && !error && posts.length === 0 && (
                  <EmptyState
                    icon={<Newspaper size={36} color="muted" />}
                    headline={
                      isOwner
                        ? 'No posts yet'
                        : `${ownerName} hasn't posted yet`
                    }
                    body={
                      isOwner
                        ? 'Write your first one above. Posts appear here as soon as you publish.'
                        : "We'll surface their first post here. Track this rep to get notified."
                    }
                    tone="muted"
                  />
                )}
                {posts.map((post) => (
                  <PostCard
                    key={post.id}
                    post={post}
                    officialId={officialId}
                    isOwner={isOwner}
                    citizen={citizen}
                    onCitizenLoginRequired={onCitizenLoginRequired}
                    onDeleted={handlePostDeleted}
                    onPollUpdated={handlePollUpdated}
                    onReactionChanged={handleReactionChanged}
                    onCommentCountChanged={handleCommentCountChanged}
                    commentScope={isOwner ? ownerScope : null}
                    focusComment={deepFocus?.surface === 'post' && deepFocus.id === String(post.id) ? deepFocus : null}
                  />
                ))}

                {/* Infinite-scroll sentinel for the post feed. */}
                {payload?.posts_has_more && (
                  <div
                    ref={setPostsSentinelEl}
                    style={{
                      padding: '16px 0',
                      textAlign: 'center',
                      color: 'var(--cl-text-light)',
                      fontSize: '0.85rem',
                    }}
                  >
                    {loadingMorePosts ? 'Loading more…' : postsLoadError ? (
                      <button
                        type="button"
                        onClick={() => loadMorePosts({ retry: true })}
                        style={{
                          background: 'transparent',
                          border: '1px solid var(--cl-border)',
                          borderRadius: 8,
                          padding: '6px 14px',
                          color: 'var(--cl-text)',
                          fontSize: '0.85rem',
                          fontFamily: 'var(--cl-font-sans)',
                          cursor: 'pointer',
                        }}
                      >
                        Couldn’t load more posts. Tap to retry.
                      </button>
                    ) : ''}
                  </div>
                )}

                {/* Citizen-led polls. Component decides on its own
                    whether to render based on claim status + caller
                    role: full feed on unclaimed pages, "Pre-claim
                    discussion" archive on claimed pages for the rep
                    owner, hidden once the owner has dismissed the
                    archive. Sits below the rep posts so a claimed
                    page reads top-down: rep's own content first,
                    pre-claim history at the bottom. */}
                {!loading && !error && (
                  <CitizenPollsSection
                    officialId={officialId}
                    ownerName={ownerName}
                    citizen={citizen}
                    isOwner={isOwner}
                    pageClaimed={claimed}
                    pageArchived={!!lifecycle?.archived}
                    deepFocus={deepFocus}
                    onCitizenLoginRequired={onCitizenLoginRequired}
                  />
                )}
              </>
            )}

            {/* (Mobile inline events section removed — events now live
                in the top-of-page Events tab, which surfaces them
                without burying them below an ever-growing post list.
                Desktop sidebar version still renders below for ambient
                reference at wider viewports.) */}
          </main>

          {/* Side column — upcoming events. Hidden on compact (mobile +
              tablet); the inline version above takes its place to avoid
              the 300px sidebar overlapping the main column. */}
          {!isCompact && (
          <aside
            style={{
              background: 'white',
              border: '1px solid var(--cl-border)',
              borderRadius: '14px',
              padding: '16px',
              alignSelf: 'start',
              position: 'sticky',
              top: '8px',
              maxHeight: 'calc(100vh - 140px)',
              overflowY: 'auto',
            }}
          >
            <div
              style={{
                fontSize: '0.78rem',
                fontWeight: 700,
                textTransform: 'uppercase',
                letterSpacing: '0.4px',
                color: 'var(--cl-text-light)',
                marginBottom: '10px',
              }}
            >
              Upcoming Events
            </div>
            {events.length === 0 ? (
              <div style={{ fontSize: '0.82rem', color: 'var(--cl-text-light)' }}>
                No upcoming events posted.
              </div>
            ) : (
              <ul style={{ listStyle: 'none', padding: 0, margin: 0 }}>
                {events.map((evt) => {
                  const d = evt.start_at ? new Date(evt.start_at) : null;
                  const when = d && !Number.isNaN(d.getTime())
                    ? d.toLocaleString(undefined, {
                        month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit',
                      })
                    : evt.start_at;
                  return (
                    <li
                      key={evt.id}
                      style={{
                        padding: '10px 0',
                        borderBottom: '1px solid var(--cl-border)',
                      }}
                    >
                      <div style={{ fontSize: '0.86rem', fontWeight: 600, color: 'var(--cl-text)' }}>
                        {evt.title}
                      </div>
                      <div style={{ fontSize: '0.76rem', color: 'var(--cl-text-light)', marginTop: '2px' }}>
                        {when}
                        {evt.location ? ` · ${evt.location}` : ''}
                      </div>
                      {/^https?:\/\//i.test(evt.url || '') && (
                        <a
                          href={evt.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          style={{
                            fontSize: '0.76rem',
                            color: 'var(--cl-accent)',
                            textDecoration: 'none',
                            marginTop: '4px',
                            display: 'inline-block',
                          }}
                        >
                          RSVP →
                        </a>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
            {/* Owner composer — pass only rep-created events so the
                remove list doesn't show curated seed events they
                can't actually delete. Rep-created events are marked
                source === 'rep' on the backend. */}
            {isOwner && (!lifecycle || lifecycle.can_act_as_owner !== false) && (
              <RepEventComposer
                officialId={officialId}
                events={events.filter((e) => e?.source === 'rep')}
                onCreated={handleEventCreated}
                onDeleted={handleEventDeleted}
              />
            )}
          </aside>
          )}
        </div>
      </div>
    </div>
  );
}

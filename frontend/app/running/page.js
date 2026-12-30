'use client';

// CivicView. Copyright (c) 2026 Jeffrey De La Nuez. All rights reserved.
// Proprietary and confidential. See LICENSE at the repository root.

/**
 * /running: "Running for office? Ask for your page" (2026-12-30).
 *
 * For a candidate whose race isn't on CivicView yet. A listed candidate
 * already has a page and claims it there (ClaimPageModal). The request
 * is saved and emailed to the administrators
 * (backend/app/routers/page_requests.py); nothing is created from it
 * automatically.
 *
 * The form doesn't ask for a party on purpose: the answer would have no
 * effect, and the official candidate list prints it.
 */

import { useRef, useState } from 'react';

import LegalPageLayout from '@/components/LegalPageLayout';
import { Button } from '@/components/ui';
import { requestCandidatePage } from '@/lib/pagesApi';
import { US_STATES } from '@/lib/usStates';

const LABEL = {
  display: 'block',
  fontSize: 'var(--cl-text-sm)',
  fontWeight: 600,
  color: 'var(--cl-text)',
  marginBottom: 4,
};

const INPUT = {
  width: '100%',
  height: 44,
  padding: '0 12px',
  borderRadius: 'var(--cl-radius-md)',
  border: '1px solid var(--cl-border)',
  // 16px keeps iPhones from zooming in when a field is tapped.
  fontSize: 16,
  fontFamily: 'var(--cl-font-sans)',
  color: 'var(--cl-text)',
  background: 'var(--cl-card)',
  boxSizing: 'border-box',
};

const HINT = {
  display: 'block',
  fontSize: 'var(--cl-text-xs)',
  color: 'var(--cl-text-light)',
  marginTop: 4,
  lineHeight: 1.45,
};

const EMPTY = {
  name: '', email: '', office: '', state: '', place: '', election: '', proofUrl: '', note: '', website: '',
};

function Field({ id, label, optional, hint, children }) {
  return (
    <div style={{ marginBottom: 16 }}>
      <label htmlFor={id} style={LABEL}>
        {label}
        {optional && <span style={{ color: 'var(--cl-text-light)', fontWeight: 400 }}> (optional)</span>}
      </label>
      {children}
      {hint && <span id={`${id}-hint`} style={HINT}>{hint}</span>}
    </div>
  );
}

export default function RunningForOfficePage() {
  const [form, setForm] = useState(EMPTY);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const [sentTo, setSentTo] = useState(null);
  const doneRef = useRef(null);

  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }));

  const submit = async (e) => {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setErr(null);
    const { error } = await requestCandidatePage(form);
    setBusy(false);
    if (error) {
      setErr(typeof error === 'string' ? error : 'Something went wrong. Please try again.');
      return;
    }
    setSentTo(form.email.trim());
    setForm(EMPTY);
    // The form is replaced by the confirmation: move focus and the
    // screen to it, or a keyboard or screen reader user is left nowhere.
    requestAnimationFrame(() => {
      doneRef.current?.focus({ preventScroll: true });
      doneRef.current?.scrollIntoView({ block: 'center' });
    });
  };

  return (
    <LegalPageLayout title="Running for office? Ask for your page" eyebrow="For candidates">
      <p>
        Any candidate can have a page on CivicView: any party or no party,
        any office, your first race or your tenth. It&apos;s free, and it
        has the same tools as the page of someone already in office. You
        can post, run polls, list events and answer questions in public.
      </p>

      <h2>How it works</h2>
      <ol style={{ listStyle: 'decimal' }}>
        <li>Tell us who you are and what you&apos;re running for.</li>
        <li>
          A person here checks that you&apos;re really on the ballot or have
          filed to run. We don&apos;t ask about your party or your positions,
          and they don&apos;t affect the answer.
        </li>
        <li>
          We add your race with everyone in it, so every candidate gets the
          same page, and email you to set up your account.
        </li>
      </ol>
      <p>
        Already listed on CivicView? Open your page and choose{' '}
        <strong>Claim this page</strong> instead.
      </p>

      {sentTo ? (
        <div
          ref={doneRef}
          tabIndex={-1}
          role="status"
          style={{
            marginTop: 28,
            padding: '20px 22px',
            background: 'var(--cl-accent-soft, #e6f4ea)',
            border: '1px solid var(--cl-border)',
            borderRadius: 'var(--cl-radius-lg, 12px)',
            outline: 'none',
          }}
        >
          <h2 style={{ marginTop: 0 }}>We got your request</h2>
          <p style={{ marginBottom: 0 }}>
            We&apos;ll check it and write to <strong>{sentTo}</strong>. If you
            need to add something, email{' '}
            <a href="mailto:civicview@civicview.app">civicview@civicview.app</a>.
          </p>
        </div>
      ) : (
        <form
          onSubmit={submit}
          aria-labelledby="ask-heading"
          style={{
            marginTop: 28,
            padding: '20px 22px 22px',
            background: 'var(--cl-card)',
            border: '1px solid var(--cl-border)',
            borderRadius: 'var(--cl-radius-lg, 12px)',
          }}
        >
          <h2 id="ask-heading" style={{ marginTop: 0 }}>Ask for your page</h2>

          <Field id="run-name" label="Your name" hint="As it appears, or will appear, on the ballot.">
            <input id="run-name" required minLength={2} maxLength={120} autoComplete="name"
              aria-describedby="run-name-hint" value={form.name} onChange={set('name')} disabled={busy} style={INPUT} />
          </Field>

          <Field id="run-email" label="Email" hint="We only use it to answer this request.">
            <input id="run-email" type="email" required maxLength={255} autoComplete="email"
              aria-describedby="run-email-hint" value={form.email} onChange={set('email')} disabled={busy} style={INPUT} />
          </Field>

          <Field id="run-office" label="Office you're running for">
            <input id="run-office" required minLength={2} maxLength={160} placeholder="School board, seat 3"
              value={form.office} onChange={set('office')} disabled={busy} style={INPUT} />
          </Field>

          <div style={{ display: 'flex', flexWrap: 'wrap', columnGap: 14 }}>
            <div style={{ flex: '1 1 200px' }}>
              <Field id="run-state" label="State">
                <select id="run-state" required value={form.state} onChange={set('state')} disabled={busy} style={INPUT}>
                  <option value="">Choose a state</option>
                  {US_STATES.map(([code, label]) => <option key={code} value={code}>{label}</option>)}
                </select>
              </Field>
            </div>
            <div style={{ flex: '1 1 200px' }}>
              <Field id="run-place" label="City, county or district" optional>
                <input id="run-place" maxLength={120}
                  value={form.place} onChange={set('place')} disabled={busy} style={INPUT} />
              </Field>
            </div>
          </div>

          <Field id="run-election" label="When is the election?" optional>
            <input id="run-election" maxLength={60} placeholder="November 2, 2027"
              value={form.election} onChange={set('election')} disabled={busy} style={INPUT} />
          </Field>

          <Field
            id="run-proof"
            label="A link that shows you're running"
            hint="Best is the election office's candidate list or your filing. Your campaign website works too."
          >
            <input id="run-proof" type="text" inputMode="url" autoCapitalize="none" spellCheck={false} required
              minLength={4} maxLength={500} aria-describedby="run-proof-hint"
              value={form.proofUrl} onChange={set('proofUrl')} disabled={busy} style={INPUT} />
          </Field>

          <Field id="run-note" label="Anything else we should know?" optional>
            <textarea id="run-note" rows={3} maxLength={1000}
              value={form.note} onChange={set('note')} disabled={busy}
              style={{ ...INPUT, height: 'auto', padding: '10px 12px', resize: 'vertical', lineHeight: 1.45 }} />
          </Field>

          {/* For bots that fill in every field. Hidden from people, and
              from screen readers and the Tab key. */}
          <div aria-hidden="true" style={{ position: 'absolute', left: -9999, width: 1, height: 1, overflow: 'hidden' }}>
            <label htmlFor="run-website">Leave this empty</label>
            <input id="run-website" name="website" tabIndex={-1} autoComplete="off"
              value={form.website} onChange={set('website')} />
          </div>

          {err && (
            <div role="alert" style={{
              marginBottom: 14,
              padding: '10px 12px',
              background: 'var(--cl-danger-soft)',
              color: 'var(--cl-danger-text)',
              border: '1px solid var(--cl-danger-border)',
              borderRadius: 'var(--cl-radius-md)',
              fontSize: 'var(--cl-text-sm)',
            }}>
              {err}
            </div>
          )}

          <Button type="submit" variant="primary" loading={busy} disabled={busy}>
            {busy ? 'Sending' : 'Send request'}
          </Button>
          <span style={{ ...HINT, marginTop: 10 }}>
            We keep these details for a year and don&apos;t add you to a mailing
            list. See the <a href="/privacy">privacy policy</a>.
          </span>
        </form>
      )}
    </LegalPageLayout>
  );
}

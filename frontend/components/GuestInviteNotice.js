'use client';

// CivicView. Copyright (c) 2026 Jeffrey De La Nuez. All rights reserved.
// Proprietary and confidential. See LICENSE at the repository root.

import { useState } from 'react';
import { conversationAction } from '@/lib/pagesApi';
import { conversationNotice, inviteState } from '@/lib/replyText';

const ENDED = {
  joined: 'You joined.',
  declined: 'You said no thanks.',
  closed: 'This invitation is no longer open.',
};

/**
 * An invitation to a conversation in the bell (guest replies,
 * 2026-12-28), with Join and No thanks right there. Joining opens the
 * conversation. onOpen(n) opens it without answering; onAnswered()
 * reloads the bell.
 */
export default function GuestInviteNotice({ notification: n, onOpen, onAnswered }) {
  const p = n.payload || {};
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const { who, text } = conversationNotice(n.kind, p);
  const state = inviteState(p);
  const isUnread = !n.read_at;

  const answer = async (action) => {
    const [surface, id] = String(p.conversation || '').split('-');
    setBusy(true);
    setError(null);
    const { error: err } = await conversationAction(surface, id, action);
    setBusy(false);
    if (err) {
      setError(typeof err === 'string' ? err : 'That did not work. Please try again.');
      return;
    }
    if (action === 'join') onOpen?.(n);
    else onAnswered?.();
  };

  const button = {
    padding: '5px 12px', borderRadius: 999, fontSize: '0.72rem', fontWeight: 700, fontFamily: 'inherit',
    border: '1px solid var(--cl-border-strong, #ced4da)', background: 'white', color: 'var(--cl-text)',
    cursor: busy ? 'wait' : 'pointer',
  };
  return (
    <div style={{
      borderRadius: 8, border: '1px solid var(--cl-border)', marginBottom: 4,
      background: isUnread ? 'var(--cl-accent-soft, #e6f4ea)' : 'white',
    }}>
      <button
        type="button"
        onClick={() => onOpen?.(n)}
        style={{
          display: 'block', width: '100%', textAlign: 'left', padding: 8,
          border: 'none', background: 'transparent', cursor: 'pointer', fontFamily: 'inherit',
        }}
      >
        <div style={{ fontSize: '0.78rem', color: 'var(--cl-text)', fontWeight: isUnread ? 700 : 500 }}>
          <span style={{ fontWeight: 800 }}>{who}</span> {text}
        </div>
        {p.preview && (
          <div style={{ fontSize: '0.72rem', color: 'var(--cl-text-light)', marginTop: 2, lineHeight: 1.35 }}>
            {`\u201c${p.preview}\u201d`}
          </div>
        )}
      </button>
      <div style={{ padding: '0 8px 8px' }}>
        {state === 'open' && (
          <div style={{ marginBottom: 6, fontSize: '0.7rem', color: 'var(--cl-text-light)', lineHeight: 1.35 }}>
            If you join, your name is listed in it, and everyone can read what you write.
          </div>
        )}
        {state === 'open' ? (
          <div style={{ display: 'flex', gap: 6 }}>
            <button
              type="button"
              disabled={busy}
              onClick={() => answer('join')}
              style={{ ...button, background: 'var(--cl-accent)', borderColor: 'var(--cl-accent)', color: 'white' }}
            >
              Join
            </button>
            <button type="button" disabled={busy} onClick={() => answer('decline')} style={button}>No thanks</button>
          </div>
        ) : (
          <div style={{ fontSize: '0.7rem', color: 'var(--cl-text-light)' }}>{ENDED[state] || ENDED.closed}</div>
        )}
        {error && <div style={{ marginTop: 4, fontSize: '0.7rem', color: '#b3261e' }}>{error}</div>}
      </div>
    </div>
  );
}

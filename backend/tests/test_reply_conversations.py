# CivicView. Copyright (c) 2026 Jeffrey De La Nuez. All rights reserved.
# Proprietary and confidential. See LICENSE at the repository root.

"""Who hears about a reply (2026-12-28).

Run:  cd backend && python3 tests/test_reply_conversations.py   (exit 0 = pass)

Before this, only the author of the comment a reply hangs under was
told. When that person wrote back, the owner of the post or the creator
of the poll heard nothing, so the conversation stopped there.

  1. A rep's post: the commenter's answer rings the rep's bell. A
     comment, or a second message before the rep has replied, does not.
  2. The rep's reply alerts switch still silences it, and there is
     never a push to a rep.
  3. A candidate's post works the same way, and so does a comment a rep
     left on another page.
  4. A citizen poll: its creator can reply, and hears the answer in the
     bell and as a push, worded for someone who did not write the
     comment. Their Replies setting and the moderation screen decide.
  5. Three people in one conversation: one row each, none for the
     person who wrote the reply.
  6. An owner whose only reply was deleted is not in the conversation.
  7. Anyone outside the conversation still gets 403. (Guests:
     test_guest_replies.py.)
"""
import json
import os
import sys
from datetime import UTC, datetime

sys.path.insert(0, os.path.dirname(__file__))
import former_helpers as fh  # noqa: E402

fh.bootstrap()

PUSHES = []


class _CapturePush:
    def send_to_tokens(self, tokens, *, title, body, data=None, ttl_seconds=None):
        PUSHES.extend({"token": t, "title": title, "body": body, "data": dict(data or {})} for t in tokens)
        return []

    def subscribe_to_topic(self, tokens, topic):
        pass

    def unsubscribe_from_topic(self, tokens, topic):
        pass


def main() -> int:
    from fastapi.testclient import TestClient
    import app.main as m
    import app.services.push_service as ps
    from app.db import SessionLocal
    from app.models.pages import (CandidateAccount, CitizenAccount, ContentModerationVerdict, DeviceToken,
                                  Notification, Poll, PollComment, PollOption, Post, PostComment, RepAccount)
    from app.services import alert_settings as als
    from app.services import notifications_inapp as ni

    ps._service = _CapturePush()
    check = fh.Checks()
    db = SessionLocal()
    now = datetime.now(UTC).replace(tzinfo=None)

    def rows(kind, rid):
        """That person's reply rows, oldest first, as payloads."""
        db.expire_all()
        q = db.query(Notification).filter(Notification.recipient_kind == kind, Notification.recipient_id == rid,
                                          Notification.kind == "reply").order_by(Notification.id)
        return [json.loads(n.payload_json) for n in q]

    with TestClient(m.app) as c:
        ana = fh.make_citizen(db, "Ana Asks", "ana@example.org")
        ben = fh.make_citizen(db, "Ben Back", "ben@example.org")
        cal = fh.make_citizen(db, "Cal Outside", "cal@example.org")
        rep = fh.make_rep(db, "tst-off-convo", "Rae Reply", "rae@example.org")
        cand = fh.make_candidate(db, "tst-cand-convo", "Kim Runs", "kim@example.org")
        A, B, C = (fh.citizen_headers(x) for x in (ana, ben, cal))
        R, K = fh.rep_headers(rep), fh.candidate_headers(cand)
        db.add_all([DeviceToken(token="tok-ana", citizen_id=ana.id, app_build=5),
                    DeviceToken(token="tok-ben", citizen_id=ben.id, app_build=5)])
        db.commit()

        def say(url, headers, body, parent=None):
            # Everyone has read their bell first: unread replies in one
            # conversation share a row (test_guest_replies.py, part 9).
            db.query(Notification).filter(Notification.read_at.is_(None)).update({"read_at": now})
            db.commit()
            PUSHES.clear()
            r = c.post(url, json={"body": body, "parent_comment_id": parent}, headers=headers)
            return r

        # ── 1. a rep's post ──────────────────────────────────────────
        post = Post(official_id=rep.official_id, author_id=rep.id, body="Road repairs start in March", created_at=now)
        db.add(post)
        db.commit()
        url = f"/api/pages/posts/{post.id}/comments"
        r = say(url, B, "Which roads?")
        top = r.json()["id"]
        check("1 a comment does not ring the rep's bell", r.status_code == 201 and rows("rep", rep.id) == [], r.text)
        r = say(url, B, "Main Street too?", top)
        check("1 nor does a second message before the rep replies", r.status_code == 201 and rows("rep", rep.id) == [])
        r = say(url, R, "Main and 5th", top)
        got = rows("citizen", ben.id)
        check("1 the rep's reply tells the commenter, worded as before", r.status_code == 201 and len(got) == 1
              and "relation" not in got[0], got)
        r = say(url, B, "Thank you, and the detour?", top)
        got = rows("rep", rep.id)
        check("1 the commenter's answer rings the rep's bell, once", r.status_code == 201 and len(got) == 1, got)
        check("1 it opens the post and says whose conversation it is", got and got[0].get("post_id") == post.id
              and got[0].get("official_id") == rep.official_id and got[0].get("relation") == "conversation"
              and got[0].get("replier_name") == "Ben Back" and got[0].get("preview", "").startswith("Thank you"), got)
        check("1 nobody is told about their own reply", len(rows("citizen", ben.id)) == 1)
        check("1 never a push to a rep", not PUSHES, PUSHES)
        r = c.get("/api/notifications?as=rep", headers=R)
        check("1 the rep's bell shows it", r.status_code == 200 and "Ben Back" in r.text, r.text[:300])

        # ── 2. the rep's switch ──────────────────────────────────────
        db.get(RepAccount, rep.id).notification_prefs_json = json.dumps({"reply_alerts": False})
        db.commit()
        say(url, B, "One more thing", top)
        check("2 reply alerts off: no bell row for the rep", len(rows("rep", rep.id)) == 1)
        db.get(RepAccount, rep.id).notification_prefs_json = None
        db.commit()

        # ── 3. a candidate's post ────────────────────────────────────
        cpost = Post(official_id=cand.candidate_id, author_candidate_id=cand.id, body="My plan", created_at=now)
        db.add(cpost)
        db.commit()
        curl = f"/api/pages/posts/{cpost.id}/comments"
        ctop = say(curl, B, "What will it cost?").json()["id"]
        say(curl, K, "Nothing new", ctop)
        r = say(curl, B, "How so?", ctop)
        got = rows("candidate", cand.id)
        check("3 a candidate hears the answer too", r.status_code == 201 and len(got) == 1
              and got[0].get("relation") == "conversation" and not PUSHES, (r.text, got, PUSHES))
        check("3 the same rows whether rep or candidate", db.get(CandidateAccount, cand.id) is not None
              and set(got[0]) == set(rows("rep", rep.id)[0]))

        # A rep can comment on another page's post from the feeds, and
        # then answers there as the comment's author.
        rtop = say(curl, R, "Happy to compare notes").json()
        k1 = say(curl, K, "Let's do that", rtop.get("id"))
        r = say(curl, R, "Next week?", rtop.get("id"))
        got = rows("candidate", cand.id)
        check("3 a rep who commented on another page answers there", rtop.get("author_kind") == "rep"
              and k1.status_code == 201 and r.status_code == 201 and len(got) == 2
              and got[1].get("replier_name") == "Rae Reply", (rtop, k1.text, r.text, got))

        # ── 4. a citizen poll ────────────────────────────────────────
        def poll(target):
            p = Poll(question="Open the library on Sundays?", author_kind="citizen", author_citizen_id=ana.id,
                     target_official_id=target)
            db.add(p)
            db.commit()
            db.add_all([PollOption(poll_id=p.id, text=t, sort_order=i) for i, t in enumerate(("Yes", "No"))])
            db.commit()
            return p

        p1 = poll("tst-off-unclaimed-convo")
        purl = f"/api/citizen-polls/{p1.id}/comments"
        ptop = say(purl, B, "Only with overtime pay").json()["id"]
        check("4 a comment does not ring the poll creator's bell", rows("citizen", ana.id) == [])
        r = say(purl, A, "Agreed", ptop)
        check("4 the poll's creator can reply", r.status_code == 201, r.text)
        r = say(purl, B, "Good to hear", ptop)
        got = rows("citizen", ana.id)
        check("4 and hears the answer", r.status_code == 201 and len(got) == 1 and got[0].get("poll_id") == p1.id
              and got[0].get("relation") == "conversation", got)
        mine = [p for p in PUSHES if p["token"] == "tok-ana"]
        check("4 as a push too, not worded as a reply to their comment", len(mine) == 1
              and mine[0]["title"] in ("Ben Back replied in your conversation", "New reply in your conversation")
              and str(mine[0]["data"].get("poll_id")) == str(p1.id), PUSHES)
        check("4 nobody else is pushed", len(PUSHES) == len(mine), PUSHES)
        als.set_choice(db, db.get(CitizenAccount, ana.id), "replies", "bell")
        say(purl, B, "Third", ptop)
        check("4 Replies: Bell only gives the row and no push", len(rows("citizen", ana.id)) == 2 and not PUSHES, PUSHES)
        als.set_choice(db, db.get(CitizenAccount, ana.id), "replies", "off")
        say(purl, B, "Fourth", ptop)
        check("4 Replies: Off gives nothing", len(rows("citizen", ana.id)) == 2 and not PUSHES, PUSHES)
        als.set_choice(db, db.get(CitizenAccount, ana.id), "replies", "bell_push")
        PUSHES.clear()
        flagged = PollComment(poll_id=p1.id, citizen_id=ben.id, citizen_display_name="Ben Back", body="Flagged",
                              parent_comment_id=ptop)
        db.add(flagged)
        db.commit()
        notes = ni.emit_conversation_notifications(db, reply=flagged, parent=db.get(PollComment, ptop),
                                                   replier_display_name="Ben Back", official_id="x", poll_id=p1.id)
        db.add(ContentModerationVerdict(content_type="poll_comment", content_id=flagged.id, category="threat",
                                        severity=0.7, decision="flag"))
        db.commit()
        check("4 a flagged reply is not pushed", len(notes) == 1
              and ni.push_reply(db, notes[0].id, "poll_comment") == 0 and not PUSHES, PUSHES)
        hidden = ps.PushMessage(token="t", title="Ben Back replied in your conversation", body="Good to hear",
                                channel="replies", public_title="New reply in your conversation")
        check("4 the private line names nobody", ps.shown(hidden) == ("New reply in your conversation", ""))

        # ── 5. three people ──────────────────────────────────────────
        p2 = poll(rep.official_id)
        url3 = f"/api/citizen-polls/{p2.id}/comments"
        t3 = say(url3, B, "Who would staff it?").json()["id"]
        r1, r2 = say(url3, A, "Volunteers", t3), say(url3, R, "We can fund two people", t3)
        check("5 the poll's creator and the page owner both reply", r1.status_code == 201 and r2.status_code == 201,
              (r1.text, r2.text))
        before = {k: len(rows(*k)) for k in (("citizen", ana.id), ("citizen", ben.id), ("rep", rep.id))}
        say(url3, B, "Great news", t3)
        gained = {k: len(rows(*k)) - n for k, n in before.items()}
        check("5 the commenter's answer: one row each for the other two", gained == {
            ("citizen", ana.id): 1, ("citizen", ben.id): 0, ("rep", rep.id): 1}, gained)
        before = {k: len(rows(*k)) for k in before}
        say(url3, R, "Starting in May", t3)
        gained = {k: len(rows(*k)) - n for k, n in before.items()}
        check("5 the owner's reply: one row each for the two citizens", gained == {
            ("citizen", ana.id): 1, ("citizen", ben.id): 1, ("rep", rep.id): 0}, gained)
        check("5 the commenter's row still says it is their comment", "relation" not in rows("citizen", ben.id)[-1]
              and rows("citizen", ana.id)[-1].get("relation") == "conversation")

        # ── 6. a deleted reply ───────────────────────────────────────
        post2 = Post(official_id=rep.official_id, author_id=rep.id, body="Budget vote on Tuesday", created_at=now)
        db.add(post2)
        db.commit()
        url6 = f"/api/pages/posts/{post2.id}/comments"
        t6 = say(url6, B, "What time?").json()["id"]
        rid = say(url6, R, "Six", t6).json()["id"]
        d = c.delete(f"/api/pages/comments/{rid}", headers=R)
        n = len(rows("rep", rep.id))
        say(url6, B, "Hello?", t6)
        check("6 an owner whose only reply was deleted is not told", d.status_code == 204
              and db.get(PostComment, rid) is not None and len(rows("rep", rep.id)) == n, d.text)

        # ── 7. who may reply ─────────────────────────────────────────
        check("7 anyone else still gets 403 on a post", say(url, C, "Me too", top).status_code == 403)
        check("7 and on a citizen poll", say(purl, C, "Me too", ptop).status_code == 403)

    db.close()
    return check.exit_code()


if __name__ == "__main__":
    sys.exit(main())

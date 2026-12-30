# CivicView. Copyright (c) 2026 Jeffrey De La Nuez. All rights reserved.
# Proprietary and confidential. See LICENSE at the repository root.

"""Guest replies (2026-12-28). Rules: services/conversations.py.

Run:  cd backend && python3 tests/test_guest_replies.py   (exit 0 = pass)

Parts 1 to 3 run the same story on a rep's post, a candidate's post and
a citizen's poll about an official, so every role is treated alike.

   1. Nothing before both sides have spoken; then an outsider can ask,
      and still cannot reply.
   2. Either side can accept; one side's "Not now" hides the request
      from that side only and the person who asked is not told.
   3. The guest replies, labelled with how they got in. A fourth guest
      on one side is refused; the other side still has its own seats.
   4. Invitations: people who commented there are listed, never the two
      sides, suspended accounts or people who turned invitations off;
      nobody is in without saying yes; one invitation per side; 14 days.
   5. Leaving and being removed: only by the side that brought them in;
      replies stay; the seat is free again only if they never replied.
   6. Asking: once, 10 waiting at most, withdraw, 14 days.
   7. Who sees what: outsiders and the other side see no names of people
      who asked, no seat counts; nothing not already public.
   8. A citizen's poll: its creator and the official share 3 seats. Poll
      closed: no new guests.
   9. Notices: who is told and who is not, grouping, pushes, settings.
  10. Loading: a comment comes with its whole conversation whatever the
      filter, sort or limit; a deleted comment keeps its replies; a
      hidden one takes them with it.
  11. An official who left: no new guests, the ones in keep talking.
  12. The off switch, signed out, CSRF, speed limits, deleted accounts.
  13. Name search (2026-12-29): finds people with something public
      anywhere, never someone who has not posted; the three choices in
      the invitations setting; a side sees what an asker wrote there.
  14. Who is in a conversation, for any reader (2026-12-29), and the
      Conversations page: each account sees its own invitations,
      requests and conversations, and nobody else's.
"""
import json
import os
import sys
from datetime import UTC, datetime, timedelta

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
    from app.models.pages import (CitizenAccount, ConversationGuest, DeviceToken, Notification, Poll, PollComment,
                                  PollOption, Post, PostComment)
    from app.services import alert_settings as als
    from app.services import conversations as convo
    from app.services import page_lifecycle, rate_limit

    ps._service = _CapturePush()
    check = fh.Checks()
    db = SessionLocal()
    now = datetime.now(UTC).replace(tzinfo=None)
    made = {"n": 0}

    with TestClient(m.app) as c:
        def person(name):
            made["n"] += 1
            cit = fh.make_citizen(db, name, f"p{made['n']}@example.org")
            cit.notification_prefs_json = json.dumps({"lock_screen_details": True})
            db.add(DeviceToken(token=f"tok-{cit.id}", citizen_id=cit.id, app_build=5))
            db.commit()
            return cit

        H = fh.citizen_headers

        def slow():
            """These scripts act far faster than a person: clear the speed limits."""
            for bucket in ("_buckets", "_BUCKETS", "_hits", "_HITS"):
                store = getattr(rate_limit, bucket, None)
                if store is not None:
                    store.clear()

        def do(surface, cid, path, headers, **body):
            slow()
            PUSHES.clear()
            return c.post(f"/api/conversations/{surface}/{cid}/{path}", json=body, headers=headers)

        def say(url, headers, body, parent=None, **extra):
            slow()
            PUSHES.clear()
            return c.post(url, json={"body": body, "parent_comment_id": parent, **extra}, headers=headers)

        def seen(url, headers, cid):
            """(the comment, its replies) as this viewer gets them."""
            rows = c.get(url, headers=headers or {}).json()
            return next(x for x in rows if x["id"] == cid), [x for x in rows if x["parent_comment_id"] == cid]

        def bell(kind, rid, only=None):
            db.expire_all()
            q = db.query(Notification).filter(Notification.recipient_kind == kind, Notification.recipient_id == rid)
            if only:
                q = q.filter(Notification.kind == only)
            return [(n, json.loads(n.payload_json)) for n in q.order_by(Notification.id)]

        def read_bells():
            db.query(Notification).filter(Notification.read_at.is_(None)).update({"read_at": now})
            db.commit()

        def rep_post(rep, body="Main Street closes for repairs"):
            p = Post(official_id=rep.official_id, author_id=rep.id, body=body, created_at=now)
            db.add(p)
            db.commit()
            return p

        def poll_about(target, creator):
            p = Poll(question="Open the library on Sundays?", author_kind="citizen",
                     author_citizen_id=creator.id, target_official_id=target)
            db.add(p)
            db.commit()
            db.add_all([PollOption(poll_id=p.id, text=t, sort_order=i) for i, t in enumerate(("Yes", "No"))])
            db.commit()
            return p

        ana, ben = person("Ana Asks"), person("Ben Back")
        rep = fh.make_rep(db, "tst-off-guests", "Rae Reply", "rae@example.org")
        cand = fh.make_candidate(db, "tst-cand-guests", "Kim Runs", "kim@example.org")
        rep2 = fh.make_rep(db, "tst-off-guests-poll", "Pat Page", "pat@example.org")
        R, K, P = fh.rep_headers(rep), fh.candidate_headers(cand), fh.rep_headers(rep2)
        A, B = H(ana), H(ben)

        post = rep_post(rep)
        cpost = Post(official_id=cand.candidate_id, author_candidate_id=cand.id, body="My plan", created_at=now)
        db.add(cpost)
        db.commit()
        poll = poll_about(rep2.official_id, ana)

        stories = [
            ("rep's post", "post", f"/api/pages/posts/{post.id}/comments", R, "Rae Reply", ("rep", rep.id)),
            ("candidate's post", "post", f"/api/pages/posts/{cpost.id}/comments", K, "Kim Runs",
             ("candidate", cand.id)),
            ("citizen's poll", "poll", f"/api/citizen-polls/{poll.id}/comments", P, "Pat Page", ("rep", rep2.id)),
        ]
        shapes = []
        first = {}
        for no, (label, surface, url, OWN, owner_name, owner) in enumerate(stories, 1):
            cal, dee, eli, fay, gus = (person(f"{n} {no}") for n in ("Cal", "Dee", "Eli", "Fay", "Gus"))
            CAL = cal.display_name

            # ── 1. only once both sides have spoken ──────────────────
            top = say(url, B, "Which detour?").json()["id"]
            me, _ = seen(url, H(cal), top)
            r = do(surface, top, "ask", H(cal))
            check(f"1 {label}: nothing to offer before the owner has spoken",
                  me["conversation"]["ask"] is None and not me["conversation"]["open"]
                  and me["conversation"]["talking"] == [] and r.status_code == 409, (me["conversation"], r.text))
            r = do(surface, top, "invite", B, citizen_id=cal.id)
            check(f"1 {label}: nor can the commenter fill it with friends first", r.status_code == 409, r.text)
            say(url, OWN, "Oak Street", top)
            read_bells()
            me, _ = seen(url, H(cal), top)
            check(f"1 {label}: then an outsider can ask, told who is talking",
                  me["conversation"]["ask"] == "yes" and me["conversation"]["talking"] == ["Ben Back", owner_name]
                  and me["conversation"]["can_reply_as"] == [], me["conversation"])
            r = say(url, H(cal), "Me too", top)
            check(f"1 {label}: and still can't reply", r.status_code == 403, r.text)

            # ── 2. either side can accept ────────────────────────────
            r = do(surface, top, "ask", H(cal))
            check(f"2 {label}: asking answers with the new state", r.status_code == 200
                  and r.json()["my_state"] == "asked" and r.json()["ask"] is None, r.text)
            check(f"2 {label}: both sides are told, and only they",
                  [p["name"] for _n, p in bell("citizen", ben.id, "guest_request")][-1:] == [CAL]
                  and [p["name"] for _n, p in bell(*owner, "guest_request")] == [CAL]
                  and (surface == "post" or bell("citizen", ana.id, "guest_request") == []),
                  (bell(*owner), bell("citizen", ana.id)))
            check(f"2 {label}: a push to the citizen side, none to the official",
                  [p["token"] for p in PUSHES] == [f"tok-{ben.id}"]
                  and PUSHES[0]["title"] == f"{CAL} asked to join your conversation", PUSHES)
            mine, _ = seen(url, OWN, top)
            hosting = mine["conversation"]["hosting"]
            check(f"2 {label}: the owner sees the request and their own seats",
                  len(hosting) == 1 and hosting[0]["side"] == "owner" and hosting[0]["seats_used"] == 0
                  and [q["name"] for q in hosting[0]["requests"]] == [CAL], hosting)
            gid = hosting[0]["requests"][0]["id"]
            r = do(surface, top, f"guests/{gid}/not-now", OWN)
            check(f"2 {label}: not now hides it from that side", r.status_code == 200
                  and r.json()["hosting"][0]["requests"] == [], r.text)
            me, _ = seen(url, H(cal), top)
            check(f"2 {label}: the person who asked sees no change and hears nothing",
                  me["conversation"]["my_state"] == "asked" and bell("citizen", cal.id) == [], me["conversation"])
            r = do(surface, top, f"guests/{gid}/accept", H(dee))
            check(f"2 {label}: an outsider can't accept", r.status_code == 403, r.text)
            theirs, _ = seen(url, B, top)
            check(f"2 {label}: the commenter still sees it",
                  [q["name"] for q in theirs["conversation"]["hosting"][0]["requests"]] == [CAL],
                  theirs["conversation"])
            r = do(surface, top, f"guests/{gid}/accept", B)
            check(f"2 {label}: and can say yes alone, on their own seat", r.status_code == 200
                  and r.json()["hosting"][0]["side"] == "commenter" and r.json()["hosting"][0]["seats_used"] == 1,
                  r.text)
            check(f"2 {label}: the person who asked is told who accepted",
                  [p["title"] for p in PUSHES] == ["You're in: Ben Back accepted your request"]
                  and [p["name"] for _n, p in bell("citizen", cal.id, "guest_accepted")] == ["Ben Back"], PUSHES)

            # ── 3. the guest replies ─────────────────────────────────
            read_bells()
            me, _ = seen(url, H(cal), top)
            check(f"3 {label}: the guest can reply", me["conversation"]["my_state"] == "in"
                  and me["conversation"]["can_reply_as"] == ["citizen"], me["conversation"])
            r = say(url, H(cal), "Oak is too narrow", top)
            rid = r.json().get("id")
            check(f"3 {label}: and does", r.status_code == 201, r.text)
            _t, replies = seen(url, None, top)
            got = next((x for x in replies if x["id"] == rid), {})
            check(f"3 {label}: everyone sees how they got in, signed in or not",
                  got.get("guest") == {"how": "asked", "by": "Ben Back"}
                  and all(x["guest"] is None for x in replies if x["id"] != rid), replies)
            check(f"3 {label}: both sides hear the reply",
                  len(bell("citizen", ben.id, "reply")) >= 1 and bell("citizen", ben.id, "reply")[-1][0].read_at is None
                  and bell(*owner, "reply")[-1][1]["replier_name"] == CAL, bell(*owner))
            r = say(url, H(cal), "A reply to a reply", rid)
            check(f"3 {label}: still one level of replies", r.status_code == 400, r.text)

            # Fill the commenter's side: Cal, Dee, Eli. Fay is a fourth.
            for g in (dee, eli, fay):
                do(surface, top, "ask", H(g))
            ids = {q["name"]: q["id"] for q in seen(url, B, top)[0]["conversation"]["hosting"][0]["requests"]}
            names = [g.display_name for g in (dee, eli, fay)]
            codes = [do(surface, top, f"guests/{ids[n]}/accept", B).status_code for n in names]
            check(f"3 {label}: a fourth guest on one side is refused", codes == [200, 200, 409], codes)
            r = do(surface, top, f"guests/{ids[names[2]]}/accept", OWN)
            check(f"3 {label}: the owner's side has its own seats", r.status_code == 200
                  and r.json()["hosting"][0]["seats_used"] == 1, r.text)
            me, _ = seen(url, H(gus), top)
            shapes.append(json.dumps({**me["conversation"], "talking": None, "people": None}, sort_keys=True))
            first.setdefault(surface, (url, top, cal, dee, eli, fay))
        check("3 the same answer to an outsider on all three", len(set(shapes)) == 1, shapes)

        # ── 4. invitations ───────────────────────────────────────────
        post4 = rep_post(rep, "Budget night is Tuesday")
        url = f"/api/pages/posts/{post4.id}/comments"
        hal, ida, jo, kit, lee, max_, never = (person(n) for n in (
            "Hal", "Ida", "Jo", "Kit", "Lee", "Max", "Never Commented"))
        top = say(url, B, "What time does it start?").json()["id"]
        say(url, R, "Six", top)
        for g, words in ((hal, "Bring back the pool"), (ida, "Fix   the\nroof first"), (jo, "Hi"), (kit, "Yes"),
                         (lee, "No"), (max_, "Hidden words")):
            say(url, H(g), words)
        db.get(CitizenAccount, jo.id).suspended_at = now
        db.get(CitizenAccount, kit.id).guest_invites_off_at = now
        gone = db.query(PostComment).filter(PostComment.citizen_id == max_.id).one()
        gone.deleted_at, gone.hide_reason = now, "admin_hidden"
        db.commit()
        base = f"/api/conversations/post/{top}/people"

        def people_of(headers, q="", url=base, **extra):
            slow()
            return c.post(url, json={"q": q, **extra}, headers=headers)

        r = people_of(B)
        people = {p["name"]: p for p in r.json()["people"]}
        check("4 the list is people who commented there, and nobody else", set(people) == {"Hal", "Ida", "Lee"},
              r.text)
        check("4 with the comment they wrote there, newest first, and nothing else about them",
              people["Ida"]["comment"] == "Fix   the\nroof first" and [p["name"] for p in r.json()["people"]]
              == ["Lee", "Ida", "Hal"] and r.json()["total"] == 3 and r.json()["others"] == []
              and set(people["Ida"]) == {"citizen_id", "name", "comment", "place", "invited", "guest_id", "used"}
              and people["Ida"]["place"] is None, r.text)
        check("4 what Copy link needs", r.json()["official_id"] == rep.official_id and r.json()["post_id"] == post4.id
              and r.json()["poll_id"] is None)
        check("4 only for the two sides", people_of(H(hal)).status_code == 403
              and people_of({}).status_code in (401, 403))
        for who, why in ((never, "someone who never commented"), (jo, "a suspended account"),
                         (kit, "someone who turned invitations off"), (ben, "the commenter")):
            r = do("post", top, "invite", R, citizen_id=who.id)
            check(f"4 {why} can't be invited", r.status_code == 409, r.text)
        read_bells()
        r = do("post", top, "invite", B, citizen_id=hal.id)
        check("4 an invitation holds a seat before it is answered", r.status_code == 200
              and r.json()["hosting"][0]["seats_used"] == 1
              and [p["name"] for p in r.json()["hosting"][0]["invited"]] == ["Hal"], r.text)
        got = bell("citizen", hal.id, "guest_invite")
        check("4 the person invited is told, with the comment it is about", len(got) == 1
              and got[0][1]["name"] == "Ben Back" and got[0][1]["state"] == "open"
              and got[0][1]["preview"] == "What time does it start?" and got[0][1]["post_id"] == post4.id
              and [p["title"] for p in PUSHES] == ["Ben Back invited you to a conversation"], (got, PUSHES))
        check("4 nobody else is", bell("rep", rep.id, "guest_invite") == [] and len(PUSHES) == 1)
        check("4 an invitation is not a yes: no reply yet", say(url, H(hal), "Hi", top).status_code == 403)
        ask = do("post", top, "ask", H(hal))
        check("4 and asking says to join instead", ask.status_code == 409 and "Join" in ask.text, ask.text)
        check("4 the other side can't invite them meanwhile, or cancel it",
              do("post", top, "invite", R, citizen_id=hal.id).status_code == 409
              and do("post", top, f"guests/{r.json()['hosting'][0]['invited'][0]['id']}/cancel", R).status_code == 403)
        r = do("post", top, "join", H(hal))
        check("4 Join lets them in", r.status_code == 200 and r.json()["my_state"] == "in"
              and r.json()["my_by"] == "Ben Back", r.text)
        check("4 the bell row stops offering Join", bell("citizen", hal.id, "guest_invite")[0][1]["state"] == "joined")
        say(url, H(hal), "I can speak for the swim team", top)
        got = [x for x in seen(url, None, top)[1] if x["citizen_id"] == hal.id]
        check("4 labelled as invited", got and got[0]["guest"] == {"how": "invited", "by": "Ben Back"}, got)

        do("post", top, "invite", B, citizen_id=ida.id)
        r = do("post", top, "decline", H(ida))
        check("4 No thanks: out, the seat is free, nobody is told", r.status_code == 200
              and r.json()["my_state"] is None
              and seen(url, B, top)[0]["conversation"]["hosting"][0]["seats_used"] == 1
              and not PUSHES and bell("citizen", ben.id, "guest_invite") == [], r.text)
        check("4 and the bell row stops offering Join",
              bell("citizen", ida.id, "guest_invite")[0][1]["state"] == "declined")
        r = do("post", top, "invite", B, citizen_id=ida.id)
        check("4 each side can invite a person once", r.status_code == 409 and "once" in r.text, r.text)
        check("4 so they leave that side's list", "Ida" not in people_of(B).text and "Ida" in people_of(R).text)
        got = people_of(B, "ida").json()["people"]
        check("4 and a search says they were invited before", [(p["name"], p["used"]) for p in got] == [("Ida", True)], got)
        r = do("post", top, "invite", R, citizen_id=ida.id)
        check("4 the other side has its own one", r.status_code == 200, r.text)
        gid = r.json()["hosting"][0]["invited"][0]["id"]
        check("4 the list says Invited, with a way to cancel",
              [p for p in people_of(R).json()["people"] if p["name"] == "Ida"][0]["guest_id"] == gid)
        check("4 the other side's invitation is not shown", "Ida" not in people_of(B, "ida").text)
        r = do("post", top, f"guests/{gid}/cancel", R)
        check("4 cancelled: the seat is free and Join no longer works", r.status_code == 200
              and r.json()["hosting"][0]["seats_used"] == 0 and do("post", top, "join", H(ida)).status_code == 409
              and bell("citizen", ida.id, "guest_invite")[-1][1]["state"] == "closed", r.text)
        do("post", top, "invite", R, citizen_id=lee.id)
        row = db.query(ConversationGuest).filter_by(post_comment_id=top, citizen_id=lee.id).one()
        row.status_at = now - timedelta(days=14, minutes=1)
        db.commit()
        check("4 after 14 days it lapses: no seat held, no Join",
              seen(url, R, top)[0]["conversation"]["hosting"][0]["seats_used"] == 0
              and seen(url, H(lee), top)[0]["conversation"]["my_state"] is None
              and do("post", top, "join", H(lee)).status_code == 409)

        # ── 5. leaving and being removed ─────────────────────────────
        guests = {g["name"]: g["id"] for g in seen(url, B, top)[0]["conversation"]["hosting"][0]["guests"]}
        r = do("post", top, f"guests/{guests['Hal']}/remove", R)
        check("5 the other side can't remove a guest", r.status_code == 403, r.text)
        check("5 nor can an outsider", do("post", top, f"guests/{guests['Hal']}/remove", A).status_code == 403)
        r = do("post", top, f"guests/{guests['Hal']}/remove", B)
        _t, replies = seen(url, None, top)
        check("5 removed: no new replies, what they wrote stays with its label", r.status_code == 200
              and say(url, H(hal), "Wait", top).status_code == 403
              and any(x["citizen_id"] == hal.id and x["guest"]["how"] == "invited" for x in replies), replies)
        check("5 they replied, so the seat stays used", r.json()["hosting"][0]["seats_used"] == 1
              and r.json()["hosting"][0]["guests"] == [], r.text)
        read_bells()
        n = len(bell("citizen", hal.id))
        say(url, R, "Doors open at half past five", top)
        check("5 and they no longer hear about it", len(bell("citizen", hal.id)) == n)
        r = do("post", top, "invite", R, citizen_id=hal.id)
        do("post", top, "join", H(hal))
        mine = seen(url, B, top)[0]["conversation"]["hosting"][0]
        check("5 the other side may still bring them in, on its own seat, and the first stays used",
              r.status_code == 200 and mine["seats_used"] == 1
              and seen(url, R, top)[0]["conversation"]["hosting"][0]["seats_used"] == 1, mine)
        r = do("post", top, "leave", H(hal))
        check("5 leaving without a reply this time frees that seat", r.status_code == 200
              and seen(url, R, top)[0]["conversation"]["hosting"][0]["seats_used"] == 0
              and seen(url, B, top)[0]["conversation"]["hosting"][0]["seats_used"] == 1, r.text)
        ned = person("Ned")
        do("post", top, "ask", H(ned))
        gid = seen(url, B, top)[0]["conversation"]["hosting"][0]["requests"][0]["id"]
        do("post", top, f"guests/{gid}/accept", B)
        rid = say(url, H(ned), "Oops", top).json()["id"]
        c.delete(f"/api/pages/comments/{rid}", headers=H(ned))
        do("post", top, "leave", H(ned))
        check("5 deleting the reply first does not free the seat",
              seen(url, B, top)[0]["conversation"]["hosting"][0]["seats_used"] == 2)
        check("5 a guest who left is told they already asked",
              seen(url, H(ned), top)[0]["conversation"]["ask"] == "used"
              and do("post", top, "ask", H(ned)).status_code == 409)

        # ── 6. asking ────────────────────────────────────────────────
        post6 = rep_post(rep, "Road plan")
        url6 = f"/api/pages/posts/{post6.id}/comments"
        top6 = say(url6, B, "When?").json()["id"]
        say(url6, R, "May", top6)
        crowd = [person(f"Crowd {i}") for i in range(12)]
        read_bells()
        codes = [do("post", top6, "ask", H(p)).status_code for p in crowd[:11]]
        check("6 ten requests wait at most", codes == [200] * 10 + [409], codes)
        check("6 the eleventh is told why", seen(url6, H(crowd[11]), top6)[0]["conversation"]["ask"] == "busy")
        got = [(n, p) for n, p in bell("rep", rep.id, "guest_request") if n.read_at is None]
        check("6 ten requests are one bell row", len(got) == 1 and got[0][1]["count"] == 10, got)
        got = [(n, p) for n, p in bell("citizen", ben.id, "guest_request") if n.read_at is None]
        check("6 for each side", len(got) == 1 and got[0][1]["count"] == 10, got)
        r = do("post", top6, "withdraw", H(crowd[0]))
        check("6 withdrawn: gone from both lists and the count", r.status_code == 200 and r.json()["ask"] == "used"
              and len(seen(url6, R, top6)[0]["conversation"]["hosting"][0]["requests"]) == 9
              and bell("rep", rep.id, "guest_request")[-1][1]["count"] == 9, r.text)
        check("6 once per conversation", do("post", top6, "ask", H(crowd[0])).status_code == 409)
        check("6 a second tap is not a second request", do("post", top6, "ask", H(crowd[1])).status_code == 200
              and bell("rep", rep.id, "guest_request")[-1][1]["count"] == 9)
        row = db.query(ConversationGuest).filter_by(post_comment_id=top6, citizen_id=crowd[2].id).one()
        row.status_at = now - timedelta(days=15)
        db.commit()
        check("6 after 14 days a request lapses", do("post", top6, f"guests/{row.id}/accept", R).status_code == 409
              and seen(url6, H(crowd[2]), top6)[0]["conversation"]["my_state"] is None
              and bell("citizen", crowd[2].id) == [])
        reqs = seen(url6, R, top6)[0]["conversation"]["hosting"][0]["requests"]
        for q in reqs[:3]:
            do("post", top6, f"guests/{q['id']}/accept", R)
        for q in reqs[3:6]:
            do("post", top6, f"guests/{q['id']}/accept", B)
        check("6 six in: full for everyone, signed in or not",
              seen(url6, A, top6)[0]["conversation"]["ask"] == "full"
              and seen(url6, None, top6)[0]["conversation"]["ask"] == "full"
              and do("post", top6, "ask", A).status_code == 409)
        db.get(CitizenAccount, crowd[9].id).suspended_at = now
        db.commit()
        check("6 a suspended account's request is not shown to a side", "Crowd 9" not in
              c.get(url6, headers=R).text)

        # ── 7. who sees what ─────────────────────────────────────────
        public = c.get(url6).text
        outsider = c.get(url6, headers=A).text
        check("7 readers never see who asked, or a seat count",
              "Crowd 8" not in public and "Crowd 8" not in outsider and "seats_used" not in public
              and "seats_used" not in outsider)
        mine = seen(url6, R, top6)[0]["conversation"]["hosting"]
        check("7 a side sees its own guests only", len(mine) == 1 and mine[0]["side"] == "owner"
              and len(mine[0]["guests"]) == 3, mine)
        keys = set(mine[0]["guests"][0]) | set(mine[0]["requests"][0]) if mine[0]["requests"] else set()
        check("7 a name, their public comment here, and nothing else about the person",
              keys <= {"id", "citizen_id", "name", "comment"}, keys)
        both = fh.both(B, R)
        two = seen(url6, both, top6)[0]["conversation"]
        check("7 signed in as both sides: one box for each", [h["as_identity"] for h in two["hosting"]]
              == ["citizen", "rep"] and two["can_reply_as"] == ["citizen", "rep"], two)
        ana_rep = seen(url6, fh.both(A, R), top6)[0]["conversation"]
        check("7 the owner's own citizen account is not offered a seat", ana_rep["ask"] is None, ana_rep)
        r = do("post", top, "ask", fh.both(A, R))
        check("7 and can't ask for one", r.status_code == 409, r.text)
        check("7 an official signed in alone is told guests are citizens",
              seen(url, P, top)[0]["conversation"]["ask"] == "citizens_only"
              and do("post", top, "ask", P).status_code == 401)

        # ── 8. a citizen's poll: one owner's side ────────────────────
        poll8 = poll_about(rep2.official_id, ana)
        url8 = f"/api/citizen-polls/{poll8.id}/comments"
        top8 = say(url8, B, "Who staffs it?").json()["id"]
        say(url8, A, "Volunteers", top8)
        say(url8, P, "Two paid staff", top8)
        four = [person(f"Four {i}") for i in range(4)]
        read_bells()
        for p in four:
            do("poll", top8, "ask", H(p))
        check("8 the poll's creator and the official are both told",
              bell("citizen", ana.id, "guest_request")[-1][1]["count"] == 4
              and bell("rep", rep2.id, "guest_request")[-1][1]["count"] == 4)
        reqs = seen(url8, A, top8)[0]["conversation"]["hosting"][0]["requests"]
        codes = [do("poll", top8, f"guests/{reqs[i]['id']}/accept", h).status_code for i, h in
                 enumerate((A, P, A, P))]
        check("8 they share three seats", codes == [200, 200, 200, 409], codes)
        check("8 each sees the shared count", all(
            seen(url8, h, top8)[0]["conversation"]["hosting"][0]["seats_used"] == 3 for h in (A, P)))
        r = do("poll", top8, f"guests/{reqs[1]['id']}/remove", A)
        check("8 and either of them can remove a guest of that side", r.status_code == 200, r.text)
        db.get(Poll, poll8.id).archived_at = now
        db.commit()
        check("8 a closed poll takes no new guests", do("poll", top8, f"guests/{reqs[3]['id']}/accept", B)
              .status_code == 409 and seen(url8, H(four[3]), top8)[0]["conversation"]["my_state"] is None)

        # ── 9. notices ───────────────────────────────────────────────
        post9 = rep_post(rep, "Park hours")
        url9 = f"/api/pages/posts/{post9.id}/comments"
        top9 = say(url9, B, "Until when?").json()["id"]
        say(url9, R, "Ten", top9)
        olu = person("Olu")
        do("post", top9, "ask", H(olu))
        gid = seen(url9, R, top9)[0]["conversation"]["hosting"][0]["requests"][0]["id"]
        do("post", top9, f"guests/{gid}/accept", R)
        read_bells()
        say(url9, R, "Eleven on Fridays", top9)
        got = bell("citizen", olu.id, "reply")
        check("9 a guest who has not replied yet hears new replies", len(got) == 1
              and got[0][1]["relation"] == "conversation" and got[0][1]["count"] == 1
              and {p["token"] for p in PUSHES} == {f"tok-{ben.id}", f"tok-{olu.id}"}, (got, PUSHES))
        say(url9, B, "Even in winter?", top9)
        say(url9, R, "Yes", top9)
        got = bell("citizen", olu.id, "reply")
        check("9 unread replies share one row, newest on top", len(got) == 1 and got[0][1]["count"] == 3
              and got[0][1]["replier_name"] == "Rae Reply" and got[0][1]["preview"] == "Yes", got)
        mine = [p for p in PUSHES if p["token"] == f"tok-{olu.id}"]
        check("9 and the push says so", [p["title"] for p in mine] == ["3 new replies in your conversation"]
              and mine[0]["body"] == "Rae Reply: Yes" and mine[0]["data"]["conversation"] == f"post-{top9}", mine)
        unread = c.get("/api/notifications", headers=H(olu)).json()["unread_count"]
        check("9 the bell's number counts the conversation once", unread == 1, unread)
        read_bells()
        say(url9, B, "Thanks", top9)
        check("9 once read, the next reply is a new row", [p["count"] for _n, p in bell("citizen", olu.id, "reply")]
              == [3, 1])
        als.set_choice(db, db.get(CitizenAccount, ben.id), "replies", "off")
        pia = person("Pia")
        n = len(bell("citizen", ben.id))
        do("post", top9, "ask", H(pia))
        check("9 Replies off: no bell and no push, and the request still waits in the thread",
              len(bell("citizen", ben.id)) == n and not PUSHES
              and [q["name"] for q in seen(url9, B, top9)[0]["conversation"]["hosting"][0]["requests"]] == ["Pia"])
        als.set_choice(db, db.get(CitizenAccount, ben.id), "replies", "bell_push")
        r = c.patch("/api/alert-settings", json={"row": "guest_invites", "value": "off"}, headers=H(pia))
        check("9 the invitations switch", r.status_code == 200 and r.json()["guest_invites"] == "off"
              and c.get("/api/alert-settings", headers=A).json()["guest_invites"] == "anyone"
              and c.patch("/api/alert-settings", json={"row": "guest_invites", "value": "maybe"}, headers=H(pia))
              .status_code == 422, r.text)

        # ── 10. loading ──────────────────────────────────────────────
        rows = c.get(url9 + "?limit=1", headers=A).json()
        check("10 the limit counts comments, not the replies under them",
              [x["id"] for x in rows if not x["parent_comment_id"]] == [top9] and len(rows) == 6, len(rows))
        far = fh.make_citizen(db, "Far Away", "far@example.org", state="TX", district="TX-07", city="Houston")
        ftop = say(url9, B, "And parking?").json()["id"]
        say(url9, R, "Free", ftop)
        do("post", ftop, "ask", H(far))
        gid = seen(url9, R, ftop)[0]["conversation"]["hosting"][0]["requests"][0]["id"]
        do("post", ftop, f"guests/{gid}/accept", R)
        say(url9, H(far), "Not when I visited", ftop)
        _t, replies = seen(url9 + "?filter_by=my_district", A, ftop)
        check("10 From my district keeps replies from elsewhere under a comment from here", len(replies) == 2, replies)
        d = c.delete(f"/api/pages/comments/{ftop}", headers=B)
        t, replies = seen(url9, H(far), ftop)
        check("10 a deleted comment keeps its replies, with no name, words or place left", d.status_code == 204
              and t["deleted"] and t["body"] == "" and t["citizen_display_name"] == "" and t["citizen_id"] is None
              and t["scope_district"] is None and len(replies) == 2, t)
        check("10 and takes no new replies or guests", say(url9, R, "Still free", ftop).status_code == 404
              and do("post", ftop, "ask", A).status_code == 404 and t["conversation"]["can_reply_as"] == []
              and t["conversation"]["ask"] is None)
        ptop = say(f"/api/citizen-polls/{poll.id}/comments", B, "One more").json()["id"]
        say(f"/api/citizen-polls/{poll.id}/comments", A, "Go on", ptop)
        db.get(PollComment, ptop).ai_topic = "library budget"
        db.commit()
        c.delete(f"/api/citizen-polls/comments/{ptop}", headers=B)
        t, replies = seen(f"/api/citizen-polls/{poll.id}/comments", None, ptop)
        check("10 the same on a poll, its topic tag included", t["deleted"] and t["body"] == "" and t["ai_topic"] is None
              and len(replies) == 1, t)
        lone = say(url9, B, "Never mind").json()["id"]
        c.delete(f"/api/pages/comments/{lone}", headers=B)
        check("10 a deleted comment nobody answered is gone", lone not in [x["id"] for x in c.get(url9).json()])
        hid = db.get(PostComment, top9)
        hid.deleted_at, hid.hide_reason = now, "auto_hidden"
        db.commit()
        rows = c.get(url9, headers=B).json()
        check("10 a hidden comment takes its conversation with it",
              not [x for x in rows if x["id"] == top9 or x["parent_comment_id"] == top9], len(rows))

        # ── 11. an official who left ─────────────────────────────────
        gone_rep = fh.make_rep(db, "tst-off-leaves", "Lou Leaves", "lou@example.org")
        L = fh.rep_headers(gone_rep)
        post11 = rep_post(gone_rep, "Thank you all")
        url11 = f"/api/pages/posts/{post11.id}/comments"
        top11 = say(url11, B, "What next?").json()["id"]
        say(url11, L, "Teaching", top11)
        quin, rio = person("Quin"), person("Rio")
        for p in (quin, rio):
            do("post", top11, "ask", H(p))
        ids = {q["name"]: q["id"] for q in seen(url11, B, top11)[0]["conversation"]["hosting"][0]["requests"]}
        do("post", top11, f"guests/{ids['Quin']}/accept", B)
        fh.set_transition(c, db, page_id=gone_rep.official_id, page_kind="official", event="left_office",
                          event_on=fh.days(-1), display_name="Lou Leaves", office_label="State Senator")
        check("11 no new guests on either side", do("post", top11, f"guests/{ids['Rio']}/accept", B).status_code == 409
              and do("post", top11, "ask", A).status_code == 409
              and seen(url11, A, top11)[0]["conversation"]["ask"] is None)
        r = say(url11, H(quin), "Good luck", top11)
        check("11 a guest already in keeps talking", r.status_code == 201, r.text)
        mine = seen(url11, B, top11)[0]["conversation"]
        check("11 and their side can still remove them", mine["hosting"] and mine["hosting"][0]["requests"] == []
              and [g["name"] for g in mine["hosting"][0]["guests"]] == ["Quin"], mine)
        real = page_lifecycle.today_et
        page_lifecycle.today_et = lambda: real() + timedelta(days=400)
        try:
            r = say(url11, H(quin), "Still here", top11)
            t, replies = seen(url11, H(quin), top11)
            check("11 archived: read only", r.status_code == 403 and t["conversation"]["can_reply_as"] == []
                  and len(replies) == 2, r.text)
        finally:
            page_lifecycle.today_et = real

        # ── 12. the switch and the guard rails ───────────────────────
        url1, top1, cal, dee, eli, fay = first["post"]
        os.environ["GUEST_REPLIES_ENABLED"] = "false"
        try:
            t, replies = seen(url1, H(cal), top1)
            check("12 off: a guest can't reply, nobody can ask, and what was written stays labelled",
                  say(url1, H(cal), "Hello?", top1).status_code == 403
                  and do("post", top1, "ask", A).status_code == 409
                  and t["conversation"]["ask"] is None and t["conversation"]["my_state"] is None
                  and any((x["guest"] or {}).get("how") == "asked" for x in replies), t["conversation"])
            check("12 off: the two sides reply as before, with no guest box", say(url1, B, "Still here", top1)
                  .status_code == 201 and seen(url1, B, top1)[0]["conversation"]["hosting"] == []
                  and seen(url1, B, top1)[0]["conversation"]["can_reply_as"] == ["citizen"])
            check("12 off: no settings row", c.get("/api/alert-settings", headers=A).json()["guest_invites"] is None)
        finally:
            os.environ.pop("GUEST_REPLIES_ENABLED", None)
        check("12 on again: the guest is back in", say(url1, H(cal), "Back", top1).status_code == 201)
        no_csrf = {k: v for k, v in A.items() if k != "X-CSRF-Token"}
        check("12 signed out, and without the CSRF token",
              c.post(f"/api/conversations/post/{top}/ask").status_code in (401, 403)
              and c.post(f"/api/conversations/post/{top}/ask", headers=no_csrf).status_code == 403)
        slow()
        codes = [c.post(f"/api/conversations/post/{top}/ask", headers=H(cal)).status_code for _ in range(22)]
        check("12 asking has its own speed limit", codes[-1] == 429 and 429 not in codes[:20], codes)
        slow()
        check("12 a reply is not a conversation", do("post", replies[0]["id"], "ask", A)
              .status_code == 404
              and do("post", 10 ** 8, "ask", A).status_code == 404)
        from app.services.account_deletion import hard_delete_account
        before = db.query(ConversationGuest).filter_by(citizen_id=dee.id).count()
        dee_id = dee.id
        hard_delete_account(db, "citizen", db.get(CitizenAccount, dee_id))
        db.expire_all()
        check("12 deleting an account removes its places, and frees the seat", before == 1
              and db.query(ConversationGuest).filter_by(citizen_id=dee_id).count() == 0
              and seen(url1, B, top1)[0]["conversation"]["hosting"][0]["seats_used"] == 2)
        check("12 the reply rule is written once", convo.require_can_reply.__module__ == "app.services.conversations"
              and db.query(PollComment).count() > 0)

        # ── 13. finding people by name ───────────────────────────────
        post13 = rep_post(rep, "Library hours")
        url13 = f"/api/pages/posts/{post13.id}/comments"
        top13 = say(url13, B, "Open Sundays?").json()["id"]
        say(url13, R, "From May", top13)
        base13 = f"/api/conversations/post/{top13}/people"
        elsewhere = rep_post(rep2, "Another page")
        away = f"/api/pages/posts/{elsewhere.id}/comments"
        gone_post = rep_post(rep2, "Taken down later")
        names = {n: person(n) for n in (
            "Zoe Alvarez", "Zoé O'Brien", "Zoe Quiet", "Zoe Hidden", "Zoe Poller", "Zoe Shy", "Zoe Off", "Zoe Here",
            "Maria Zoeller", "Bozoe Clown", "Zoe Gone")}
        z = names.get
        far_zoe = db.get(CitizenAccount, z("Zoe Alvarez").id)
        far_zoe.state, far_zoe.congressional_district, far_zoe.city = "TX", "TX-07", "Houston"
        db.commit()
        for n in ("Zoe Alvarez", "Zoé O'Brien", "Zoe Shy", "Zoe Off", "Maria Zoeller", "Bozoe Clown"):
            say(away, H(z(n)), f"Written elsewhere by {n}")
        say(url13, H(z("Zoe Here")), "I work there")
        say(f"/api/pages/posts/{gone_post.id}/comments", H(z("Zoe Gone")), "On a post that is taken down")
        gone_post.deleted_at = now
        hid = say(away, H(z("Zoe Hidden")), "Hidden words").json()["id"]
        row = db.get(PostComment, hid)
        row.deleted_at, row.hide_reason = now, "admin_hidden"
        poll_about(None, z("Zoe Poller"))
        db.commit()
        for n, v in (("Zoe Shy", "commented"), ("Zoe Off", "off")):
            slow()
            r = c.patch("/api/alert-settings", json={"row": "guest_invites", "value": v}, headers=H(z(n)))
            check(f"13 the setting takes {v}", r.status_code == 200 and r.json()["guest_invites"] == v, r.text)

        def find(q, headers=B):
            r = people_of(headers, q, url=base13)
            return [p["name"] for p in r.json()["people"]], [p["name"] for p in r.json()["others"]], r.json()

        here, others, data = find("zoe")
        check("13 people who commented here come first, then anyone with something public",
              here == ["Zoe Here"] and set(others) == {"Zoe Alvarez", "Zoé O'Brien", "Zoe Poller", "Maria Zoeller"},
              (here, others))
        check("13 never someone who has not posted, was hidden or taken down, or said no",
              not {"Zoe Quiet", "Zoe Hidden", "Zoe Gone", "Zoe Shy", "Zoe Off"} & set(here + others), others)
        check("13 a word has to start with what was typed", "Bozoe Clown" not in others)
        info = {p["name"]: p for p in data["others"]}
        check("13 with the district their comments show, and no words from elsewhere",
              info["Zoe Alvarez"]["place"] == "TX-07" and info["Zoe Alvarez"]["comment"] is None
              and "Written elsewhere" not in json.dumps(data), info)
        for typed, want in (("alvarez zoe", ["Zoe Alvarez"]), ("obrien", ["Zoé O'Brien"]), ("ZOE O\u2019B", ["Zoé O'Brien"]),
                            ("zoealv", ["Zoe Alvarez"]), ("zoe quiet", []), ("%", []), ("z", []), ("ben back", []),
                            ("rae reply", [])):
            check(f"13 typing {typed!r}", find(typed)[1] == want, find(typed)[1])
        r = do("post", top13, "invite", B, citizen_id=z("Zoe Alvarez").id)
        check("13 someone found by name can be invited, and told", r.status_code == 200
              and [p["name"] for p in r.json()["hosting"][0]["invited"]] == ["Zoe Alvarez"]
              and [p["title"] for p in PUSHES] == ["Ben Back invited you to a conversation"], (r.text, PUSHES))
        check("13 the search then shows them as invited", [(p["invited"], p["guest_id"] is not None)
              for p in find("zoe alv")[2]["others"]] == [(True, True)])
        for n in ("Zoe Quiet", "Zoe Shy", "Zoe Off", "Zoe Hidden", "Zoe Gone"):
            r = do("post", top13, "invite", B, citizen_id=z(n).id)
            check(f"13 {n} can't be invited by guessing the number either", r.status_code == 409
                  and r.json()["detail"] == "They can't be invited to this conversation.", r.text)
        say(url13, H(z("Zoe Shy")), "Now I commented here")
        check("13 only where I commented: listed on a post they commented on", "Zoe Shy" in find("")[0]
              and do("post", top13, "invite", B, citizen_id=z("Zoe Shy").id).status_code == 200)
        check("13 the official can search the same way", find("zoe poller", R)[1] == ["Zoe Poller"])
        slow()
        codes = [c.post(base13, json={"q": "zoe"}, headers=B).status_code for _ in range(122)]
        check("13 searching has its own speed limit", codes[-1] == 429 and 429 not in codes[:120], codes[-3:])
        slow()
        no_csrf = {k: v for k, v in B.items() if k != "X-CSRF-Token"}
        check("13 and needs the CSRF token", c.post(base13, json={"q": "zoe"}, headers=no_csrf).status_code == 403)

        # What an asker wrote on the same post, for the side deciding.
        do("post", top13, "ask", H(z("Zoe Here")))
        do("post", top13, "ask", H(z("Maria Zoeller")))
        reqs = {q["name"]: q for q in seen(url13, B, top13)[0]["conversation"]["hosting"][0]["requests"]}
        check("13 a request shows the comment they wrote here, or that there is none",
              reqs["Zoe Here"]["comment"] == "I work there" and reqs["Maria Zoeller"]["comment"] is None, reqs)
        crowd13 = [person(f"Many {i:02d}") for i in range(60)]
        db.add_all([PostComment(post_id=post13.id, citizen_id=p.id, citizen_display_name=p.display_name,
                                body=f"Comment {i}") for i, p in enumerate(crowd13)])
        db.commit()
        here, _others, data = find("")
        check("13 a crowd: 50 at a time, and how many there are", len(here) == 50 and data["total"] == 61
              and here[0] == "Many 59", (len(here), data["total"], here[:2]))
        check("13 a search reaches the ones past the 50", find("many 03")[0] == ["Many 03"])

        # ── 14. who is in it, and the Conversations page ─────────────
        rep14 = fh.make_rep(db, "tst-off-mine", "Mia Office", "mia@example.org")
        cand14 = fh.make_candidate(db, "tst-cand-mine", "Cy Runs", "cy@example.org")
        M, CY = fh.rep_headers(rep14), fh.candidate_headers(cand14)
        wes, xan, yas, vic, uri = (person(n) for n in ("Wes Writes", "Xan Guest", "Yas Asks", "Vic Outside", "Uri Polls"))
        W, X, Y, V, U = (H(p) for p in (wes, xan, yas, vic, uri))

        def mine(headers, who="citizen", **q):
            r = c.get("/api/conversations/mine", params={"as_identity": who, **q}, headers=headers)
            return r.json() if r.status_code == 200 else r.status_code

        post14 = rep_post(rep14, "New bus route on Elm Street")
        url14 = f"/api/pages/posts/{post14.id}/comments"
        top14 = say(url14, W, "Does it stop at the library?").json()["id"]
        check("14 a comment nobody answered is not a conversation", mine(W)["conversations"] == []
              and seen(url14, None, top14)[0]["conversation"]["people"] == [])
        say(url14, M, "Yes, twice an hour", top14)
        check("14 once answered, it is on both sides' pages",
              [i["comment_id"] for i in mine(W)["conversations"]] == [top14]
              and [i["comment_id"] for i in mine(M, "rep")["conversations"]] == [top14]
              and mine(V)["conversations"] == [], mine(W))
        got = mine(W)["conversations"][0]
        check("14 with the post, the comment and the last reply", got["about"] == "New bus route on Elm Street"
              and got["comment"] == "Does it stop at the library?" and got["reply_count"] == 1
              and got["last_name"] == "Mia Office" and got["last_words"] == "Yes, twice an hour"
              and got["post_id"] == post14.id and got["official_id"] == rep14.official_id, got)
        say(url14, X, "I ride it every day")
        do("post", top14, "invite", W, citizen_id=xan.id)
        do("post", top14, "ask", Y)
        x = mine(X)
        check("14 an invitation waits on the page of the person invited", x["waiting"] == 1
              and [(i["comment_id"], i["conversation"]["my_by"]) for i in x["invitations"]] == [(top14, "Wes Writes")]
              and x["conversations"] == [] and x["requests"] == [], x)
        for who, h, kind in (("the commenter", W, "citizen"), ("the official", M, "rep")):
            got = mine(h, kind)
            check(f"14 a request waits on {who}'s", got["waiting"] == 1 and [i["comment_id"] for i in got["requests"]]
                  == [top14] and got["invitations"] == [] and got["asked"] == [], got)
        check("14 the person who asked sees their own request", [i["comment_id"] for i in mine(Y)["asked"]] == [top14]
              and mine(Y)["waiting"] == 0)
        people = seen(url14, None, top14)[0]["conversation"]["people"]
        check("14 a pending invitation or request is not shown to readers",
              [p["name"] for p in people] == ["Wes Writes", "Mia Office"], people)
        do("post", top14, "join", X)
        people = seen(url14, None, top14)[0]["conversation"]["people"]
        check("14 a guest who has not replied yet is listed, for anyone", [(p["name"], p["guest"]) for p in people]
              == [("Wes Writes", False), ("Mia Office", False), ("Xan Guest", True)]
              and people[1]["citizen_id"] is None and people[2]["citizen_id"] == xan.id, people)
        check("14 and has the conversation on their page", [i["comment_id"] for i in mine(X)["conversations"]] == [top14]
              and mine(X)["invitations"] == [] and mine(X)["waiting"] == 0)
        gid = seen(url14, M, top14)[0]["conversation"]["hosting"][0]["requests"][0]["id"]
        do("post", top14, f"guests/{gid}/not-now", M)
        check("14 Not now takes it off that side's page only", mine(M, "rep")["waiting"] == 0
              and mine(W)["waiting"] == 1 and len(mine(Y)["asked"]) == 1)
        say(url14, X, "The 8:15 is full", top14)
        do("post", top14, "leave", X)
        check("14 after leaving it is on neither the page nor the list, though the reply stays",
              mine(X)["conversations"] == [] and "Xan Guest" not in
              [p["name"] for p in seen(url14, None, top14)[0]["conversation"]["people"]]
              and any(q["citizen_id"] == xan.id for q in seen(url14, None, top14)[1]))

        # A candidate's post, a poll with no page, and the newest first.
        cpost14 = Post(official_id=cand14.candidate_id, author_candidate_id=cand14.id, body="My plan for parks",
                       created_at=now)
        db.add(cpost14)
        db.commit()
        curl14 = f"/api/pages/posts/{cpost14.id}/comments"
        ctop14 = say(curl14, W, "Which park first?").json()["id"]
        say(curl14, CY, "Riverside", ctop14)
        poll14 = poll_about(None, uri)
        purl14 = f"/api/citizen-polls/{poll14.id}/comments"
        ptop14 = say(purl14, W, "Only in summer").json()["id"]
        say(purl14, U, "Fair point", ptop14)
        stamp = {("post", ctop14): 1, ("poll", ptop14): 2}
        for (surface, cid), hours in stamp.items():
            model = PostComment if surface == "post" else PollComment
            db.query(model).filter(model.parent_comment_id == cid).update({"created_at": now + timedelta(hours=hours)})
        db.commit()
        got = mine(W)["conversations"]
        check("14 posts and polls together, newest reply first", [(i["surface"], i["comment_id"]) for i in got]
              == [("poll", ptop14), ("post", ctop14), ("post", top14)], got)
        check("14 a poll with no page has none", got[0]["official_id"] is None and got[0]["poll_id"] == poll14.id
              and got[0]["about"] == "Open the library on Sundays?")
        check("14 the candidate and the poll's creator have theirs",
              [i["comment_id"] for i in mine(CY, "candidate")["conversations"]] == [ctop14]
              and [(i["surface"], i["comment_id"]) for i in mine(U)["conversations"]] == [("poll", ptop14)])
        check("14 signed in as two accounts, each has its own page",
              [i["comment_id"] for i in mine(fh.both(U, M), "rep")["conversations"]] == [top14]
              and [i["comment_id"] for i in mine(fh.both(U, M))["conversations"]] == [ptop14])
        check("14 an account you are not signed in to is a 401", mine(W, "rep") == 401 and mine({}) == 401)
        r = c.get("/api/conversations/mine", headers=W)
        check("14 and it is never cached", "no-store" in r.headers.get("cache-control", ""), dict(r.headers))

        db.get(Poll, poll14.id).archived_at, db.get(Poll, poll14.id).archived_reason = now, "admin_hidden"
        db.get(Post, cpost14.id).deleted_at = now
        db.commit()
        check("14 a post or poll that was taken down takes its conversations off the page",
              [i["comment_id"] for i in mine(W)["conversations"]] == [top14])
        os.environ["GUEST_REPLIES_ENABLED"] = "false"
        try:
            off = mine(W)
            check("14 off: the conversations stay, with nothing about guests", off["waiting"] == 0
                  and off["requests"] == [] and [i["comment_id"] for i in off["conversations"]] == [top14]
                  and all(not p["guest"] for p in off["conversations"][0]["conversation"]["people"]), off)
        finally:
            os.environ.pop("GUEST_REPLIES_ENABLED", None)
        for i in range(23):
            t = PostComment(post_id=post14.id, citizen_id=vic.id, citizen_display_name="Vic Outside", body=f"Question {i}")
            db.add(t)
            db.commit()
            db.add(PostComment(post_id=post14.id, author_rep_id=rep14.id, citizen_display_name="Mia Office",
                               body=f"Answer {i}", parent_comment_id=t.id, created_at=now + timedelta(minutes=i)))
        db.commit()
        one = mine(V)
        two = mine(V, offset=one["next_offset"])
        words = [i["last_words"] for i in one["conversations"] + two["conversations"]]
        check("14 twenty at a time, none twice and none missed", len(one["conversations"]) == 20
              and two["next_offset"] is None and words == [f"Answer {i}" for i in range(22, -1, -1)], words)

    db.close()
    return check.exit_code()


if __name__ == "__main__":
    sys.exit(main())

"""Candidate page requests: "Running for office? Ask for your page".

Run:  cd backend && python3 tests/test_page_requests.py   (exit 0 = pass)

1. A good request is saved, cleaned up and emailed to every admin, with
   replies going to the candidate and their text escaped.
2. Bad input gets a plain message and saves nothing.
3. Asking again about the same race within a week saves and emails once;
   another race is a new request.
4. The hidden field: a bot gets the normal answer, nothing is saved.
5. A failed email leaves the request unsent, and the daily pass sends it
   once the provider is back. Never twice, and never while booting.
6. REPORT_NOTIFICATIONS_ENABLED=false does not silence page requests.
7. Requests over a year old are deleted, newer ones stay.
8. 5 requests per caller per hour, then 429.
9. The requester is not added to the mailing list.
"""
import os
import sys
import tempfile
from datetime import timedelta


def main() -> int:
    db_file = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    db_file.close()
    os.environ["DATABASE_URL"] = f"sqlite:///{db_file.name}"
    os.environ.setdefault("SESSION_SECRET", "test-secret-not-for-prod")
    os.environ.setdefault("ALLOWED_ORIGINS", "http://localhost:3000")
    os.environ["ADMIN_EMAILS"] = "one@example.org, two@example.org"
    os.environ["RESEND_API_KEY"] = "test-key"
    os.environ["REPORT_NOTIFICATIONS_ENABLED"] = "false"
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    import logging
    logging.disable(logging.CRITICAL)

    import app.main as m
    from fastapi.testclient import TestClient
    from app.db import SessionLocal
    from app.middleware import rate_limit
    from app.models.pages import CandidatePageRequest, CitizenWaitlist
    from app.services import maintenance, notifications, page_requests

    failures = []

    def check(cond, msg):
        if not cond:
            failures.append(msg)

    sent = []
    provider = {"status": 200}

    class Resp:
        text = ""

        def __init__(self, code):
            self.status_code = code

    def fake_post(url, json=None, headers=None, timeout=None):
        sent.append((url, json))
        return Resp(provider["status"])

    notifications.httpx.post = fake_post

    def rows():
        db = SessionLocal()
        try:
            return db.query(CandidatePageRequest).order_by(CandidatePageRequest.id).all()
        finally:
            db.close()

    good = {
        "name": "  Dana   Example ",
        "email": "Dana@Example.com",
        "office": "School board,\nseat 3",
        "state": "ky",
        "place": "Example County",
        "election": "November 2, 2027",
        "proof_url": "example.org/candidates",
        "note": "Hello <b>there</b>",
    }

    real_limit = rate_limit.PAGE_REQUEST_LIMIT
    rate_limit.PAGE_REQUEST_LIMIT = 1000

    with TestClient(m.app) as c:
        def post(**changes):
            c.cookies.clear()
            return c.post("/api/page-requests", json={**good, **changes})

        # 1. saved, cleaned and emailed
        r = post()
        check(r.status_code == 200 and r.json() == {"ok": True}, f"good request: {r.status_code} {r.text}")
        saved = rows()
        check(len(saved) == 1, f"one row saved, got {len(saved)}")
        row = saved[0]
        check(row.name == "Dana Example", f"name cleaned: {row.name!r}")
        check(row.email == "dana@example.com", f"email lower case: {row.email!r}")
        check(row.office == "School board, seat 3", f"office on one line: {row.office!r}")
        check(row.state == "KY", f"state code: {row.state!r}")
        check(row.proof_url == "https://example.org/candidates", f"link gets a scheme: {row.proof_url!r}")
        check(row.notified_at is not None, "marked as emailed")
        check([j["to"] for _, j in sent] == [["one@example.org"], ["two@example.org"]],
              f"every admin gets one email: {[j['to'] for _, j in sent]}")
        mail = sent[0][1]
        check(mail["reply_to"] == "dana@example.com", f"reply goes to the candidate: {mail.get('reply_to')!r}")
        check("\n" not in mail["subject"] and "School board, seat 3, Example County, KY" in mail["subject"],
              f"subject: {mail['subject']!r}")
        check("&lt;b&gt;there&lt;/b&gt;" in mail["html"] and "<b>there" not in mail["html"], "note is escaped")
        check("party" not in (mail["html"] + mail["text"]).lower(), "the email never mentions a party")

        # 9. no mailing list
        db = SessionLocal()
        check(db.query(CitizenWaitlist).count() == 0, "not added to the waitlist")
        db.close()
        check(all(url == "https://api.resend.com/emails" for url, _ in sent), f"only the admin email goes out: {[u for u, _ in sent]}")

        # 2. bad input
        for changes, words in (
            ({"email": "x2@example.com", "state": "ZZ"}, "state"),
            ({"email": "x2@example.com", "proof_url": "javascript:alert(1)"}, "link"),
            ({"email": "x2@example.com", "proof_url": "ftp://example.org/x"}, "link"),
            ({"email": "x2@example.com", "proof_url": "not a link"}, "link"),
            ({"email": "x2@example.com", "proof_url": "https://[bad"}, "link"),
            ({"email": "x2@example.com", "name": " \n "}, None),
            ({"email": "x2@example.com", "office": "\t\t\t"}, "office"),
            ({"email": "nope"}, None),
            ({"email": "x2@example.com", "note": "x" * 1001}, None),
        ):
            r = post(**changes)
            check(r.status_code == 422, f"{changes} should be refused, got {r.status_code}")
            if words:
                check(words in str(r.json().get("detail")), f"{changes}: message {r.text}")
        check(len(rows()) == 1, "refused requests are not saved")

        # 3. repeats
        n = len(sent)
        r = post(office="school board, SEAT 3", note="again")
        check(r.status_code == 200 and len(rows()) == 1 and len(sent) == n, "same race within a week is saved once")
        r = post(office="Mayor")
        check(r.status_code == 200 and len(rows()) == 2, "another race is a new request")
        db = SessionLocal()
        db.query(CandidatePageRequest).filter_by(office="Mayor").update(
            {"created_at": page_requests._now() - timedelta(days=8)})
        db.commit()
        db.close()
        post(office="Mayor")
        check(len(rows()) == 3, "after a week they can ask again")

        # 4. hidden field
        n = len(sent)
        r = post(email="bot@example.com", website="https://spam.example")
        check(r.status_code == 200 and r.json() == {"ok": True}, "a bot gets the normal answer")
        check(len(rows()) == 3 and len(sent) == n, "nothing saved or sent for a bot")

        # 5. provider down, then back
        provider["status"] = 500
        r = post(email="later@example.com")
        check(r.status_code == 200, "the candidate still gets a normal answer")
        check(rows()[-1].notified_at is None, "a failed email leaves the request unsent")
        n = len(sent)
        check(page_requests.send_unsent_page_requests() == 0, "still down: nothing marked as sent")
        provider["status"] = 200
        n = len(sent)
        maintenance.run_retention_jobs()
        check(len(sent) == n and rows()[-1].notified_at is None, "the jobs that also run at boot send no email")
        check(page_requests.send_unsent_page_requests() == 1, "sent once the provider is back")
        check(rows()[-1].notified_at is not None, "and marked as sent")
        n = len(sent)
        page_requests.send_unsent_page_requests()
        page_requests.deliver_page_request(rows()[-1].id)
        check(len(sent) == n, "a request is never emailed twice")

        # No admin address: kept for later, not lost
        os.environ["ADMIN_EMAILS"] = ""
        post(email="noadmin@example.com")
        check(rows()[-1].notified_at is None, "no admin address: the request waits")
        os.environ["ADMIN_EMAILS"] = "one@example.org"

        # 7. retention
        db = SessionLocal()
        first = db.query(CandidatePageRequest).order_by(CandidatePageRequest.id).first()
        first.created_at = page_requests._now() - timedelta(days=366)
        first_id = first.id
        db.commit()
        before = db.query(CandidatePageRequest).count()
        db.close()
        maintenance.run_retention_jobs()
        after = rows()
        check(len(after) == before - 1 and first_id not in [r.id for r in after],
              "only the request over a year old is deleted")

        # 8. rate limit
        rate_limit.PAGE_REQUEST_LIMIT = real_limit
        rate_limit.PAGE_REQUEST_WINDOW = 3600.0
        codes = [post(email=f"r{i}@example.com").status_code for i in range(7)]
        check(429 in codes, f"the limit applies: {codes}")
        last = post(email="r9@example.com")
        check(last.status_code == 429 and "Try again in an hour" in last.json()["detail"], f"message: {last.text}")

    if failures:
        print("FAIL")
        for f in failures:
            print(" -", f)
        return 1
    print("ok: candidate page requests")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

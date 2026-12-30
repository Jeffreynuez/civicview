"""Elections after the current cycle: <state>/elections_2027.json.

Run:  cd backend && python3 tests/test_later_elections.py   (exit 0 = pass)

1. Kentucky, Louisiana and Mississippi send their 2027 elections beside
   the 2026 one, on the state payload and on a voter's own ballot.
2. The 2027 races name an office and say when candidates file, and list
   nobody: no certified list exists yet.
3. The 2026 file is untouched by it: same cycle, same races, and a former
   candidate's page still says 2026.
4. Reminders for 2027 come from the same rules: the right days, official
   sources, neutral words, and Kentucky's party-change date is shown but
   never sent.
5. A state without a later file sends an empty list.
6. The citizen dashboard's upcoming dates read the later file too.
"""
import os
import re
import sys
import tempfile
from datetime import date


def main() -> int:
    db_file = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    db_file.close()
    os.environ["DATABASE_URL"] = f"sqlite:///{db_file.name}"
    os.environ.setdefault("SESSION_SECRET", "test-secret-not-for-prod")
    os.environ.setdefault("ALLOWED_ORIGINS", "http://localhost:3000")
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    import logging
    logging.disable(logging.WARNING)

    import app.main as m
    from fastapi.testclient import TestClient
    from app.routers import activity
    from app.services import election_reminders as er
    from app.services import page_lifecycle

    failures = []

    def check(cond, msg):
        if not cond:
            failures.append(msg)

    want = {
        "KY": {"primary": "2027-05-18", "general": "2027-11-02", "races": 6},
        "LA": {"primary": "2027-10-09", "general": "2027-11-20", "races": 7},
        "MS": {"primary": "2027-08-03", "general": "2027-11-02", "races": 8},
    }
    with TestClient(m.app) as c:
        for state, exp in want.items():
            full = c.get(f"/api/elections/{state}").json()
            mine = c.get(f"/api/elections/{state}/ballot", params={"congressional_district": "1"}).json()
            check(full["cycle"] == "2026" and full["races"], f"{state}: the 2026 election is still there")
            for label, body in (("state", full), ("ballot", mine)):
                later = body.get("later_elections") or []
                check([x["cycle"] for x in later] == ["2027"], f"{state} {label}: one later cycle, 2027")
                if not later:
                    continue
                doc = later[0]
                check(doc["key_dates"]["primary"] == exp["primary"], f"{state} {label}: primary date")
                check(doc["key_dates"]["general"] == exp["general"], f"{state} {label}: general date")
                check(set(doc["key_date_sources"]) == set(doc["key_dates"]), f"{state} {label}: every date has a source")
                check(len(doc["races"]) == exp["races"], f"{state} {label}: {len(doc['races'])} races")
                for r in doc["races"]:
                    check(not r["general_candidates"] and not r["primary_candidates"], f"{r['id']}: nobody listed")
                    check("2027" in r["candidates_note"], f"{r['id']}: says when candidates file")
                    check(not r["general_roster_unverified"], f"{r['id']}: no roster warning on an empty list")
                check("later_elections" not in doc, f"{state} {label}: not nested")
        check(c.get("/api/elections/KY").json()["later_elections"][0]["closed_primary_note"], "Kentucky's own closed-primary rule")
        check(c.get("/api/elections/OH").json()["later_elections"] == [], "a state without a later file")

    check(page_lifecycle._election_years().get("KY") == "2026", "former candidates' pages keep 2026")

    reminders = {r.id: r for r in er.build_schedule(today=date(2026, 12, 30)).reminders}
    check(set(r.state for r in reminders.values()) == set(want), f"states ahead: {sorted({r.state for r in reminders.values()})}")
    for rid, day in {
        "ky-2027-05-18-registration-3d": "2027-04-16",
        "ky-2027-05-18-registration-1d": "2027-04-18",
        "ky-2027-05-18-early-voting-1d": "2027-05-12",
        "ky-2027-05-18-election-day-1d": "2027-05-17",
        "la-2027-10-09-registration-3d": "2027-09-15",
        "la-2027-11-20-election-day-1d": "2027-11-19",
        "ms-2027-08-03-registration-1d": "2027-07-05",
        "ms-2027-08-31-election-day-1d": "2027-08-30",
        "ms-2027-11-02-election-day-1d": "2027-11-01",
    }.items():
        r = reminders.get(rid)
        check(r is not None and r.send_on.isoformat() == day, f"{rid} goes out on {day}: {r and r.send_on}")
    check("7 a.m. to 8 p.m." in reminders["la-2027-10-09-election-day-1d"].body, "Louisiana's Saturday poll hours")
    check("September 8" in reminders["la-2027-10-09-registration-3d"].body, "Louisiana's earlier mail deadline is named")
    texts = " ".join(r.title + " " + r.body for r in reminders.values())
    check(not re.search("[\u2013\u2014]", texts), "no em or en dashes")
    check(not re.search(r"\b(Republican|Democrat|Democratic|candidate|party)\b", texts, re.I), "neutral words")
    check(not any("party_change" in r.date_key for r in reminders.values()), "the party-change date is not a reminder")

    titles = [i.title for i in activity._deadline_items("KY")]
    today = er.today_et()
    if today <= date(2027, 4, 19):
        check(any("registration" in t.lower() for t in titles), f"the dashboard lists Kentucky's 2027 dates: {titles}")
    check(activity._deadline_items("ZZ") == [], "an unknown state")

    if failures:
        print("FAIL")
        for f in failures:
            print(" -", f)
        return 1
    print("ok: later elections")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

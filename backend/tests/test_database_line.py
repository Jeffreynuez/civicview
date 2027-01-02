"""Requests line up for the database instead of blocking each other (2027-01-01).

Run:  cd backend && python3 tests/test_database_line.py   (exit 0 = pass)

  1. Many more requests at once than there are connections: all of them
     finish, and no more than the allowed number use the database at the
     same moment. The same crowd with a plain session and no line fails,
     so the test really does set up the case the line is for.
  2. A request that waits too long gets a 503 with a plain sentence and
     Retry-After, and its place is not lost for the next one.
  3. A turn is given back after an error in the endpoint, after an
     HTTPException, and after the request is cancelled.
  4. An endpoint that does not use the database, /healthz among them,
     answers while every turn is taken.
  5. The pool has a connection for every turn plus some to spare, and the
     two sizes leave room for the two copies of the API during a deploy.
  6. No async endpoint waits on something else before its turn is used:
     the ones that call Congress.gov or a geocoder first must not take
     get_db (a turn held through that wait would stall everyone else).
"""
import ast
import asyncio
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

_failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  [{detail}]"))
    if not cond:
        _failures.append(name)


def main() -> int:
    db_file = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    db_file.close()
    os.environ["DATABASE_URL"] = f"sqlite:///{db_file.name}"
    os.environ.setdefault("SESSION_SECRET", "test-secret-not-for-prod-" + "x" * 32)
    os.environ["CIVICVIEW_SKIP_LEGISLATORS_FETCH"] = "1"
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    import logging
    logging.disable(logging.CRITICAL)

    import httpx
    from fastapi import Depends, FastAPI, HTTPException
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker

    from app import db as dbmod
    import app.main

    real_slots, real_extra = dbmod.REQUEST_DB_SLOTS, dbmod.EXTRA_DB_CONNECTIONS

    # A small copy of production's shape: 4 turns, 4 connections, none to
    # spare, and a pool that gives up after 2 seconds instead of 30.
    small = create_engine(f"sqlite:///{db_file.name}", connect_args={"check_same_thread": False},
                          pool_size=4, max_overflow=0, pool_timeout=2)
    dbmod.SessionLocal = sessionmaker(bind=small, autoflush=False, autocommit=False)
    dbmod.REQUEST_DB_SLOTS = 4

    lock = threading.Lock()
    inside, most = [0], [0]

    def plain_session():
        """What get_db was before: a session, and no line."""
        s = dbmod.SessionLocal()
        try:
            yield s
        finally:
            s.close()

    def build(session_dep):
        api = FastAPI()

        # Like most endpoints: who is asking is read first, in its own
        # step, and the connection is kept until the request is over.
        def viewer(db=Depends(session_dep)):
            db.execute(text("select 1"))
            with lock:
                inside[0] += 1
                most[0] = max(most[0], inside[0])
            time.sleep(0.005)
            return db

        @api.get("/read")
        def read(db=Depends(session_dep), _v=Depends(viewer)):
            db.execute(text("select 1"))
            time.sleep(0.005)
            with lock:
                inside[0] -= 1
            return {"ok": True}

        @api.get("/broken")
        def broken(db=Depends(session_dep)):
            db.execute(text("select 1"))
            raise RuntimeError("boom")

        @api.get("/refused")
        def refused(db=Depends(session_dep)):
            raise HTTPException(status_code=403, detail="no")

        @api.get("/slow")
        async def slow(db=Depends(session_dep)):
            db.execute(text("select 1"))
            await asyncio.sleep(30)

        @api.get("/no-database")
        def no_database():
            return {"ok": True}

        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=api, raise_app_exceptions=False),
            base_url="http://test", timeout=60)

    async def crowd(client, n):
        inside[0] = most[0] = 0
        answers = await asyncio.gather(*(client.get("/read") for _ in range(n)))
        return [a.status_code for a in answers]

    def free():
        return dbmod._turns()._value

    async def line():
        async with build(dbmod.get_db) as client:
            codes = await crowd(client, 200)
            check("200 requests at once with 4 connections all finish", codes == [200] * 200,
                  {c: codes.count(c) for c in set(codes)})
            check("no more than 4 of them use the database at once", 1 <= most[0] <= 4, most[0])
            check("every turn is given back", free() == 4, free())
            check("every connection is given back", small.pool.checkedout() == 0, small.pool.status())

            codes = [(await client.get(p)).status_code for p in ("/broken", "/refused") for _ in range(6)]
            check("errors reach the caller as before", codes == [500] * 6 + [403] * 6, codes)
            check("a turn is given back after an error", free() == 4, free())

            # Take every turn with slow requests.
            slow = [asyncio.create_task(client.get("/slow")) for _ in range(4)]
            while free():
                await asyncio.sleep(0.01)
            r = await asyncio.wait_for(client.get("/no-database"), 2)
            check("an endpoint without the database answers while every turn is taken",
                  r.status_code == 200, r.status_code)
            transport = httpx.ASGITransport(app=app.main.app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as real:
                r = await asyncio.wait_for(real.get("/healthz"), 5)
            check("/healthz answers while every turn is taken", r.status_code == 200, r.status_code)

            dbmod.DB_TURN_WAIT_SECONDS = 0.2
            r = await client.get("/read")
            check("a request that waits too long gets a 503", r.status_code == 503, r.status_code)
            check("the 503 says why, in plain words", r.json().get("detail") == dbmod.DB_BUSY_DETAIL, r.text)
            check("the 503 says when to try again", r.headers.get("retry-after") == "5", dict(r.headers))
            dbmod.DB_TURN_WAIT_SECONDS = 20.0

            waiting = asyncio.create_task(client.get("/read"))
            gone = asyncio.create_task(client.get("/read"))
            await asyncio.sleep(0.05)
            gone.cancel()
            for t in slow:
                t.cancel()
            await asyncio.gather(gone, *slow, return_exceptions=True)
            check("the next in line goes ahead when requests are cancelled",
                  (await asyncio.wait_for(waiting, 5)).status_code == 200)
            check("cancelled requests give back their turns", free() == 4, free())
            check("and their connections", small.pool.checkedout() == 0, small.pool.status())

    async def no_line():
        async with build(plain_session) as client:
            codes = await crowd(client, 200)
            check("without the line the same crowd fails (the case this is for)",
                  500 in codes, {c: codes.count(c) for c in set(codes)})

    asyncio.run(line())
    asyncio.run(line())  # a second event loop gets a line of its own
    asyncio.run(no_line())

    check("the pool has a connection for every turn",
          dbmod.engine.pool.size() == real_slots, dbmod.engine.pool.size())
    check("and some to spare for background work", real_extra >= 5, real_extra)
    check("two copies of the API fit in the database's connection limit",
          2 * (real_slots + real_extra) <= 80, 2 * (real_slots + real_extra))

    # The endpoints that wait on an outside service before they read.
    routers = Path(__file__).resolve().parent.parent / "app" / "routers"
    late = []
    for path in sorted(routers.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.AsyncFunctionDef) or "get_db" not in ast.unparse(node.args):
                continue
            reads = [n.lineno for stmt in node.body for n in ast.walk(stmt)
                     if isinstance(n, ast.Name) and n.id == "db"]
            # A wait that is handed the session is the database work itself.
            waits = [n.lineno for stmt in node.body for n in ast.walk(stmt) if isinstance(n, ast.Await)
                     and not any(isinstance(x, ast.Name) and x.id == "db" for x in ast.walk(n))]
            # Reading the request body is the one wait that is not an
            # outside service (Stripe's webhook needs the raw bytes).
            source = path.read_text(encoding="utf-8").splitlines()
            waits = [w for w in waits if "await request.body()" not in source[w - 1]]
            if waits and reads and min(waits) < min(reads):
                late.append(f"{path.name}:{node.name}")
    check("no endpoint holds a turn while it waits on an outside service first", not late, late)

    os.unlink(db_file.name)
    print(f"\n{len(_failures)} failure(s)" if _failures else "\nall passed")
    return 1 if _failures else 0


if __name__ == "__main__":
    sys.exit(main())

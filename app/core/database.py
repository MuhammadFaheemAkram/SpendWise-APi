"""
Database connection setup (SYNCHRONOUS).

Three important objects:

1. `engine`        - knows how to reach PostgreSQL and keeps a POOL of open
                     connections that requests borrow and give back.
2. `SessionLocal`  - a factory that creates `Session` objects. A Session is a
                     "unit of work": load / add / change objects, then commit.
3. `get_db()`      - FastAPI dependency: one Session per request, always closed.

SYNC vs ASYNC - why sync is fine here
-------------------------------------
Our endpoints are plain `def` functions. FastAPI runs each one in a worker
thread from a thread pool (about 40 threads by default), so many users are
served AT THE SAME TIME - request 2 does not wait for request 1 to finish.
A waiting request simply occupies one thread while PostgreSQL answers.

Async (`async def` + AsyncSession) avoids that one-thread-per-waiting-request
cost and scales further, but adds rules (await everywhere, no lazy loading).
We keep this project synchronous to focus on backend concepts, and switch to
async in a later project. See docs/LEARNING_NOTES.md.

Android analogy: engine + SessionLocal ~ Room database builder,
Session ~ one `withTransaction { }` block.
"""

from collections.abc import Generator

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings

# CONNECTION POOL SIZE - a real bug found while load-testing Phase 1
# -------------------------------------------------------------------
# SQLAlchemy's default pool is 5 connections + 10 overflow = 15, but FastAPI
# runs sync endpoints on 40 threads. Under a burst of 200 requests:
#   1. 40 threads start requests; 15 get a connection, 25 wait for one.
#   2. A request gives its connection back when get_db() closes the session,
#      but that cleanup ALSO needs a free worker thread - and all 40 are busy
#      waiting for connections.
#   3. Deadlock until pool_timeout (30 s) fires -> "QueuePool limit ... reached".
# Rule: pool_size + max_overflow >= number of worker threads (40), so a thread
# never waits for a connection. pool_timeout=10 makes any misconfiguration fail fast.
#
# pool_pre_ping=True: check a pooled connection is still alive before using it.
#
# TIME ZONE = UTC (a bug found by a Phase 3 test)
# -----------------------------------------------
# A TIMESTAMPTZ is stored as one exact moment, but PostgreSQL DISPLAYS it in
# the connection's time zone, which defaults to the server machine's zone.
# A transaction saved as 12:00Z came back as 17:00+05:00 on a Mac in Pakistan:
# the same moment, but the API output depended on where the server runs.
# "options=-c timezone=UTC" makes every connection talk UTC, so the API always
# answers in UTC ("...Z"), and the app converts to the user's local time.
def create_db_engine(database_url: str) -> Engine:
    """Engine factory shared by the app and the tests, so both behave the same."""
    return create_engine(
        database_url,
        echo=settings.sql_echo,
        pool_pre_ping=True,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_timeout=10,
        connect_args={"options": "-c timezone=UTC"},
    )


engine = create_db_engine(settings.database_url)

# autoflush=False      -> SQL is sent only when WE call flush()/commit().
# expire_on_commit=False -> objects keep their values after commit(), so we
#                         can still return them without re-loading.
SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    expire_on_commit=False,
)


def get_db() -> Generator[Session, None, None]:
    """
    One database session for ONE request.

    `with` opens the session and GUARANTEES it is closed afterwards (connection
    returned to the pool), even if the endpoint raised an error. `yield` hands
    the session to the endpoint while the request runs.
    """
    with SessionLocal() as session:
        yield session

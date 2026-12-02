import database
import pytest
# ruleid: tests-sessionlocal-bound-at-import
from database import SessionLocal
# ruleid: tests-sessionlocal-bound-at-import
from database import SessionLocal as Session
# ruleid: tests-sessionlocal-bound-at-import
from database import get_db, SessionLocal
# ruleid: tests-sessionlocal-bound-at-import
factory = database.SessionLocal

# ok: tests-sessionlocal-bound-at-import
from database import get_db


async def test_inside_a_test():
    # ok: tests-sessionlocal-bound-at-import
    from database import SessionLocal

    async with SessionLocal() as db:
        await db.execute("SELECT 1")


async def helper():
    # ok: tests-sessionlocal-bound-at-import
    make = database.SessionLocal
    async with database.SessionLocal() as db:
        return make, db


class TestGroup:
    def test_method(self):
        # ok: tests-sessionlocal-bound-at-import
        from database import SessionLocal

        return SessionLocal


@pytest.mark.anyio
async def test_decorated():
    # ok: tests-sessionlocal-bound-at-import
    from database import SessionLocal

    return SessionLocal


@pytest.fixture
def factory_fixture():
    # ok: tests-sessionlocal-bound-at-import
    return database.SessionLocal

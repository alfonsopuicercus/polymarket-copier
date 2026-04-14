import pytest

from copier.db import DB


@pytest.fixture
def tmp_db(tmp_path):
    db_path = str(tmp_path / "test.db")
    db = DB(db_path)
    yield db
    db.close()

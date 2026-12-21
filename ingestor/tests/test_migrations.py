from gridtrap_ingestor.store import load_migrations


def test_migrations_are_packaged_and_ordered():
    migrations = load_migrations()
    assert [m.version for m in migrations] == sorted(m.version for m in migrations)
    assert migrations[0].version == 1
    assert "GEOGRAPHY(Point, 4326)" in migrations[0].sql
    assert "USING GIST (location)" in migrations[0].sql

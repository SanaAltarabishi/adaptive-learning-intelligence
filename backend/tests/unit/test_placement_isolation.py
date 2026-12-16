from app.repositories.content_repo import ContentRepo


class Cur:
    def fetchall(self):
        return []

    def fetchone(self):
        return None


class SpyPool:
    def __init__(self):
        self.calls = []

    def connection(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        self.calls.append((sql, params))
        return Cur()


def test_probe_questions_and_chunks_are_looked_up_by_concept_only():
    pool = SpyPool()
    repo = ContentRepo(pool)
    repo.concept_chunks("concept-1")
    repo.concepts_missing_probe_questions(["concept-1"], 2)
    repo.placement_level_for_concept("concept-1")
    chunk_sql, chunk_params = pool.calls[0]
    assert "concept_id=%s" in chunk_sql and chunk_params[0] == "concept-1"
    for sql, params in pool.calls[1:]:
        assert "concept" in sql and any("concept-1" in (p if isinstance(p, list) else [p])
                                        for p in params)


def test_the_owner_score_is_read_from_the_owners_own_results_only():
    pool = SpyPool()
    ContentRepo(pool).placement_level_for_concept("c")
    sql, _ = pool.calls[0]
    assert "co.owner_id = r.user_id" in sql


def test_save_roadmap_writes_everything_in_two_statements():
    from types import SimpleNamespace

    class Cur:
        def __init__(self, rows):
            self.rows = rows

        def fetchall(self):
            return self.rows

    class Pool:
        def __init__(self):
            self.sql = []

        def connection(self):
            return self

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def transaction(self):
            return self

        def execute(self, sql, params=None):
            self.sql.append((sql, params))
            if "into concepts" in sql:
                return Cur([{"id": "id-a", "name": "A"}, {"id": "id-b", "name": "B"}])
            return Cur([])

    pool = Pool()
    drafts = [SimpleNamespace(name="A", description="da", prerequisites=[]),
              SimpleNamespace(name="B", description="db", prerequisites=["A", "A", "B", "ghost"]),
              SimpleNamespace(name="A", description="dup", prerequisites=[])]
    ids = ContentRepo(pool).save_roadmap("course", drafts)
    assert ids == {"A": "id-a", "B": "id-b"}
    assert len(pool.sql) == 2                                    # not one query per concept/edge
    assert pool.sql[0][1][1] == ["A", "B"] and pool.sql[0][1][2] == ["da", "db"]
    assert pool.sql[1][1] == (["id-b"], ["id-a"])                # one edge: duplicates/self/unknown dropped

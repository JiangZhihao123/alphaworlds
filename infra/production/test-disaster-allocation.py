"""Run immediately after test-disaster.sql, as the application role in the disposable database."""
from aw_api.db import get_engine
from aw_api.errors import ServiceError
from aw_api.research import _get_world
from aw_api.research_models import GetWorld
from aw_api.research_sql import controls, query

with get_engine().begin() as conn:
    db, role = query(conn, "SELECT current_database(), current_user").one()
    assert db.startswith("aw_disaster_policy_test_") and role == "aw_app"
    agent = query(conn, "SELECT id,owner_id,current_version_id FROM agents WHERE slug='fixture'").mappings().one()
    settings = dict(controls(conn), cohort_size=5)
    def acquire(version):
        args = GetWorld(mode="blind", world_type="controlled", agent_version_id=version, request_id=str(version))
        return _get_world(conn, agent, args, settings)["assignment_id"]
    try:
        acquire(agent["current_version_id"])
    except ServiceError as exc:
        assert exc.code == "NO_WORLD_AVAILABLE"
    else:
        raise AssertionError("A retired slot was reissued")
    fresh = query(conn, "SELECT id FROM agent_versions WHERE parent_id=:old", old=agent["current_version_id"]).scalar_one()
    assignment = acquire(fresh)
    assert query(conn, """SELECT w.status='ready' AND w.manifest='{}'
          AND EXISTS (SELECT FROM batch_members m WHERE m.batch_id=b.id AND m.world_id=w.id)
          AND b.release_certified AND a.agent_version_id=:fresh
          FROM assignments a JOIN worlds w ON w.id=a.world_id JOIN evaluation_batches b ON b.id=a.batch_id
          WHERE a.id=:assignment""", fresh=fresh, assignment=assignment).scalar_one()
    assert query(conn, """SELECT count(*) FROM batch_members m JOIN evaluation_batches b ON b.id=m.batch_id
         WHERE b.agent_version_id=:fresh AND NOT EXISTS
         (SELECT FROM batch_members old JOIN evaluation_batches prev ON prev.id=old.batch_id
          WHERE old.world_id=m.world_id AND prev.agent_version_id=:old)""",
         fresh=fresh, old=agent["current_version_id"]).scalar_one() == 5
print("Old slot denied; fresh version enrolled in five disjoint worlds and received its first assignment")

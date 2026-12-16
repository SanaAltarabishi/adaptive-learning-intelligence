import json

from app.core.errors import ConflictError, NotFoundError


class LearningPlanRepo:
    def __init__(self, pool) -> None:
        self._pool = pool

    def current(self, user_id: str, course_id: str) -> dict | None:
        with self._pool.connection() as c:
            row = c.execute(
                "select p.id::text as id, p.status, p.reason, p.goal, p.daily_minutes, p.plan "
                "from learning_plans p join courses co on co.id=p.course_id "
                "where p.user_id=%s and p.course_id=%s and co.owner_id=%s "
                "and p.status in ('active','draft') "
                "order by p.created_at desc limit 1",
                (user_id, course_id, user_id),
            ).fetchone()
        return dict(row) if row else None

    def has_active(self, user_id: str, course_id: str) -> bool:
        with self._pool.connection() as c:
            row = c.execute(
                "select 1 from learning_plans p "
                "join courses co on co.id=p.course_id "
                "where p.user_id=%s and p.course_id=%s and co.owner_id=%s "
                "and p.status='active' limit 1",
                (user_id, course_id, user_id),
            ).fetchone()
        return row is not None

    def count_today(self, user_id: str, course_id: str) -> int:
        with self._pool.connection() as c:
            row = c.execute(
                "select count(*) as n from learning_plans "
                "where user_id=%s and course_id=%s and created_at >= current_date",
                (user_id, course_id),
            ).fetchone()
        return int(row["n"])

    def create_draft(
        self,
        user_id: str,
        course_id: str,
        reason: str | None,
        plan: dict,
        *,
        goal: str | None = None,
        daily_minutes: int | None = None,
        max_per_day: int = 12,
    ) -> dict:
        with self._pool.connection() as c, c.transaction():
            n = int(
                c.execute(
                    "select count(*) as n from learning_plans "
                    "where user_id=%s and course_id=%s and created_at >= current_date",
                    (user_id, course_id),
                ).fetchone()["n"]
            )
            if n >= max_per_day:
                raise ConflictError(
                    f"You have reached the limit of {max_per_day} plan revisions today."
                )
            c.execute(
                "update learning_plans set status='superseded' "
                "where user_id=%s and course_id=%s and status='draft'",
                (user_id, course_id),
            )
            row = c.execute(
                "insert into learning_plans (user_id, course_id, reason, goal, daily_minutes, plan) "
                "values (%s,%s,%s,%s,%s,%s::jsonb) "
                "returning id::text as id, status, reason, goal, daily_minutes, plan",
                (user_id, course_id, reason, goal, daily_minutes, json.dumps(plan)),
            ).fetchone()
        return dict(row)

    def accept(self, user_id: str, plan_id: str) -> dict:
        with self._pool.connection() as c, c.transaction():
            row = c.execute(
                "select p.id::text as id, p.course_id::text as course_id, "
                "p.status, p.reason, p.goal, p.daily_minutes, p.plan "
                "from learning_plans p join courses co on co.id=p.course_id "
                "where p.id=%s and p.user_id=%s and co.owner_id=%s "
                "for update of p",
                (plan_id, user_id, user_id),
            ).fetchone()
            if not row:
                raise NotFoundError("Learning plan not found")
            if row["status"] == "active":
                return {
                    "id": row["id"],
                    "status": row["status"],
                    "reason": row["reason"],
                    "goal": row["goal"],
                    "daily_minutes": row["daily_minutes"],
                    "plan": row["plan"],
                }
            if row["status"] != "draft":
                raise NotFoundError("Learning plan not found")
            c.execute(
                "update learning_plans set status='superseded' "
                "where user_id=%s and course_id=%s and status='active'",
                (user_id, row["course_id"]),
            )
            accepted = c.execute(
                "update learning_plans set status='active', accepted_at=now() "
                "where id=%s returning id::text as id, status, reason, goal, daily_minutes, plan",
                (plan_id,),
            ).fetchone()
        return dict(accepted)

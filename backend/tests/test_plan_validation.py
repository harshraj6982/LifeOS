from datetime import datetime, timezone
from uuid import uuid4

from lifeos.models import AgentRole, Plan, Task, TaskStatus
from lifeos.plan_validation import dependents_of, diff_plans, validate_plan


def _task(deps=(), **kw) -> Task:
    data = dict(
        id=uuid4(),
        title="t",
        description="d",
        dependencies=list(deps),
        estimated_effort="1h",
        priority=1,
        deadline=None,
        assigned_agent=AgentRole.RESEARCH_AGENT,
        task_status=TaskStatus.PLANNED,
        expected_output="out",
        inputs={},
        outputs={},
        execution_permissions=[],
    )
    data.update(kw)
    return Task(**data)


def _plan(*tasks: Task) -> Plan:
    return Plan(
        objective_id=uuid4(),
        version=1,
        objective_statement="s",
        tasks=list(tasks),
        created_at=datetime.now(timezone.utc),
    )


def _codes(plan) -> set[str]:
    return {e.code for e in validate_plan(plan)}


def test_valid_plan_accepted():
    a = _task()
    b = _task(deps=[a.id])
    assert validate_plan(_plan(a, b)) == []


def test_missing_dependency_rejected():
    assert _codes(_plan(_task(deps=[uuid4()]))) == {"missing_dependency"}


def test_cycle_rejected():
    a, b = _task(), _task()
    a.dependencies = [b.id]
    b.dependencies = [a.id]
    assert "cycle" in _codes(_plan(a, b))


def test_self_dependency_rejected():
    a = _task()
    a.dependencies = [a.id]
    codes = _codes(_plan(a))
    assert "self_dependency" in codes and "cycle" in codes


def test_required_fields_and_status():
    assert "missing_field" in _codes(_plan(_task(title="  ")))
    assert "invalid_status" in _codes(_plan(_task(task_status=TaskStatus.COMPLETED)))
    assert validate_plan(_plan(_task(task_status=TaskStatus.COMPLETED)), require_initial_status=False) == []


def test_schema_error_from_dict():
    errs = validate_plan({"objective_id": "nope"})
    assert errs and all(e.code == "schema" for e in errs)


def test_diff_and_dependents():
    a, b, c = _task(), _task(), _task()
    d = _task(deps=[a.id])
    e = _task(deps=[d.id])
    old = _plan(a, b, d, e)
    b2 = b.model_copy(update={"title": "changed"})
    new = old.model_copy(update={"tasks": [a, b2, c]})
    diff = diff_plans(old, new)
    assert [t.id for t in diff.added] == [c.id]
    assert {t.id for t in diff.removed} == {d.id, e.id}
    assert [t.id for t in diff.modified] == [b.id]
    assert [t.id for t in dependents_of(old, a.id)] == [d.id]
    assert {t.id for t in dependents_of(old, a.id, transitive=True)} == {d.id, e.id}

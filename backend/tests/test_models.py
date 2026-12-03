from hypothesis import given
from hypothesis import strategies as st

import strategies as S
from lifeos.models import ALLOWED_TRANSITIONS, TaskStatus

ALL_STRATEGIES = [
    S.plans(),
    S.objectives(),
    S.artifacts(),
    S.approval_requests(),
    S.audit_records(),
    S.verification_records(),
    S.blockers(),
    S.execution_events(),
    S.user_preferences(),
    S.task_errors(),
]


@given(st.one_of(*ALL_STRATEGIES))
def test_models_json_round_trip(model):
    """**Validates: Requirements 2.2, 6.1, 19.3**"""
    assert type(model).model_validate_json(model.model_dump_json()) == model


@given(S.plans())
def test_plan_dependencies_valid(plan):
    ids = {t.id for t in plan.tasks}
    assert len(ids) == len(plan.tasks)
    assert all(d in ids for t in plan.tasks for d in t.dependencies)


def test_transition_table_covers_all_statuses():
    """**Validates: Requirements 4.1, 4.2**"""
    assert set(ALLOWED_TRANSITIONS) == set(TaskStatus)
    assert ALLOWED_TRANSITIONS[TaskStatus.COMPLETED] == set()
    assert TaskStatus.COMPLETED not in ALLOWED_TRANSITIONS[TaskStatus.PLANNED]

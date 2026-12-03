import json
from datetime import datetime, timezone
from uuid import uuid4

import pytest

from lifeos.agents.planning_agent import PlanGenerationError, PlanningAgent
from lifeos.models import StructuredIntent, UserPreferences
from lifeos.persistence.repository import in_memory_repository


class FakeLLM:
    def __init__(self, outputs):
        self.outputs, self.prompts = list(outputs), []

    def complete(self, prompt):
        self.prompts.append(prompt)
        return self.outputs.pop(0)


def task(id_, deps=()):
    return {
        "id": str(id_), "title": "t", "description": "d", "dependencies": [str(d) for d in deps],
        "estimated_effort": "1h", "priority": 1, "deadline": None,
        "assigned_agent": "research_agent", "task_status": "planned",
        "expected_output": "o", "inputs": {}, "outputs": {}, "execution_permissions": [],
    }


def draft(tasks):
    return json.dumps({"objective_statement": "goal", "tasks": tasks})


INTENT = StructuredIntent(goal="g", constraints=[], deadline=None, missing_information=[])


def test_retries_then_stores_version_1_with_preferences():
    repo = in_memory_repository()
    repo.save_preferences(UserPreferences(time_zone="Asia/Kolkata", working_hours=("09:00", "17:00")))
    a, b = uuid4(), uuid4()
    llm = FakeLLM(["not json", draft([task(a, [b]), task(b, [a])]), draft([task(a), task(b, [a])])])
    oid = uuid4()
    plan = PlanningAgent(llm, repo).generate_plan(oid, INTENT)
    assert plan.version == 1 and len(plan.tasks) == 2
    assert repo.get_plan(oid, 1) == plan
    assert "Asia/Kolkata" in llm.prompts[0]
    assert "rejected" in llm.prompts[2]


def test_exhaustion_surfaces_errors_and_stores_nothing():
    repo = in_memory_repository()
    llm = FakeLLM([draft([])] * 3)
    oid = uuid4()
    with pytest.raises(PlanGenerationError) as ei:
        PlanningAgent(llm, repo).generate_plan(oid, INTENT)
    assert ei.value.errors and len(llm.prompts) == 3
    assert repo.get_plan(oid) is None

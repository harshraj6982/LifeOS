"""Dependency injection for the REST API.

The Repository and LLM client live on ``app.state`` (set by ``create_app``), so
tests can build an app with an in-memory Repository and a stub LLM. They can also
be replaced through ``app.dependency_overrides``.
"""
from __future__ import annotations

from fastapi import HTTPException, Request

from lifeos.llm import LLMClient
from lifeos.persistence.repository import Repository, in_memory_repository


def get_repository(request: Request) -> Repository:
    repo = getattr(request.app.state, "repository", None)
    if repo is None:
        # Default until persistent wiring (task 10.4): process-local in-memory store.
        repo = request.app.state.repository = in_memory_repository()
    return repo


def get_llm(request: Request) -> LLMClient:
    llm = getattr(request.app.state, "llm", None)
    if llm is None:
        raise HTTPException(status_code=503, detail="No LLM provider is configured.")
    return llm

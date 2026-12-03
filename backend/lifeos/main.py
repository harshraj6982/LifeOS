from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from lifeos.api import router as api_router
from lifeos.api.events import router as events_router
from lifeos.config import get_settings
from lifeos.demo_llm import select_llm
from lifeos.llm import LLMClient
from lifeos.orchestrator.engine import OrchestratorEngine
from lifeos.persistence.repository import Repository, in_memory_repository
from lifeos.tools import ToolRegistry


def create_app(
    repository: Repository | None = None,
    llm: LLMClient | None = None,
    *,
    start_engine: bool = False,
    inline_engine: bool = False,
    registry: ToolRegistry | None = None,
) -> FastAPI:
    """Build the API.

    ``llm`` defaults to the deterministic DemoLLM when Demo_Mode is the default or no
    LLM key is configured. With ``start_engine`` the Orchestrator engine runs the
    Objective when a Plan is started and after approval decisions and Blocker
    answers; ``inline_engine`` runs it in the request (used by tests).
    """
    settings = get_settings()
    app = FastAPI(title="LifeOS")
    if repository is None:
        if settings.use_postgres:
            from lifeos.persistence import TokenCipher, postgres_repository

            repository = postgres_repository(
                settings.database_url, TokenCipher.from_settings(settings)
            )
        else:
            repository = in_memory_repository()
    llm = llm or select_llm(settings)
    app.state.repository = repository
    app.state.llm = llm
    if start_engine and llm is not None:
        engine = OrchestratorEngine(repository, llm, registry, inline=inline_engine)
        app.state.engine = engine
        app.state.on_plan_start = lambda objective_id, _plan: engine.kick(objective_id)
        app.state.on_objective_change = engine.kick
    app.include_router(api_router)
    app.include_router(events_router)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.frontend_origin],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app(start_engine=True)

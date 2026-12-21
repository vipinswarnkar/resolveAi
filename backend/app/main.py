import logging
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import auth, complaints, dashboard, evidence, health
from app.core.config import get_settings
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging

logger = logging.getLogger("resolveai")


def create_app() -> FastAPI:
    s = get_settings()
    configure_logging(s.log_level)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        logger.info("startup env=%s mock_mode=%s", s.app_env, s.mock_mode)
        yield

    app = FastAPI(
        title="ResolveAI API",
        version="0.1.0",
        description=(
            "Autonomous consumer complaint investigation, resolution and tracking.\n\n"
            "**MOCK_MODE** simulates every external provider; simulated output is labelled. "
            "Nothing here is legal advice."
        ),
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=s.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )
    register_error_handlers(app)

    api = APIRouter(prefix=s.api_v1_prefix)
    api.include_router(auth.router)
    api.include_router(complaints.router)
    api.include_router(evidence.router)
    api.include_router(dashboard.router)
    _include_workflow_routers(api)
    app.include_router(api)
    app.include_router(health.router)
    return app


def _include_workflow_routers(api: APIRouter) -> None:
    """Investigation / drafting / submission routers (added in later stages)."""
    from importlib import import_module

    for mod in ("investigation", "drafts", "submissions"):
        try:
            api.include_router(import_module(f"app.api.routes.{mod}").router)
        except ModuleNotFoundError as exc:  # route module not built yet
            if exc.name != f"app.api.routes.{mod}":
                raise


app = create_app()

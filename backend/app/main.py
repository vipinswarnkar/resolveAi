import logging
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import (
    admin,
    auth,
    complaints,
    dashboard,
    demo as demo_routes,
    drafts,
    evidence,
    health,
    investigation,
    submissions,
)
from app.core.config import get_settings
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging
from app.core.middleware import SecurityMiddleware

logger = logging.getLogger("resolveai")


def create_app() -> FastAPI:
    s = get_settings()
    configure_logging(s.log_level, s.log_format)
    from app.observability.tracing import configure_tracing

    tracing = configure_tracing(s)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        logger.info("startup env=%s mock_mode=%s tracing=%s", s.app_env, s.mock_mode, tracing.enabled)
        from app.workflows.checkpointer import init_workflow_runtime

        init_workflow_runtime()  # fail fast on a bad checkpoint config; avoids first-request DDL
        if s.task_runner in ("background", "inline"):
            # In-process runs die with the process; with Celery the worker owns them and must not be disturbed.
            from app.workflows.recorder import recover_interrupted

            n = recover_interrupted()
            if n:
                logger.warning("recovered_interrupted_investigations count=%d", n)
            from app.services.evidence_jobs import recover_stuck

            k = recover_stuck()
            if k:
                logger.warning("recovered_stuck_extractions count=%d", k)
        if s.demo_mode:
            from app.services import demo

            demo.maybe_cleanup(0)  # delete guests that expired while the free instance was asleep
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
        # Interactive docs load scripts from a CDN, so they are off in production unless DOCS_ENABLED=true.
        docs_url="/docs" if s.docs_on else None,
        redoc_url="/redoc" if s.docs_on else None,
        openapi_url="/openapi.json" if s.docs_on else None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=s.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Requested-With", "X-Request-ID"],
        expose_headers=["X-Request-ID", "Content-Disposition", "X-Total-Count"],
    )
    app.add_middleware(SecurityMiddleware)  # added last = outermost: request id and headers cover CORS preflights too
    register_error_handlers(app)

    api = APIRouter(prefix=s.api_v1_prefix)
    api.include_router(auth.router)
    api.include_router(demo_routes.router)
    api.include_router(admin.router)
    api.include_router(complaints.router)
    api.include_router(evidence.router)
    api.include_router(dashboard.router)
    api.include_router(investigation.router)
    api.include_router(drafts.router)
    api.include_router(submissions.router)
    app.include_router(api)
    app.include_router(health.router)
    return app


app = create_app()

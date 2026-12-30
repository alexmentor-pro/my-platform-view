from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.audit.router import router as audit_router
from app.auth.router import router as auth_router
from app.auth.telegram import router as telegram_router
from app.automation import router as automation_router
from app.botsync.router import router as botsync_router
from app.content.router import router as content_router
from app.core.config import get_settings
from app.core.media import router as media_router
from app.feedback.router import router as feedback_router
from app.learn.debts import router as debts_router
from app.learn.router import router as learn_router
from app.learn.week import router as week_router
from app.legal.docs import router as legal_docs_router
from app.legal.router import router as legal_router
from app.live.notes import router as notes_router
from app.live.quiz import router as quiz_router
from app.live.router import router as live_router
from app.live.season import router as season_router
from app.live.team import router as team_router
from app.materials.router import router as materials_router
from app.notifications import router as notifications_router
from app.pay.router import router as pay_router
from app.people.about import router as about_router
from app.people.avatars import router as avatars_router
from app.people.invites import router as invites_router
from app.people.router import router as people_router
from app.recordings.router import router as recordings_router
from app.schedule.router import router as schedule_router
from app.stats.parents import router as parents_router
from app.stats.router import router as stats_router
from app.stats.school import router as school_router
from app.vocab.router import router as vocab_router
from app.worker import lifespan


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(
        title="Platform API",
        version="0.1.0",
        docs_url=None if s.is_prod else "/api/docs",
        openapi_url=None if s.is_prod else "/api/openapi.json",
        lifespan=lifespan,
    )
    if s.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=s.cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    api = APIRouter(prefix="/api")

    @api.get("/health", tags=["meta"])
    async def health():
        return {"status": "ok"}

    api.include_router(auth_router)
    api.include_router(telegram_router)
    api.include_router(people_router)
    api.include_router(invites_router)
    api.include_router(avatars_router)
    api.include_router(about_router)
    api.include_router(content_router)
    api.include_router(learn_router)
    api.include_router(week_router)
    api.include_router(legal_router)
    api.include_router(legal_docs_router)
    api.include_router(media_router)
    api.include_router(live_router)
    api.include_router(notes_router)
    api.include_router(quiz_router)
    api.include_router(team_router)
    api.include_router(season_router)
    api.include_router(materials_router)
    api.include_router(schedule_router)
    api.include_router(audit_router)
    api.include_router(recordings_router)
    api.include_router(feedback_router)
    api.include_router(stats_router)
    api.include_router(vocab_router)
    api.include_router(notifications_router)
    api.include_router(botsync_router)
    api.include_router(automation_router)
    api.include_router(debts_router)
    api.include_router(pay_router)
    api.include_router(parents_router)
    api.include_router(school_router)
    app.include_router(api)
    return app


app = create_app()

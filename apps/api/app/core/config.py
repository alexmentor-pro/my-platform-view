from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All settings come from environment variables (see .env.example)."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    env: str = "dev"  # dev | test | prod
    database_url: str = "postgresql+asyncpg://platform:platform@localhost:5432/platform"
    redis_url: str = "redis://localhost:6379/0"
    # Live lessons: "redis" (Docker/server) or "memory" (single process, no Redis needed)
    live_bus: str = "memory"

    session_cookie: str = "sid"
    session_days: int = 30  # staff
    student_session_days: int = 90  # README §10.2: student stays signed in for 90 days
    cors_origins: list[str] = ["http://localhost:5173"]

    # Public address of the web app, used in links inside e-mails/invites.
    public_url: str = "http://localhost:5173"
    invite_days: int = 14
    email_link_minutes: int = 20
    email_link_cooldown_seconds: int = 60

    # Uploaded/imported files (images, audio). Local folder now; S3 on the server later.
    media_dir: str = "media"
    # Lesson videos in S3 (app/core/s3.py): a file not on the disk is streamed from
    # S3_BUCKET/MEDIA_S3_PREFIX/<name>. Same bucket and keys as the backups (docs/deploy.md §8).
    s3_endpoint: str = "https://s3.twcstorage.ru"
    s3_region: str = "ru-1"
    s3_bucket: str = ""
    s3_access_key: str = ""
    s3_secret_key: str = ""
    media_s3_prefix: str = "lesson-media"

    # Access (README §10.3)
    access_grace_days: int = 3
    access_warn_days: int = 5

    # Bots' data (stage 11): bot-bridge signs every push with this secret (HMAC-SHA256).
    # Empty → /api/internal/botsync is switched off.
    botsync_secret: str = ""
    botsync_stale_minutes: int = 30  # no push for this long → the watchdog alerts
    # «🎓 Открыть платформу» in the bots: they sign a one-time link with this secret
    # (docs/bot-platform-button.md). The same value sits in the bots' .env. Empty → switched off.
    platform_login_secret: str = ""
    telegram_link_minutes: int = 10
    # «Войти через Telegram» (Login Widget) from the ЕГЭ and IELTS bots (docs/telegram-login.md):
    # each bot's username and the SHA-256 of its token in hex — Telegram's signing key. The token
    # itself never comes to the platform. A bot with an empty pair has no button.
    telegram_login_ege_bot: str = ""
    telegram_login_ege_key: str = ""
    telegram_login_ielts_bot: str = ""
    telegram_login_ielts_key: str = ""
    telegram_widget_max_age_hours: int = 24

    # Outgoing mail (app/core/mail.py). Yandex Cloud Postbox over HTTPS when both keys are set (the
    # server's SMTP ports are closed), otherwise SMTP when smtp_host is set. With neither, letters are
    # only written to the log (and, outside prod, the link is returned to the browser for testing).
    postbox_key_id: str = ""  # static access key of a service account with the role postbox.sender
    postbox_secret_key: str = ""
    postbox_endpoint: str = "https://postbox.cloud.yandex.net"
    postbox_region: str = "ru-central1"
    smtp_host: str = ""
    smtp_port: int = 465
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_ssl: bool = True
    mail_from: str = "AlexMentor <no-reply@localhost>"

    # AI (stages 7–8). Empty keys → demo mode outside prod: canned results, no calls.
    anthropic_api_key: str = ""
    openai_api_key: str = ""  # speech-to-text (whisper-1, as in the bots)
    ai_model_main: str = "claude-opus-5-5"  # lesson notes, IELTS, other writing, OCR
    ai_model_grading: str = "claude-sonnet-5"  # EGE 37/38 and oral: the bot's calibrated model
    ai_model_fast: str = "claude-haiku-5-5"  # short explanations, summaries, error extraction
    ai_model_vocab: str = "claude-opus-5-5"  # personal vocabulary exercises (checked by ai_model_fast)
    ai_weekly_limit: int = 30  # AI checks per student per week (master can change in the app)
    worker_enabled: bool = True  # background queue inside the API process
    recording_video_days: int = 90
    max_upload_mb: int = 1500

    @property
    def ai_demo(self) -> bool:
        return not self.anthropic_api_key and not self.is_prod

    @property
    def is_prod(self) -> bool:
        return self.env == "prod"


@lru_cache
def get_settings() -> Settings:
    return Settings()

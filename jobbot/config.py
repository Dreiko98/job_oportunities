import os
from dataclasses import dataclass


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ValueError(f"Falta la variable de entorno obligatoria {name}")
    return value


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name, str(default)).strip().lower()
    if raw not in {"true", "false", "1", "0", "yes", "no"}:
        raise ValueError(f"{name} debe ser true o false")
    return raw in {"true", "1", "yes"}


@dataclass(frozen=True)
class Config:
    imap_host: str
    imap_port: int
    imap_user: str
    imap_password: str
    openai_api_key: str
    openai_model: str
    smtp_host: str
    smtp_port: int
    smtp_user: str
    smtp_password: str
    smtp_use_tls: bool
    email_from: str
    email_to: str
    run_hour: int
    timezone: str
    profile_path: str
    state_db_path: str
    min_confidence: str

    @classmethod
    def from_env(cls) -> "Config":
        imap_user = _required("IMAP_USER")
        imap_password = _required("IMAP_PASSWORD")
        run_hour = int(os.getenv("RUN_HOUR", "8"))
        if not 0 <= run_hour <= 23:
            raise ValueError("RUN_HOUR debe estar entre 0 y 23")
        min_confidence = os.getenv("RELEVANCE_MIN_CONFIDENCE", "media").lower()
        if min_confidence not in {"baja", "media", "alta"}:
            raise ValueError("RELEVANCE_MIN_CONFIDENCE debe ser baja, media o alta")
        return cls(
            imap_host=_required("IMAP_HOST"),
            imap_port=int(os.getenv("IMAP_PORT", "993")),
            imap_user=imap_user,
            imap_password=imap_password,
            openai_api_key=_required("OPENAI_API_KEY"),
            openai_model=os.getenv("OPENAI_MODEL", "gpt-5.6-luna"),
            smtp_host=_required("SMTP_HOST"),
            smtp_port=int(os.getenv("SMTP_PORT", "587")),
            smtp_user=os.getenv("SMTP_USER", "").strip() or imap_user,
            smtp_password=os.getenv("SMTP_PASSWORD", "").strip() or imap_password,
            smtp_use_tls=_bool("SMTP_USE_TLS", True),
            email_from=os.getenv("EMAIL_FROM", imap_user),
            email_to=os.getenv("EMAIL_TO", "germanmallo04@gmail.com"),
            run_hour=run_hour,
            timezone=os.getenv("TIMEZONE", "Europe/Madrid"),
            profile_path=os.getenv("PROFILE_PATH", "/app/profile.md"),
            state_db_path=os.getenv("STATE_DB_PATH", "/data/state.db"),
            min_confidence=min_confidence,
        )

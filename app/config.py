"""All settings come from environment variables, or from a .env file on your computer (see .env.example).

One `settings` object is shared by the whole app. Tests change its
attributes directly instead of re-reading the environment.
"""
import os
from dataclasses import dataclass


def _load_env_file(path: str = ".env") -> None:
    """For local runs. Real environment variables win."""
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                name, found, value = line.strip().partition("=")
                if found and not name.startswith("#"):
                    os.environ.setdefault(name.strip(), value.strip())


def _bool(name: str, default: bool = False) -> bool:
    v = os.getenv(name)
    if v is None:
        return default
    return v.strip().lower() in ("1", "true", "yes", "on")


def _int(name: str, default: int) -> int:
    return int(os.getenv(name, str(default)))


def _float(name: str, default: float) -> float:
    return float(os.getenv(name, str(default)))


@dataclass
class Settings:
    database_url: str
    secret_key: str
    # --- TMS ---
    tms_base_url: str
    tms_api_key: str          # key used by the background poller / demo (eval calls bring their own)
    tms_rpm: int              # at most this many calls in any 60 seconds (the sandbox allows 30 per key)
    tms_timeout: float
    tms_max_retries: int
    demo_tms: bool            # a mock TMS inside the app for the key "demo", see app/tms/demo.py
    # --- feature flags ---
    eval_hooks_enabled: bool
    scheduler_enabled: bool
    poll_enabled: bool
    poll_interval: int
    poll_max_total: int       # stop polling after this many events (0 = no cap)
    webhook_secret: str
    # --- conversation timing ---
    reminder_after_seconds: int
    call_after_seconds: int   # after the reminder
    close_after_seconds: int  # after the reminder: the desk takes over
    day_starts_at: int        # we only start chats and send reminders between these hours (IST)
    day_ends_at: int
    chat_patience: float      # how long a customer waits for the TMS before we carry on in the background
    eval_patience: float      # the same for the test hook, which should return only when the write is finished
    # --- LLM (any OpenAI-compatible endpoint; empty = rules only) ---
    llm_base_url: str
    llm_api_key: str
    llm_model: str            # one model, or several separated by commas (tried in order)
    llm_timeout: float
    llm_max_calls_per_chat: int
    llm_inr_per_1k_input: float   # prices of December 2026, only used for the cost metric
    llm_inr_per_1k_output: float
    msg_cost_inr: float
    # --- ops console ---
    ops_username: str
    ops_password: str
    public_base_url: str


def load_settings() -> Settings:
    return Settings(
        database_url=os.getenv("DATABASE_URL") or "sqlite:///./ndr_rescue.db",
        secret_key=os.getenv("SECRET_KEY", "dev-secret-change-me"),
        tms_base_url=os.getenv("TMS_BASE_URL") or "https://d2fx6o52qv8n2b.cloudfront.net",
        tms_api_key=os.getenv("TMS_API_KEY", ""),
        tms_rpm=_int("TMS_RPM", 25),
        tms_timeout=_float("TMS_TIMEOUT", 10.0),
        tms_max_retries=_int("TMS_MAX_RETRIES", 5),
        demo_tms=_bool("DEMO_TMS", False),
        eval_hooks_enabled=_bool("EVAL_HOOKS_ENABLED", False),
        scheduler_enabled=_bool("SCHEDULER_ENABLED", True),
        poll_enabled=_bool("POLL_ENABLED", False),
        poll_interval=_int("POLL_INTERVAL", 900),
        poll_max_total=_int("POLL_MAX_TOTAL", 40),
        webhook_secret=os.getenv("WEBHOOK_SECRET", ""),
        reminder_after_seconds=_int("REMINDER_AFTER_SECONDS", 3600),
        call_after_seconds=_int("CALL_AFTER_SECONDS", 3600),
        close_after_seconds=_int("CLOSE_AFTER_SECONDS", 2 * 3600),
        day_starts_at=_int("DAY_STARTS_AT", 9),
        day_ends_at=_int("DAY_ENDS_AT", 21),
        chat_patience=_float("CHAT_PATIENCE", 15.0),
        eval_patience=_float("EVAL_PATIENCE", 50.0),
        llm_base_url=os.getenv("LLM_BASE_URL", ""),
        llm_api_key=os.getenv("LLM_API_KEY", ""),
        llm_model=os.getenv("LLM_MODEL", ""),
        llm_timeout=_float("LLM_TIMEOUT", 6.0),
        llm_max_calls_per_chat=_int("LLM_MAX_CALLS_PER_CHAT", 4),
        llm_inr_per_1k_input=_float("LLM_INR_PER_1K_INPUT", 0.014),
        llm_inr_per_1k_output=_float("LLM_INR_PER_1K_OUTPUT", 0.056),
        msg_cost_inr=_float("MSG_COST_INR", 0.115),
        ops_username=os.getenv("OPS_USERNAME", "ops@dellivery.test"),
        ops_password=os.getenv("OPS_PASSWORD", "rescue-demo-2026"),
        public_base_url=os.getenv("PUBLIC_BASE_URL") or os.getenv("RENDER_EXTERNAL_URL", ""),  # Render sets the second one
    )


_load_env_file()
settings = load_settings()

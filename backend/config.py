from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

_ENV_PATH = Path(__file__).resolve().parent / ".env"


class Settings(BaseSettings):
    SARVAM_API_KEY: str = ""
    HF_TOKEN: str = ""
    LLM_MODEL: str = "sarvam-m"
    LLM_BASE_URL: str = "https://api.sarvam.ai/v1"
    GROQ_API_KEY: str = ""
    FALLBACK_LLM_MODEL: str = "llama-3.3-70b-versatile"
    FALLBACK_LLM_BASE_URL: str = "https://api.groq.com/openai/v1"
    EMBEDDING_MODEL: str = "intfloat/multilingual-e5-large"
    DATABASE_URL: str = ""
    TWILIO_ACCOUNT_SID: str = ""
    TWILIO_AUTH_TOKEN: str = ""
    TWILIO_PHONE_NUMBER: str = ""
    CALL_PROVIDER: str = "twilio"
    EXOTEL_API_KEY: str = ""
    EXOTEL_API_TOKEN: str = ""
    EXOTEL_SID: str = ""
    EXOTEL_CALLER_ID: str = ""
    EXOTEL_SUBDOMAIN: str = "api.exotel.com"
    EXOTEL_APP_URL: str = ""
    SERVER_HOST: str = ""
    CORS_ORIGINS: str = "http://localhost:3000"
    ADMIN_API_KEY: str = ""
    TRUST_PROXY_HEADERS: bool = False
    DEMO_BUSINESS_ID: str = ""
    DEMO_SESSION_SECONDS: int = 120
    DEMO_ENABLED: bool = True
    DEMO_MAX_CONCURRENT: int = 4
    DEMO_IP_DAILY_SESSIONS: int = 8
    DEMO_IP_DAILY_INGESTS: int = 5
    DEMO_GLOBAL_DAILY_SESSIONS: int = 250
    DEMO_GLOBAL_DAILY_INGESTS: int = 120
    DOC_INTEL_ENABLED: bool = True
    EVALS_ENABLED: bool = True
    LEAD_SCORING_ENABLED: bool = True
    ASR_DEFAULT_LANGUAGE: str = "hi-IN"
    RAG_MIN_SIMILARITY: float = 0.2
    RAG_MAX_CONTEXT_CHARS: int = 4000
    WHATSAPP_ENABLED: bool = False
    WHATSAPP_TOKEN: str = ""
    WHATSAPP_PHONE_NUMBER_ID: str = ""
    WHATSAPP_TEMPLATE_NAME: str = "callmate_followup"
    WHATSAPP_API_VERSION: str = "v21.0"
    WHATSAPP_TEMPLATE_LANG: str = "en"

    model_config = SettingsConfigDict(env_file=str(_ENV_PATH), extra="ignore")

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]


settings = Settings()

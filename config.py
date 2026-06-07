from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    ANTHROPIC_API_KEY: str
    DEEPGRAM_API_KEY: str
    ELEVENLABS_API_KEY: str
    ELEVENLABS_VOICE_ID: str = "21m00Tcm4TlvDq8ikWAM"
    VOYAGE_API_KEY: str = ""
    OPENAI_API_KEY: str
    SUPABASE_URL: str
    SUPABASE_SERVICE_KEY: str
    TWILIO_ACCOUNT_SID: str
    TWILIO_AUTH_TOKEN: str
    SERVER_HOST: str

    class Config:
        env_file = ".env"


settings = Settings()

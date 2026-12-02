from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Auth
    app_password: str = "change-me"
    secret_key: str = "dev-secret-change-me"
    session_days: int = 180

    # Supabase
    supabase_url: str = ""
    supabase_key: str = ""  # service-role key, server side only
    supabase_bucket: str = "wardrobe"
    signed_url_seconds: int = 60 * 60 * 24

    # LLM (any OpenAI-compatible endpoint: Groq, OpenRouter, Gemini...)
    llm_api_key: str = ""
    llm_base_url: str = "https://api.groq.com/openai/v1"
    llm_vision_model: str = "qwen/qwen3.8-27b"
    llm_text_model: str = "qwen/qwen3.8-27b"
    llm_timeout_seconds: float = 60.0

    # Background removal
    rembg_enabled: bool = True
    rembg_model: str = "silueta"  # u2net quality, 43 MB; or "u2netp" (tiny), "u2net"

    # Virtual try-on (Hugging Face Space via gradio_client)
    hf_token: str = ""
    tryon_space: str = "franciszzj/Leffa"
    tryon_api_name: str = "/leffa_predict_vt"
    tryon_timeout_seconds: float = 120.0
    mannequin_path: str = "static/img/mannequin.png"

    # Behaviour
    outfits_per_request: int = 3
    avoid_recent_days: int = 3


@lru_cache
def get_settings() -> Settings:
    return Settings()

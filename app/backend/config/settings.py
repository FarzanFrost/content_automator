"""Application configuration managed through pydantic-settings."""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppSettings(BaseSettings):
    """Application settings loaded from environment variables and .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    GEMINI_IMAGE_API_KEY: str = Field(
        default="",
        description="Google Gemini API key used for image generation",
    )
    GEMINI_CONCEPTS_API_KEY: str = Field(
        default="",
        description="Google Gemini API key used for structured concept generation",
    )
    GEMINI_IMAGE_MODEL: str = Field(
        default="gemini-3.1-flash-image",
        description="Google Gemini model used for image generation",
    )
    GEMINI_CONCEPTS_MODEL: str = Field(
        default="gemini-3.1-flash-lite",
        description="Google Gemini model used for structured concept generation",
    )
    DEFAULT_N_INFOGRAPHICS: int = Field(
        default=1,
        description="Default number of infographics to generate",
    )
    SHORTS_BGM_PATH: str = Field(
        default="",
        description="File path to default background music track",
    )
    BASE_OUTPUT_DIR: str = Field(
        default="",
        description="Root output directory path for project assets",
    )
    RESOURCES_DIR: str = Field(
        default="resources",
        description="Root resources directory path for static assets",
    )
    LLM_RETRY_MAX_ATTEMPTS: int = Field(
        default=4,
        description="Maximum attempts (initial + retries) for transient LLM failures",
    )
    LLM_RETRY_INITIAL_DELAY: float = Field(
        default=2.0,
        description="Initial backoff delay in seconds before first LLM retry",
    )
    LLM_RETRY_MAX_DELAY: float = Field(
        default=30.0,
        description="Maximum backoff delay in seconds between LLM retries",
    )
    LLM_RETRY_EXP_BASE: float = Field(
        default=2.0,
        description="Exponential backoff multiplier for LLM retries",
    )

    @classmethod
    def load(cls) -> "AppSettings":
        """Factory method to instantiate settings."""
        return cls()

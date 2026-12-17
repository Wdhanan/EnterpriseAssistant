import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[3]
load_dotenv(PROJECT_ROOT / ".env")

default_cache_root = Path(
    os.getenv("LOCALAPPDATA", str(Path.home() / ".cache"))
)
default_embedding_cache_dir = (
    default_cache_root / "EnterpriseAIKnowledgeAssistant" / "fastembed"
)


@dataclass(frozen=True)
class Settings:
    database_url: str
    document_storage_dir: Path
    llm_api_key: str = field(default="", repr=False)
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4o-mini"
    embedding_cache_dir: Path = default_embedding_cache_dir
    app_auth_username: str = ""
    app_auth_password: str = field(default="", repr=False)


storage_dir = Path(os.getenv("DOCUMENT_STORAGE_DIR", "./data/documents"))
if not storage_dir.is_absolute():
    storage_dir = PROJECT_ROOT / storage_dir

embedding_cache_dir = Path(
    os.getenv("FASTEMBED_CACHE_DIR", str(default_embedding_cache_dir))
)
if not embedding_cache_dir.is_absolute():
    embedding_cache_dir = PROJECT_ROOT / embedding_cache_dir

settings = Settings(
    database_url=os.getenv(
        "DATABASE_URL",
        f"sqlite:///{(PROJECT_ROOT / 'data' / 'knowledge.db').as_posix()}",
    ),
    document_storage_dir=storage_dir,
    embedding_cache_dir=embedding_cache_dir,
    llm_api_key=os.getenv("LLM_API_KEY", ""),
    llm_base_url=os.getenv("LLM_BASE_URL", "https://api.openai.com/v1"),
    llm_model=os.getenv("LLM_MODEL", "gpt-4o-mini"),
    app_auth_username=os.getenv("APP_AUTH_USERNAME", ""),
    app_auth_password=os.getenv("APP_AUTH_PASSWORD", ""),
)

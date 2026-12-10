import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Config:
    topic: str = ""
    mode: str = "offline"
    timeout: int = 180
    api_key: str = ""
    api_base_url: str = "https://api.openai.com/v1"
    model_name: str = ""
    stage_budgets: Path | None = None
    compile_pdf: bool = False
    live_arxiv: bool = False
    literature_file: Path | None = None
    vision_model_name: str = ""
    vision_api_key: str = ""
    vision_api_base_url: str = ""
    max_llm_calls: int | None = None
    max_total_tokens: int | None = None
    strict: bool = False

    def __post_init__(self):
        if self.mode not in {"offline", "live"} or self.timeout < 1:
            raise ValueError("Expected mode offline/live and a positive timeout")
        if self.literature_file is not None and self.live_arxiv:
            raise ValueError("Choose either --literature-file or --live-arxiv")
        for name in ("max_llm_calls", "max_total_tokens"):
            value = getattr(self, name)
            if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < 1):
                raise ValueError(f"{name} must be a positive integer or None")

    @classmethod
    def from_env(cls, **kwargs):
        api_key = os.getenv("API_KEY")
        deepseek_key = os.getenv("DEEPSEEK_API_KEY")
        openai_key = os.getenv("OPENAI_API_KEY")
        deepseek = not api_key and bool(deepseek_key)
        default_url = "https://api.deepseek.com/v1" if deepseek else "https://api.openai.com/v1"
        default_model = "deepseek-chat" if deepseek else ""
        max_calls = (os.getenv("MAX_LLM_CALLS") or "").strip()
        max_tokens = (os.getenv("MAX_TOTAL_TOKENS") or "").strip()
        env_defaults = {
            "max_llm_calls": int(max_calls) if max_calls else None,
            "max_total_tokens": int(max_tokens) if max_tokens else None,
        }
        return cls(api_key=api_key or deepseek_key or openai_key or "",
                   api_base_url=os.getenv("API_BASE_URL") or default_url,
                   model_name=os.getenv("MODEL_NAME") or default_model,
                   vision_model_name=(os.getenv("VISION_MODEL_NAME") or "").strip(),
                   vision_api_key=os.getenv("VISION_API_KEY") or "",
                   vision_api_base_url=os.getenv("VISION_API_BASE_URL") or "",
                   **{**env_defaults, **kwargs})

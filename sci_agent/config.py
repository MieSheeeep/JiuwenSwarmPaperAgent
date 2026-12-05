import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    topic: str = "Diagnosing nonlinear decision boundaries under feature-scale imbalance"
    dataset: str = "moons"
    max_rounds: int = 3
    mode: str = "demo"
    timeout: int = 60
    api_key: str = ""
    api_base_url: str = "https://api.openai.com/v1"
    model_name: str = ""

    def __post_init__(self):
        if self.mode not in {"demo", "live"} or self.max_rounds < 1 or self.timeout < 1:
            raise ValueError("Expected mode demo/live and positive rounds and timeout")
        if self.mode == "demo" and self.max_rounds > 3:
            raise ValueError("The scripted demo supports at most three generations")

    @classmethod
    def from_env(cls, **kwargs):
        return cls(api_key=os.getenv("API_KEY", ""),
                   api_base_url=os.getenv("API_BASE_URL", "https://api.openai.com/v1"),
                   model_name=os.getenv("MODEL_NAME", ""), **kwargs)

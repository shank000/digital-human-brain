"""The service runs on loopback. DeepSeek handles cognition and perception."""
import os
from dataclasses import dataclass, field
from pathlib import Path

from .credential import get_key

ROOT = Path(__file__).resolve().parents[1]
MODEL = "deepseek-flash"
EFFORT = "max"
THINKING_BUDGET = 12288
API = "https://api.deepseek.com"


@dataclass(frozen=True)
class Config:
    db: Path = ROOT / "var" / "digitalhuman.sqlite3"
    model: str = MODEL
    token: str = field(default="", repr=False)
    idle_seconds: int = 105
    model_timeout: float = 32
    # Only isolated regression fixtures can inject character actions. No CLI, env or client switch.
    test_controls: bool = False
    mobile_origin: str = ""
    mobile_port: int = 8767

    @classmethod
    def from_env(cls):
        return cls(
            db=Path(os.getenv("DIGITALHUMAN_DB", str(cls.db))),
            token=get_key(),
            mobile_origin=os.getenv("DIGITALHUMAN_MOBILE_ORIGIN",""),
            mobile_port=int(os.getenv("DIGITALHUMAN_MOBILE_PORT",cls.mobile_port)),
            idle_seconds=max(15, int(os.getenv("DIGITALHUMAN_IDLE", cls.idle_seconds))),
            model_timeout=max(3, float(os.getenv("DIGITALHUMAN_TIMEOUT", cls.model_timeout))),
        )

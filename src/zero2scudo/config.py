import tomllib
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field


class Section(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Filter(Section):
    window_hours: int = Field(24, gt=0)
    verbose_mode: bool = False
    min_score: int = Field(50, ge=0, le=100)
    max_results: int = Field(10, gt=0)


class Email(Section):
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 465


class Config(Section):
    model: str
    thinking_level: Literal["minimal", "low", "medium", "high", "xhigh"] = "high"
    timezone: ZoneInfo
    prompt: str
    filter: Filter = Filter()
    email: Email = Email()


def load_config(path: Path = Path("config.toml")) -> Config:
    return Config.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))

"""Inputs to the brain. Time in seconds since Unix epoch, positions in meters."""
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)
    id: str = Field(default_factory=lambda: uuid4().hex, min_length=1, max_length=96)


class Playback(BaseModel):
    model_config=ConfigDict(extra="forbid")
    playing: int = Field(gt=0)
    played_ms: int = Field(default=0,ge=0,le=240000)
    heard: int = Field(default=0,ge=0,le=420)
    in_pause: bool = False
    displayed: int = Field(default=0,ge=0,le=420)


class Utterance(Input):
    text: str = Field(min_length=1, max_length=1200)
    modality: Literal["text", "speech"] = "text"
    hearing_trial: int = Field(default=0,ge=0,le=2**53-1)
    playback: Playback | None = None


class Hearing(Input):
    hearing_trial: int = Field(default=0,ge=0,le=2**53-1)
    kind: Literal["breath", "unclear", "faint", "silent", "sound"]
    mode: Literal["continuous", "review"] = "continuous"
    turn: int | None = Field(None, ge=0)


class Observation(Input):
    kind: Literal["rain", "knock", "light", "presence", "busy", "quiet", "object", "noise", "scene", "marker", "motion"]
    source: Literal["room", "mr", "camera", "microphone", "upload", "control"] = "room"
    value: str = Field(min_length=1, max_length=240)
    confidence: float = Field(1.0, ge=0, le=1)
    observed_at: float | None = None
    position: tuple[float, float, float] | None = None
    entity: str | None = Field(None, min_length=1, max_length=48, pattern=r"^[\w.-]+$")
    visible: bool = True

    @model_validator(mode="after")
    def check_input(self):
        values = {"motion": {"left","right","center"}, "marker": {"left","right","center","lost"}, "presence": {"here", "away"}, "light": {"dim", "bright", "off"},
                  "rain": {"on", "off"}, "busy": {"on", "off"}, "quiet": {"on", "off"},
                  "knock": {"door"}, "noise": {"loud", "calm"}}
        if self.kind in values and self.value not in values[self.kind]:
            raise ValueError(f"invalid {self.kind}: {self.value}")
        if self.kind=="motion" and (self.source!="camera" or self.position is not None):
            raise ValueError("像素运动只提供镜头内的方向")
        if self.kind == "marker" and (self.source != "mr" or self.position is not None):
            raise ValueError("定位卡仅提供画面方向，不能当作三维坐标")
        if self.entity is not None and self.kind != "object":
            raise ValueError("只有空间物体接受实体标识")
        if not self.visible and not self.entity:
            raise ValueError("请指定失去跟踪的实体")
        if self.kind in ("busy", "quiet") and self.source not in ("control", "room"):
            raise ValueError("只有用户能设置专注和安静模式")
        if self.source in ("camera", "upload", "microphone") and self.kind not in ("noise", "scene", "object","motion"):
            raise ValueError("不能通过摄像头或音频代替用户设置偏好")
        return self


class Reminder(Input):
    text: str = Field(min_length=1, max_length=140)
    after: int | None = Field(default=None, ge=1, le=365 * 86400)
    when: Literal["return", "rain", "free", "knock"] | None = None

    @model_validator(mode="after")
    def check_trigger(self):
        if (self.after is None) == (self.when is None):
            raise ValueError("请指定时间间隔或一个触发事件")
        return self


class HomeAction(Input):
    action: str = Field(min_length=2,max_length=16,pattern="^[a-z]+$")


class SiteChoice(Input):
    platform: Literal["B站","抖音","QQ","微信","知乎"]
    choice: Literal["manual","decline","reported"]


class ReadRequest(Input):
    topic: str = Field("", max_length=16)
    app: Literal["bili","zhihu","science","douyin","news","culture","auto"] = "bili"


class ReadingFeedback(Input):
    bvid: str = Field(pattern=r"^(?:BV[A-Za-z0-9]{10}|(?:zh|dy|kp)[0-9]{1,22}|cv[0-9]{4,12}|xh[a-f0-9]{32}|pp[0-9]{6,12})$")
    rating: Literal["more","less","doubt","reset"]


class Feedback(Input):
    rating: Literal["like", "less", "shorter", "warmer", "reset"]


class Receipt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action_id: int = Field(gt=0)
    status: Literal["done", "failed", "interrupted", "deferred"]
    playback: Playback | None = None
    detail: str = Field("", max_length=120)


class Setting(BaseModel):
    model_config = ConfigDict(extra="forbid")
    initiative: bool | None = None
    retain: bool | None = None
    name: str | None = Field(None, max_length=18)
    report_camera: bool | None = None
    routine_on: bool | None = None
    phone_on: bool | None = None
    living_on: bool | None = None
    background: bool | None = None

    @field_validator("name")
    @classmethod
    def name_safe(cls, value):
        if value is not None and any(ch in value for ch in "\r\n<>"):
            raise ValueError("称呼不可包含换行或标签")
        return value

"""共享输入约束。身份、权限、时间和结果均由服务端生成。"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Code = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]
Positive = Annotated[int, Field(gt=0, le=2147483647)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Invite(Input):
    ttl_hours: int = Field(default=24, ge=1, le=168)


class Join(Input):
    code: Code | None = None


class RoleChange(Input):
    role: Literal["member", "editor", "reviewer", "admin"]


class Scan(Input):
    channel: Code
    event_id: Code


class ActivityFields(Input):
    space_id: Label
    title: Label
    audience: Literal["authenticated", "members"]
    opens_at: int = Field(ge=0, le=4102444800)
    closes_at: int = Field(gt=0, le=4102444800)
    jobs: dict[Label, Positive] = Field(min_length=1, max_length=50)
    purpose: Label
    retention_days: int = Field(ge=1, le=3650)
    feedback: Label


class Activity(ActivityFields):
    channels: list[Code] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def valid_window(self):
        if len(set(self.channels)) != len(self.channels):
            raise ValueError("渠道码不能重复")
        if self.opens_at >= self.closes_at:
            raise ValueError("截止时间须晚于开放时间")
        return self


class Version(Input):
    version: Positive


class Form(Input):
    form_version: Positive
    job: Label
    contact: Label
    availability: Label
    interests: str = Field(default="", max_length=500)
    portfolio: str = Field(default="", max_length=500, pattern=r"^(https://[^\s]+)?$")


class Submission(Form):
    idempotency_key: Code
    channel: Code | None = None


class Edit(Form, Version):
    pass


class Assignment(Version):
    reviewer: Label


class Review(Version):
    target: Literal["interview", "accepted", "waitlisted", "rejected"]
    reason: Label


class Verification(Input):
    application_id: Code
    evidence_id: Code


class Correction(Input):
    user_id: Code
    issue_id: Code
    evidence_id: Code


class Reversal(Input):
    reason: Label


class Redemption(Input):
    sku: Code
    count: int = Field(ge=1, le=1)
    idempotency_key: Code


class Appeal(Input):
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]

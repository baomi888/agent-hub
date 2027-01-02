"""前端联调响应。保留现有字段、空值和数字标志。"""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict

from core.recruit_schema import Activity, ActivityFields, Form

Role = Literal["member", "editor", "admin", "reviewer"]
MembershipStatus = Literal["active", "pending", "revoked"]
ActivityStatus = Literal["draft", "published", "paused", "cancelled"]
ApplicationStatus = Literal["submitted", "interview", "accepted", "waitlisted", "rejected", "withdrawn"]
RewardKind = Literal["activity", "material", "correction"]


class Identified(BaseModel):
    id: str


class Ok(BaseModel):
    ok: Literal[True]


class Space(Identified):
    name: str
    joinable: Literal[0, 1]
    status: MembershipStatus | None
    role: Role | None


class JoinResult(BaseModel):
    status: Literal["active", "pending"]


class Member(BaseModel):
    user_id: str
    role: Role
    status: MembershipStatus
    expires_at: int | None


class Invitation(Identified):
    code: str
    expires_at: int


class ListedInvite(Identified):
    issuer: str
    expires_at: int


class InvitePreview(BaseModel):
    name: str
    expires_at: int


class ActivityState(BaseModel):
    activity_id: str
    state: ActivityStatus
    version: int


class ActivitySummary(ActivityState):
    space_id: str
    title: str
    audience: Literal["authenticated", "members"]
    opens_at: int
    closes_at: int
    can_submit: bool


class ActivityPage(BaseModel):
    items: list[ActivitySummary]
    next_offset: int | None


class ApplicationVersion(Identified):
    version: int


class Decision(ApplicationVersion):
    status: ApplicationStatus


class AssignmentItem(Decision):
    activity_id: str
    job: str


class Receipt(AssignmentItem):
    created_at: int
    query_path: str


class AssignedForm(Decision):
    form: Form


class ActivityDetail(ActivityFields, ActivityState):
    form_version: int
    can_submit: bool
    has_opened: bool
    channel: str | None
    receipt: Receipt | None


class ApplicationQueueItem(Decision):
    job: str
    reviewer: str | None


class ActivityInspection(ActivityState):
    activity: Activity
    queue: list[ApplicationQueueItem]


class ChannelCounts(BaseModel):
    channel: str | None
    scans: int
    visitors: int
    applicants: int


class ChannelReport(BaseModel):
    title: str
    state: ActivityStatus
    verified_participants: int
    channels: list[ChannelCounts]


class RewardResult(BaseModel):
    event_id: str
    status: Literal["disabled", "pending", "credited", "reversed", "needs_review"]


class PendingReward(BaseModel):
    event_id: str
    kind: RewardKind
    evidence: str
    amount: int
    created_at: int


class PointEntry(BaseModel):
    seq: int
    event_id: str | None
    order_id: str | None
    delta: int
    created_at: int
    rule_version: int | None
    kind: Literal[
        "activity", "material", "correction", "redemption", "refund", "welcome", "checkin",
        "kb_daily", "kb_unlock", "kb_download", "referral", "lit_join",
    ]


class Points(BaseModel):
    available: int
    frozen: int
    contribution: int
    pending: int
    items: list[PointEntry]
    next_before: int | None


class Product(BaseModel):
    sku: str
    title: str
    price: int
    stock: int


class Badge(BaseModel):
    sku: str
    title: str
    order_id: str
    issued_at: int
    activated_at: int | None


class RedemptionOrder(Badge):
    cost: int
    created_at: int
    refunded_at: int | None
    status: Literal["issued", "active", "refunded"]


class CoverageStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: str
    day: date
    stage: Literal["needs_roster", "building", "lit"]
    first_lit_day: date | None


class CoverageReport(CoverageStatus):
    members: int
    activity_users: int
    activity_user_days: int
    learning_user_days: int
    has_material: Literal[0, 1]
    roster_version: int | None
    roster_size: int | None
    coverage_percent: float | None
    target_percent: int | None
    window_days: int


class CoverageOrganization(BaseModel):
    scope: str
    name: str
    kind: Literal["space", "organization"]


class SnapshotDate(BaseModel):
    day: date
    roster_versions: list[int]


class SnapshotDatePage(BaseModel):
    items: list[SnapshotDate]
    next_before: date | None


class GrantState(Identified):
    status: Literal["pending", "active", "revoked", "expired", "stale"]


class SpaceGrant(GrantState):
    source: str
    version: str
    preview: bool
    model: bool
    expires_at: int


class SearchCitation(BaseModel):
    chunk_id: str
    page: int | str | None
    text: str | None


class SpaceSearch(BaseModel):
    grant: SpaceGrant
    answer: str | list[str | dict] | None
    citations: list[SearchCitation]


class SpaceCitation(BaseModel):
    grant: SpaceGrant
    chunk_id: str
    text: str


class PointDispute(BaseModel):
    event_id: str
    space_id: str
    kind: RewardKind
    amount: int
    reason: str
    created_at: int
    resolved_at: int | None
    appeal: str | None
    appealed_at: int | None


class DisputePage(BaseModel):
    items: list[PointDispute]
    next_offset: int | None


class GrowthCheckin(RewardResult):
    day: date


class GrowthTasks(BaseModel):
    day: date
    enabled: bool
    welcome_claimed: bool
    checked_in: bool
    kb_daily_claimed: bool
    kb_rounds: int
    kb_required: int


class ReferralStatus(BaseModel):
    path: str
    pending: int
    rewarded: int

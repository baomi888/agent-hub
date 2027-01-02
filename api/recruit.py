"""招新接口。同步路由由 FastAPI 派发到线程池。"""

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response

from api.auth import _client_ip
from core import quota
from core import recruit_responses as out
from core.auth import get_current_user
from core.recruit_schema import (
    Activity,
    Appeal,
    Assignment,
    Code,
    Correction,
    Edit,
    Invite,
    Join,
    Redemption,
    Reversal,
    Review,
    RoleChange,
    Scan,
    Submission,
    Verification,
    Version,
)
from service import coverage, growth_points, invite_points, points, recruit, recruit_spaces, redemptions

router = APIRouter()
Owner = Annotated[str, Depends(get_current_user)]


@router.get("/spaces", response_model=list[out.Space])
def spaces(owner: Owner):
    return recruit_spaces.spaces(owner)


@router.post("/spaces/{space_id}/joins", response_model=out.JoinResult)
def join(owner: Owner, space_id: str, body: Join | None = None):
    return recruit_spaces.join(owner, space_id, body.code if body else None)


@router.post("/spaces/{space_id}/invites/preview", response_model=out.InvitePreview)
def preview_invite(owner: Owner, space_id: str, body: Join, response: Response):
    response.headers["Cache-Control"] = "no-store"
    recruit_spaces.require(body.code)
    return recruit_spaces.preview_invite(space_id, body.code)


@router.post("/spaces/{space_id}/leave", response_model=out.Member)
def leave(owner: Owner, space_id: str):
    return recruit_spaces.leave(owner, space_id)


@router.post("/ops/spaces/{space_id}/invites", response_model=out.Invitation)
def invite(owner: Owner, space_id: str, body: Invite, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return recruit_spaces.invite(owner, space_id, body.ttl_hours)


@router.get("/ops/spaces/{space_id}/invites", response_model=list[out.ListedInvite])
def invites(owner: Owner, space_id: str):
    return recruit_spaces.invites(owner, space_id)


@router.delete("/ops/spaces/{space_id}/invites/{invite_id}", response_model=out.Identified)
def cancel_invite(owner: Owner, space_id: str, invite_id: str):
    return recruit_spaces.cancel_invite(owner, space_id, invite_id)


@router.get("/ops/spaces/{space_id}/members", response_model=list[out.Member])
def members(owner: Owner, space_id: str):
    return recruit_spaces.members(owner, space_id)


@router.patch("/ops/spaces/{space_id}/members/{user_id}", response_model=out.Member)
def change_role(owner: Owner, space_id: str, user_id: str, body: RoleChange):
    return recruit_spaces.manage(owner, space_id, user_id, body.role)


@router.post("/ops/spaces/{space_id}/members/{user_id}/{action}", response_model=out.Member)
def membership(owner: Owner, space_id: str, user_id: str, action: Literal["revoke", "restore"]):
    return recruit_spaces.manage(owner, space_id, user_id, action)


@router.post("/ops/spaces/{space_id}/joins/{user_id}/approve", response_model=out.JoinResult)
def approve(owner: Owner, space_id: str, user_id: str):
    return recruit_spaces.approve(owner, space_id, user_id)


@router.post("/ops/activities", response_model=out.ActivityState)
def create(owner: Owner, body: Activity):
    return recruit.create(owner, body)


@router.get("/ops/activities/{aid}", response_model=out.ActivityInspection)
def inspect_activity(owner: Owner, aid: str):
    return recruit.inspect_activity(owner, aid)


@router.post("/ops/activities/{activity_id}/verify", response_model=out.RewardResult)
def verify(owner: Owner, activity_id: str, body: Verification):
    return points.verify(owner, activity_id, body)


@router.post("/ops/activities/{aid}/{action}", response_model=out.ActivityState)
def change_state(owner: Owner, aid: str, action: Literal["publish", "pause", "resume", "cancel"], body: Version):
    return recruit.change_state(owner, aid, body.version, action)


@router.get("/activities/{aid}", response_model=out.ActivityDetail)
def detail(owner: Owner, aid: str, channel: str | None = None):
    return recruit.detail(owner, aid, channel)


@router.post("/activities/{aid}/scans", response_model=out.Ok)
def scan(aid: str, body: Scan, request: Request):
    """匿名入口不返回活动信息，未知渠道与不可用活动同样应答。"""
    quota.hit(f"recruit:scan:{_client_ip(request)}", limit=120)
    recruit.scan(aid, body)
    return {"ok": True}


@router.get("/ops/activities/{aid}/channels", response_model=out.ChannelReport)
def channels(owner: Owner, aid: str):
    return recruit.channels(owner, aid)


@router.post("/activities/{aid}/applications", response_model=out.Receipt)
def submit(owner: Owner, aid: str, body: Submission):
    return recruit.submit(owner, aid, body)


@router.get("/me/applications", response_model=list[out.Receipt])
def mine(owner: Owner):
    return recruit.mine(owner)


@router.get("/me/applications/{app_id}", response_model=out.Receipt)
def receipt(owner: Owner, app_id: str):
    return recruit.mine(owner, app_id)


@router.patch("/me/applications/{app_id}", response_model=out.Receipt)
def edit(owner: Owner, app_id: str, body: Edit):
    return recruit.revise(owner, app_id, body.version, body)


@router.post("/me/applications/{app_id}/withdraw", response_model=out.Receipt)
def withdraw(owner: Owner, app_id: str, body: Version):
    return recruit.revise(owner, app_id, body.version)


@router.post("/ops/applications/{app_id}/assign", response_model=out.ApplicationVersion)
def assign(owner: Owner, app_id: str, body: Assignment):
    return recruit.assign(owner, app_id, body)


@router.get("/ops/applications/{app_id}", response_model=out.AssignedForm)
def assigned_form(owner: Owner, app_id: str):
    return recruit.assigned_form(owner, app_id)


@router.post("/ops/applications/{app_id}/review", response_model=out.Decision)
def review(owner: Owner, app_id: str, body: Review):
    return recruit.review(owner, app_id, body)


@router.get("/ops/spaces/{space_id}/joins", response_model=list[str])
def pending_joins(owner: Owner, space_id: str):
    return recruit_spaces.pending_joins(owner, space_id)


@router.get("/ops/spaces/{space_id}/assignments", response_model=list[out.AssignmentItem])
def assignments(owner: Owner, space_id: str):
    return recruit.assignments(owner, space_id)


@router.post("/ops/spaces/{space_id}/corrections/confirm", response_model=out.RewardResult)
def confirm_correction(owner: Owner, space_id: str, body: Correction):
    return points.confirm_correction(owner, space_id, body)


@router.post("/ops/rewards/{event_id}/settle", response_model=out.RewardResult)
def settle_reward(owner: Owner, event_id: Code):
    return points.process(owner, event_id)


@router.post("/ops/rewards/{event_id}/reverse", response_model=out.RewardResult)
def reverse_reward(owner: Owner, event_id: Code, body: Reversal):
    return points.process(owner, event_id, body.reason)


@router.get("/me/points", response_model=out.Points)
def my_points(
    owner: Owner,
    response: Response,
    before: int | None = Query(None, gt=0, le=2**63 - 1),
    limit: int = Query(20, ge=1, le=100),
):
    response.headers["Cache-Control"] = "private, no-store"
    return points.mine(owner, before, limit)


@router.get("/ops/spaces/{space_id}/rewards/pending", response_model=list[out.PendingReward])
def pending_rewards(owner: Owner, space_id: str, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    return points.pending(owner, space_id)


@router.get("/me/points/catalog", response_model=list[out.Product])
def catalog(owner: Owner, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    return redemptions.catalog()


@router.post("/me/redemptions", response_model=out.RedemptionOrder)
def redeem(owner: Owner, body: Redemption):
    return redemptions.redeem(owner, body)


@router.get("/me/redemptions", response_model=list[out.RedemptionOrder])
def my_redemptions(owner: Owner, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    return redemptions.mine(owner)


@router.post("/me/redemptions/{order_id}/activate", response_model=out.RedemptionOrder)
def activate_badge(owner: Owner, order_id: Code):
    return redemptions.activate(owner, order_id)


@router.post("/me/redemptions/{order_id}/refund", response_model=out.RedemptionOrder)
def refund_badge(owner: Owner, order_id: Code):
    return redemptions.refund(owner, order_id)


@router.get("/me/badges", response_model=list[out.Badge])
def my_badges(owner: Owner, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    return redemptions.badges(owner)


@router.get("/ops/coverage", response_model=out.CoverageReport)
def coverage_report(
    owner: Owner,
    response: Response,
    org: str = Query(min_length=1, max_length=104),
    day: date | None = None,
    roster_version: int | None = Query(None, ge=0, le=2147483647),
):
    response.headers["Cache-Control"] = "private, no-store"
    return coverage.report(owner, org, day, roster_version)


@router.get("/spaces/{space_id}/coverage", response_model=out.CoverageReport | out.CoverageStatus)
def space_coverage(owner: Owner, space_id: str, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    return coverage.report(owner, space_id, None, None, public=True)


@router.get("/activities", response_model=out.ActivityPage)
def list_activities(
    owner: Owner,
    response: Response,
    space_id: str | None = Query(None, min_length=1, max_length=100),
    offset: int = Query(0, ge=0, le=2147483647),
    limit: int = Query(20, ge=1, le=100),
):
    response.headers["Cache-Control"] = "private, no-store"
    return recruit.list_activities(owner, space_id, offset, limit)


@router.get("/ops/activities", response_model=out.ActivityPage)
def list_managed_activities(
    owner: Owner,
    response: Response,
    space_id: str = Query(min_length=1, max_length=100),
    offset: int = Query(0, ge=0, le=2147483647),
    limit: int = Query(20, ge=1, le=100),
):
    response.headers["Cache-Control"] = "private, no-store"
    return recruit.list_activities(owner, space_id, offset, limit, managing=True)


@router.get("/ops/coverage/organizations", response_model=list[out.CoverageOrganization])
def coverage_organizations(owner: Owner, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    return coverage.manageable(owner)


@router.get("/ops/coverage/dates", response_model=out.SnapshotDatePage)
def coverage_dates(
    owner: Owner,
    response: Response,
    org: str = Query(min_length=1, max_length=104),
    before: date | None = None,
    limit: int = Query(20, ge=1, le=100),
):
    response.headers["Cache-Control"] = "private, no-store"
    return coverage.snapshot_dates(owner, org, before.isoformat() if before else None, limit)


@router.get("/me/points/disputes", response_model=out.DisputePage)
def my_disputes(
    owner: Owner,
    response: Response,
    offset: int = Query(0, ge=0, le=2147483647),
    limit: int = Query(20, ge=1, le=100),
):
    response.headers["Cache-Control"] = "private, no-store"
    return points.disputes(owner, offset, limit)


@router.post("/me/points/disputes/{event_id}/appeal", response_model=out.PointDispute)
def appeal(owner: Owner, event_id: Code, body: Appeal, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    return points.appeal(owner, event_id, body.message)


@router.get("/ops/spaces/{space_id}/rewards/disputes", response_model=out.DisputePage)
def space_disputes(
    owner: Owner,
    space_id: str,
    response: Response,
    offset: int = Query(0, ge=0, le=2147483647),
    limit: int = Query(20, ge=1, le=100),
):
    response.headers["Cache-Control"] = "private, no-store"
    return points.disputes(owner, offset, limit, space=space_id)


@router.get("/me/points/tasks", response_model=out.GrowthTasks)
def growth_tasks(owner: Owner, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    return growth_points.tasks(owner)


@router.post("/me/points/check-in", response_model=out.GrowthCheckin)
def points_checkin(owner: Owner):
    return growth_points.checkin(owner)


@router.post("/me/points/referral", response_model=out.ReferralStatus)
def referral(owner: Owner, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    return invite_points.referral_status(owner)

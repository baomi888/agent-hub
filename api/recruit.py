"""招新接口。同步路由由 FastAPI 派发到线程池。"""

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response

from api.auth import _client_ip
from core import quota
from core.auth import get_current_user
from core.recruit_schema import (
    Activity,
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
from service import coverage, points, recruit, recruit_spaces, redemptions

router = APIRouter()
Owner = Annotated[str, Depends(get_current_user)]


@router.get("/spaces")
def spaces(owner: Owner):
    return recruit_spaces.spaces(owner)


@router.post("/spaces/{space_id}/joins")
def join(owner: Owner, space_id: str, body: Join | None = None):
    return recruit_spaces.join(owner, space_id, body.code if body else None)


@router.post("/spaces/{space_id}/invites/preview")
def preview_invite(owner: Owner, space_id: str, body: Join, response: Response):
    response.headers["Cache-Control"] = "no-store"
    recruit_spaces.require(body.code)
    return recruit_spaces.preview_invite(space_id, body.code)


@router.post("/spaces/{space_id}/leave")
def leave(owner: Owner, space_id: str):
    return recruit_spaces.leave(owner, space_id)


@router.post("/ops/spaces/{space_id}/invites")
def invite(owner: Owner, space_id: str, body: Invite, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return recruit_spaces.invite(owner, space_id, body.ttl_hours)


@router.get("/ops/spaces/{space_id}/invites")
def invites(owner: Owner, space_id: str):
    return recruit_spaces.invites(owner, space_id)


@router.delete("/ops/spaces/{space_id}/invites/{invite_id}")
def cancel_invite(owner: Owner, space_id: str, invite_id: str):
    return recruit_spaces.cancel_invite(owner, space_id, invite_id)


@router.get("/ops/spaces/{space_id}/members")
def members(owner: Owner, space_id: str):
    return recruit_spaces.members(owner, space_id)


@router.patch("/ops/spaces/{space_id}/members/{user_id}")
def change_role(owner: Owner, space_id: str, user_id: str, body: RoleChange):
    return recruit_spaces.manage(owner, space_id, user_id, body.role)


@router.post("/ops/spaces/{space_id}/members/{user_id}/{action}")
def membership(owner: Owner, space_id: str, user_id: str, action: Literal["revoke", "restore"]):
    return recruit_spaces.manage(owner, space_id, user_id, action)


@router.post("/ops/spaces/{space_id}/joins/{user_id}/approve")
def approve(owner: Owner, space_id: str, user_id: str):
    return recruit_spaces.approve(owner, space_id, user_id)


@router.post("/ops/activities")
def create(owner: Owner, body: Activity):
    return recruit.create(owner, body)


@router.get("/ops/activities/{aid}")
def inspect_activity(owner: Owner, aid: str):
    return recruit.inspect_activity(owner, aid)


@router.post("/ops/activities/{activity_id}/verify")
def verify(owner: Owner, activity_id: str, body: Verification):
    return points.verify(owner, activity_id, body)


@router.post("/ops/activities/{aid}/{action}")
def change_state(owner: Owner, aid: str, action: Literal["publish", "pause", "resume", "cancel"], body: Version):
    return recruit.change_state(owner, aid, body.version, action)


@router.get("/activities/{aid}")
def detail(owner: Owner, aid: str, channel: str | None = None):
    return recruit.detail(owner, aid, channel)


@router.post("/activities/{aid}/scans")
def scan(aid: str, body: Scan, request: Request):
    """匿名入口不返回活动信息，未知渠道与不可用活动同样应答。"""
    quota.hit(f"recruit:scan:{_client_ip(request)}", limit=120)
    recruit.scan(aid, body)
    return {"ok": True}


@router.get("/ops/activities/{aid}/channels")
def channels(owner: Owner, aid: str):
    return recruit.channels(owner, aid)


@router.post("/activities/{aid}/applications")
def submit(owner: Owner, aid: str, body: Submission):
    return recruit.submit(owner, aid, body)


@router.get("/me/applications")
def mine(owner: Owner):
    return recruit.mine(owner)


@router.get("/me/applications/{app_id}")
def receipt(owner: Owner, app_id: str):
    return recruit.mine(owner, app_id)


@router.patch("/me/applications/{app_id}")
def edit(owner: Owner, app_id: str, body: Edit):
    return recruit.revise(owner, app_id, body.version, body)


@router.post("/me/applications/{app_id}/withdraw")
def withdraw(owner: Owner, app_id: str, body: Version):
    return recruit.revise(owner, app_id, body.version)


@router.post("/ops/applications/{app_id}/assign")
def assign(owner: Owner, app_id: str, body: Assignment):
    return recruit.assign(owner, app_id, body)


@router.get("/ops/applications/{app_id}")
def assigned_form(owner: Owner, app_id: str):
    return recruit.assigned_form(owner, app_id)


@router.post("/ops/applications/{app_id}/review")
def review(owner: Owner, app_id: str, body: Review):
    return recruit.review(owner, app_id, body)


@router.get("/ops/spaces/{space_id}/joins")
def pending_joins(owner: Owner, space_id: str):
    return recruit_spaces.pending_joins(owner, space_id)


@router.get("/ops/spaces/{space_id}/assignments")
def assignments(owner: Owner, space_id: str):
    return recruit.assignments(owner, space_id)


@router.post("/ops/spaces/{space_id}/corrections/confirm")
def confirm_correction(owner: Owner, space_id: str, body: Correction):
    return points.confirm_correction(owner, space_id, body)


@router.post("/ops/rewards/{event_id}/settle")
def settle_reward(owner: Owner, event_id: Code):
    return points.process(owner, event_id)


@router.post("/ops/rewards/{event_id}/reverse")
def reverse_reward(owner: Owner, event_id: Code, body: Reversal):
    return points.process(owner, event_id, body.reason)


@router.get("/me/points")
def my_points(
    owner: Owner,
    response: Response,
    before: int | None = Query(None, gt=0, le=2**63 - 1),
    limit: int = Query(20, ge=1, le=100),
):
    response.headers["Cache-Control"] = "private, no-store"
    return points.mine(owner, before, limit)


@router.get("/ops/spaces/{space_id}/rewards/pending")
def pending_rewards(owner: Owner, space_id: str, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    return points.pending(owner, space_id)


@router.get("/me/points/catalog")
def catalog(owner: Owner, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    return redemptions.catalog()


@router.post("/me/redemptions")
def redeem(owner: Owner, body: Redemption):
    return redemptions.redeem(owner, body)


@router.get("/me/redemptions")
def my_redemptions(owner: Owner, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    return redemptions.mine(owner)


@router.post("/me/redemptions/{order_id}/activate")
def activate_badge(owner: Owner, order_id: Code):
    return redemptions.activate(owner, order_id)


@router.post("/me/redemptions/{order_id}/refund")
def refund_badge(owner: Owner, order_id: Code):
    return redemptions.refund(owner, order_id)


@router.get("/me/badges")
def my_badges(owner: Owner, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    return redemptions.badges(owner)


@router.get("/ops/coverage")
def coverage_report(
    owner: Owner,
    response: Response,
    org: str = Query(min_length=1, max_length=104),
    day: date | None = None,
    roster_version: int | None = Query(None, ge=1, le=2147483647),
):
    response.headers["Cache-Control"] = "private, no-store"
    return coverage.report(owner, org, day, roster_version)


@router.get("/spaces/{space_id}/coverage")
def space_coverage(owner: Owner, space_id: str, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    return coverage.report(owner, space_id, None, None, public=True)

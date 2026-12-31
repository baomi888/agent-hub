"""招新接口。同步路由由 FastAPI 派发到线程池。"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends

from core.auth import get_current_user
from core.recruit_schema import Activity, Assignment, Edit, Review, Submission, Version
from service import recruit

router = APIRouter()
Owner = Annotated[str, Depends(get_current_user)]


@router.get("/spaces")
def spaces(owner: Owner):
    return recruit.spaces(owner)


@router.post("/spaces/{space_id}/joins")
def join(owner: Owner, space_id: str):
    return recruit.join(owner, space_id)


@router.post("/ops/spaces/{space_id}/joins/{user_id}/approve")
def approve(owner: Owner, space_id: str, user_id: str):
    return recruit.approve(owner, space_id, user_id)


@router.post("/ops/activities")
def create(owner: Owner, body: Activity):
    return recruit.create(owner, body)


@router.get("/ops/activities/{aid}")
def inspect_activity(owner: Owner, aid: str):
    return recruit.inspect_activity(owner, aid)


@router.post("/ops/activities/{aid}/{action}")
def change_state(owner: Owner, aid: str, action: Literal["publish", "pause", "resume", "cancel"], body: Version):
    return recruit.change_state(owner, aid, body.version, action)


@router.get("/activities/{aid}")
def detail(owner: Owner, aid: str, channel: str | None = None):
    return recruit.detail(owner, aid, channel)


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
    return recruit.pending_joins(owner, space_id)


@router.get("/ops/spaces/{space_id}/assignments")
def assignments(owner: Owner, space_id: str):
    return recruit.assignments(owner, space_id)

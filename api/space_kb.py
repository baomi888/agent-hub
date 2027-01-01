"""空间资料仅经此路由读取，不授予对个人库的整库访问。"""

from typing import Annotated

from fastapi import APIRouter, Depends, Response
from pydantic import Field, model_validator

from core import config
from core import recruit_responses as out
from core.auth import get_current_user
from core.recruit_schema import Input, Label
from service import space_kb


def no_store(response: Response):
    response.headers["Cache-Control"] = "private, no-store"


router = APIRouter(prefix="/{space_id}/kb", dependencies=[Depends(no_store)])
Owner = Annotated[str, Depends(get_current_user)]


class Share(Input):
    kb_id: Label
    source: str = Field(min_length=1, max_length=255, pattern=r"^[^/\\\x00]+$")
    preview: bool
    model: bool
    expires_at: int = Field(gt=0, le=4102444800)

    @model_validator(mode="after")
    def permissions(self):
        if not (self.preview or self.model):
            raise ValueError("须明确允许预览或模型处理")
        return self


class Query(Input):
    question: str = Field(min_length=1, max_length=2000, pattern=r"\S")
    top_k: int = Field(default=3, ge=1, le=config.TOP_K_MAX)
    answer: bool = False


@router.post("", response_model=out.SpaceGrant)
def submit(owner: Owner, space_id: str, body: Share):
    return space_kb.submit(owner, space_id, body)


@router.get("", response_model=list[out.SpaceGrant])
def documents(owner: Owner, space_id: str, pending: bool = False):
    return space_kb.list_grants(owner, space_id, pending)


@router.get("/history", response_model=list[out.SpaceGrant])
def history(owner: Owner, space_id: str):
    return space_kb.history(owner, space_id)


@router.post("/{grant_id}/approve", response_model=out.GrantState)
def approve(owner: Owner, space_id: str, grant_id: str):
    return space_kb.approve(owner, space_id, grant_id)


@router.delete("/{grant_id}", response_model=out.GrantState)
def revoke(owner: Owner, space_id: str, grant_id: str):
    return space_kb.revoke(owner, space_id, grant_id)


@router.post("/{grant_id}/query", response_model=out.SpaceSearch)
def query(owner: Owner, space_id: str, grant_id: str, body: Query):
    return space_kb.search(owner, space_id, grant_id, body)


@router.get("/{grant_id}/citations/{chunk_id}", response_model=out.SpaceCitation)
def citation(owner: Owner, space_id: str, grant_id: str, chunk_id: str):
    return space_kb.citation(owner, space_id, grant_id, chunk_id)

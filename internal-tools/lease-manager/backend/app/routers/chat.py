from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.dependencies import get_current_owner_id
from app.services.agent import run_chat

router = APIRouter(prefix="/api/chat", tags=["chat"])


class ChatRequest(BaseModel):
    session_id: str
    message: str


class PendingAction(BaseModel):
    action_type: str
    fields: dict[str, Any]


class ChatResponse(BaseModel):
    reply: str
    awaiting_upload_lease_id: str | None = None
    draft_download_path: str | None = None
    pending_action: PendingAction | None = None


@router.post("", response_model=ChatResponse)
async def chat(payload: ChatRequest, owner_id: str = Depends(get_current_owner_id)):
    return await run_chat(owner_id, payload.session_id, payload.message)

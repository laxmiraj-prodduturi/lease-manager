from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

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
async def chat(payload: ChatRequest):
    return await run_chat(payload.session_id, payload.message)

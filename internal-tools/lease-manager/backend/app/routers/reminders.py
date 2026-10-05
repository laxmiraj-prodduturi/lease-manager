"""Reminders for the pages: what needs attention, plus snooze, dismiss and
the owner's own reminders. The chat assistant does the same through its
reminder tools (app/agents/tools/reminders.py) - same service underneath.
"""
from datetime import date

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.dependencies import get_current_owner_id
from app.services import reminders

router = APIRouter(prefix="/api/reminders", tags=["reminders"])


class CreateReminder(BaseModel):
    title: str = Field(min_length=3, max_length=140)
    due_date: date
    note: str = Field(default="", max_length=1000)
    property_id: str | None = None


@router.get("")
async def list_reminders(
    property_id: str | None = None,
    include_snoozed: bool = Query(default=True),
    owner_id: str = Depends(get_current_owner_id),
):
    include = ("open", "snoozed") if include_snoozed else ("open",)
    return await reminders.list_reminders(owner_id, include, property_id)


@router.post("")
async def create_reminder(payload: CreateReminder, owner_id: str = Depends(get_current_owner_id)):
    try:
        return await reminders.create_custom(owner_id, payload.title, payload.due_date, payload.note, payload.property_id)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/{reminder_id}/snooze")
async def snooze_reminder(
    reminder_id: str, days: int = Body(default=7, embed=True, ge=1, le=180), owner_id: str = Depends(get_current_owner_id)
):
    try:
        return await reminders.snooze(owner_id, reminder_id, days)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/{reminder_id}/dismiss")
async def dismiss_reminder(reminder_id: str, owner_id: str = Depends(get_current_owner_id)):
    try:
        return await reminders.dismiss(owner_id, reminder_id)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))

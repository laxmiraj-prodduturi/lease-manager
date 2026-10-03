"""ADK session storage in MongoDB.

Replaces InMemoryRunner's in-process sessions, which were lost on every
restart, never expired, and tied each conversation to the one process that
happened to hold it. With sessions here, any API process can continue any
conversation.

Follows InMemorySessionService's semantics: "app:" and "user:" prefixed
state is shared across sessions (stored once per app / per app+owner),
"temp:" state is never persisted, everything else belongs to the session.
"""
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from google.adk.errors.already_exists_error import AlreadyExistsError
from google.adk.events.event import Event
from google.adk.sessions import _session_util
from google.adk.sessions.base_session_service import (
    BaseSessionService,
    GetSessionConfig,
    ListSessionsResponse,
)
from google.adk.sessions.session import Session
from google.adk.sessions.state import State

from app.agents.store import RETENTION
from app.services.db import _db


def _expiry() -> datetime:
    return datetime.now(timezone.utc) + RETENTION


def _set_ops(prefix: str, delta: dict) -> dict:
    return {f"{prefix}.{k}": v for k, v in delta.items()}


class MongoSessionService(BaseSessionService):
    async def _shared_state(self, app_name: str, user_id: str) -> tuple[dict, dict]:
        db = _db()
        app_doc = await db.agent_user_state.find_one({"app_name": app_name, "user_id": "__app__"})
        user_doc = await db.agent_user_state.find_one({"app_name": app_name, "user_id": user_id})
        return (app_doc or {}).get("state", {}), (user_doc or {}).get("state", {})

    async def _merge(self, session: Session) -> Session:
        app_state, user_state = await self._shared_state(session.app_name, session.user_id)
        for k, v in app_state.items():
            session.state[State.APP_PREFIX + k] = v
        for k, v in user_state.items():
            session.state[State.USER_PREFIX + k] = v
        return session

    async def _write_shared(self, app_name: str, user_id: str, deltas: dict) -> None:
        db = _db()
        for owner, delta in (("__app__", deltas["app"]), (user_id, deltas["user"])):
            if delta:
                await db.agent_user_state.update_one(
                    {"app_name": app_name, "user_id": owner}, {"$set": _set_ops("state", delta)}, upsert=True
                )

    async def create_session(
        self,
        *,
        app_name: str,
        user_id: str,
        state: Optional[dict[str, Any]] = None,
        session_id: Optional[str] = None,
    ) -> Session:
        session_id = (session_id or "").strip() or uuid.uuid4().hex
        deltas = _session_util.extract_state_delta(state or {})
        now = datetime.now(timezone.utc).timestamp()
        doc = {
            "app_name": app_name,
            "user_id": user_id,
            "id": session_id,
            "state": deltas["session"],
            "events": [],
            "last_update_time": now,
            "expires_at": _expiry(),
        }
        try:
            await _db().agent_sessions.insert_one(doc)
        except Exception as e:  # DuplicateKeyError
            if "duplicate key" in str(e).lower():
                raise AlreadyExistsError(f"Session with id {session_id} already exists.") from e
            raise
        await self._write_shared(app_name, user_id, deltas)
        session = Session(
            app_name=app_name, user_id=user_id, id=session_id, state=dict(deltas["session"]), last_update_time=now
        )
        return await self._merge(session)

    async def get_session(
        self,
        *,
        app_name: str,
        user_id: str,
        session_id: str,
        config: Optional[GetSessionConfig] = None,
    ) -> Optional[Session]:
        doc = await _db().agent_sessions.find_one({"app_name": app_name, "user_id": user_id, "id": session_id})
        if doc is None:
            return None
        events = [Event.model_validate(e) for e in doc.get("events", [])]
        if config:
            if config.after_timestamp:
                events = [e for e in events if e.timestamp >= config.after_timestamp]
            if config.num_recent_events is not None:
                events = events[-config.num_recent_events :] if config.num_recent_events else []
        session = Session(
            app_name=app_name,
            user_id=user_id,
            id=session_id,
            state=dict(doc.get("state", {})),
            events=events,
            last_update_time=doc.get("last_update_time", 0.0),
        )
        return await self._merge(session)

    async def list_sessions(self, *, app_name: str, user_id: Optional[str] = None) -> ListSessionsResponse:
        query: dict = {"app_name": app_name}
        if user_id is not None:
            query["user_id"] = user_id
        cursor = _db().agent_sessions.find(query, projection={"events": 0}).sort("last_update_time", 1)
        sessions = []
        for doc in await cursor.to_list(None):
            session = Session(
                app_name=app_name,
                user_id=doc["user_id"],
                id=doc["id"],
                state=dict(doc.get("state", {})),
                last_update_time=doc.get("last_update_time", 0.0),
            )
            sessions.append(await self._merge(session))
        return ListSessionsResponse(sessions=sessions)

    async def delete_session(self, *, app_name: str, user_id: str, session_id: str) -> None:
        await _db().agent_sessions.delete_one({"app_name": app_name, "user_id": user_id, "id": session_id})

    async def get_user_state(self, *, app_name: str, user_id: str) -> dict[str, Any]:
        _, user_state = await self._shared_state(app_name, user_id)
        return dict(user_state)

    async def append_event(self, session: Session, event: Event) -> Event:
        if event.partial:
            return event
        # Updates the in-memory session (and drops temp: keys from the delta).
        event = await super().append_event(session=session, event=event)
        session.last_update_time = event.timestamp

        update: dict = {
            "$push": {"events": event.model_dump(mode="json", exclude_none=True)},
            "$set": {"last_update_time": event.timestamp, "expires_at": _expiry()},
        }
        if event.actions and event.actions.state_delta:
            deltas = _session_util.extract_state_delta(event.actions.state_delta)
            await self._write_shared(session.app_name, session.user_id, deltas)
            update["$set"].update(_set_ops("state", deltas["session"]))
        await _db().agent_sessions.update_one(
            {"app_name": session.app_name, "user_id": session.user_id, "id": session.id}, update
        )
        return event

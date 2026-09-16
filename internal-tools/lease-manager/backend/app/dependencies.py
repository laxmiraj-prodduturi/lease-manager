"""FastAPI dependencies shared across routers.

get_current_owner_id is intentionally the *only* way any router learns
"which owner" - every handler takes `owner_id: str = Depends(...)`
explicitly (not just a router-level dependency) so it's structurally
impossible to call app.services.db without an owner_id in scope.
"""
from fastapi import HTTPException, Request

from app.services import auth


async def get_current_owner_id(request: Request) -> str:
    token = request.cookies.get(auth.COOKIE_NAME)
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    owner_id = auth.decode_access_token(token)
    if not owner_id:
        raise HTTPException(status_code=401, detail="Invalid or expired session")
    return owner_id

import asyncio
from contextlib import asynccontextmanager, suppress

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from app.agents import runtime, store as agent_store
from app import startup_checks
from app.config import settings
from app.routers import access_requests as access_requests_router, agent, audit as audit_router, auth, reminders as reminders_router, documents, leases, properties, settings as settings_router, tenants
from app.services import access_requests, audit, db, password_reset, reminders


@asynccontextmanager
async def lifespan(app: FastAPI):
    startup_checks.check()
    await db.init_indexes()
    await audit.init_indexes()
    await reminders.init_indexes()
    await password_reset.init_indexes()
    await access_requests.init_indexes()
    await agent_store.init_indexes()
    sweeper = asyncio.create_task(runtime.sweep_forever())
    yield
    sweeper.cancel()
    with suppress(asyncio.CancelledError):
        await sweeper


app = FastAPI(title="Lease Manager API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.cors_origin],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(access_requests_router.router)
app.include_router(properties.router)
app.include_router(tenants.router)
app.include_router(leases.router)
app.include_router(agent.router)
app.include_router(documents.router)
app.include_router(settings_router.router)
app.include_router(audit_router.router)
app.include_router(reminders_router.router)


@app.get("/api/health")
def health():
    return {"status": "ok"}



def mount_frontend(app: FastAPI, dist_dir: str) -> None:
    """Serves the built frontend on the same origin as the API. Any path
    that isn't a file in dist gets index.html, since the app does its own
    page switching. Registered last, so every /api route wins."""
    dist = Path(dist_dir).resolve()

    @app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str):
        if path.startswith("api/"):
            raise HTTPException(404)
        file = (dist / path).resolve()
        if path and file.is_file() and file.is_relative_to(dist):
            # Vite fingerprints everything under assets/, so it can be cached for good.
            cache = "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
            return FileResponse(file, headers={"Cache-Control": cache})
        return FileResponse(dist / "index.html", headers={"Cache-Control": "no-cache"})


if settings.frontend_dist:
    mount_frontend(app, settings.frontend_dist)

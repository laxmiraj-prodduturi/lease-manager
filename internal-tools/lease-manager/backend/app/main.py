import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.agents import runtime, store as agent_store
from app import startup_checks
from app.config import settings
from app.routers import agent, audit as audit_router, auth, reminders as reminders_router, documents, leases, properties, settings as settings_router, tenants
from app.services import audit, db, reminders


@asynccontextmanager
async def lifespan(app: FastAPI):
    startup_checks.check()
    await db.init_indexes()
    await audit.init_indexes()
    await reminders.init_indexes()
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

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.routers import chat, leases, properties, tenants

app = FastAPI(title="Lease Manager API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.cors_origin],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(properties.router)
app.include_router(tenants.router)
app.include_router(leases.router)
app.include_router(chat.router)


@app.get("/api/health")
def health():
    return {"status": "ok"}

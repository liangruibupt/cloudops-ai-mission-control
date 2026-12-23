from importlib import metadata
from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.approvals import router as approvals_router
from app.api.automation import router as automation_router
from app.api.cost import router as cost_router
from app.api.investigations import router as investigations_router
from app.auth.dependencies import Principal, get_principal

router = APIRouter()
router.include_router(approvals_router)
router.include_router(automation_router)
router.include_router(cost_router)
router.include_router(investigations_router)


@router.get("/api/v1/me")
def me(principal: Annotated[Principal, Depends(get_principal)]) -> Principal:
    return principal


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/version")
def version() -> dict[str, str]:
    name = "cloudops-ai-mission-control"
    try:
        package_version = metadata.version(name)
    except metadata.PackageNotFoundError:
        package_version = "0.0.0"
    return {"name": name, "version": package_version}

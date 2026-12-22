from importlib import metadata

from fastapi import APIRouter

router = APIRouter()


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

from fastapi import APIRouter

from ai.web.boundary import health as web_health

router = APIRouter(prefix="/web")


@router.get("/health")
def health() -> dict[str, str]:
    return web_health()

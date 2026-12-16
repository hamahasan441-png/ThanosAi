from fastapi import APIRouter

from app.api.v1.agents import router as agents_router
from app.api.v1.ai import router as ai_router
from app.api.v1.amqi import router as amqi_router
from app.api.v1.discovery import router as discovery_router
from app.api.v1.engineering import router as engineering_router
from app.api.v1.health import router as health_router
from app.api.v1.idealab import router as idealab_router
from app.api.v1.improvements import router as improvements_router
from app.api.v1.infinity import router as infinity_router
from app.api.v1.intelligence import router as intelligence_router
from app.api.v1.knowledge import router as knowledge_router
from app.api.v1.market import router as market_router
from app.api.v1.memory import router as memory_router
from app.api.v1.observatory import router as observatory_router
from app.api.v1.quant import router as quant_router
from app.api.v1.reasoning import router as reasoning_router
from app.api.v1.security import ROUTERS as security_routers
from app.api.v1.trading import router as trading_router
from app.api.v1.web import router as web_router
from app.api.v1.workflows import router as workflows_router

api_router = APIRouter()
api_router.include_router(health_router, tags=["system"])
api_router.include_router(ai_router, tags=["ai"])
api_router.include_router(market_router, tags=["market"])
api_router.include_router(agents_router, tags=["agents"])
api_router.include_router(memory_router, tags=["memory"])
api_router.include_router(web_router, tags=["web"])
api_router.include_router(engineering_router, tags=["engineering"])
api_router.include_router(discovery_router, tags=["discovery"])
api_router.include_router(intelligence_router, tags=["intelligence"])
api_router.include_router(workflows_router, tags=["workflows"])
api_router.include_router(quant_router, tags=["quant"])
api_router.include_router(knowledge_router, tags=["knowledge"])
api_router.include_router(reasoning_router, tags=["reasoning"])
api_router.include_router(amqi_router, tags=["amqi"])
api_router.include_router(infinity_router, tags=["infinity"])
api_router.include_router(idealab_router, tags=["idealab"])
api_router.include_router(improvements_router, tags=["improvements"])
api_router.include_router(observatory_router, tags=["observatory"])
api_router.include_router(trading_router, tags=["trading"])
for _r in security_routers:
    api_router.include_router(_r, tags=["security"])

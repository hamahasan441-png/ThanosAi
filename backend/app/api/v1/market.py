"""Historical candle read. Empty or failed downloads are not replaced with prices."""

from datetime import date

import httpx
from fastapi import APIRouter, Query

from app.core.errors import AppError
from research.market_data.dukascopy import INSTRUMENTS, DukascopyError, fetch_day

router = APIRouter(prefix="/market")


@router.get("/candles")
async def candles(
    symbol: str = Query(min_length=3, max_length=12),
    day: date = Query(description="UTC day to read from the Dukascopy archive"),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, object]:
    if symbol.upper() not in INSTRUMENTS:
        raise AppError(
            "unsupported_symbol",
            f"{symbol.upper()} is not in the Dukascopy allowlist",
            status_code=400,
        )
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            rows = await fetch_day(symbol, day, client)
    except DukascopyError as exc:
        raise AppError("market_data_unavailable", str(exc), status_code=502) from exc
    selected = rows[-limit:]
    return {
        "symbol": symbol.upper(),
        "source": "dukascopy",
        "series": "historical",
        "day": day.isoformat(),
        "count": len(selected),
        "candles": [
            {
                "time_sec": candle.time_sec,
                "open": candle.open,
                "high": candle.high,
                "low": candle.low,
                "close": candle.close,
            }
            for candle in selected
        ],
    }

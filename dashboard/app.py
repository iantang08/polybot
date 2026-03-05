"""
FastAPI monitoring dashboard.

Endpoints:
  GET /health       — liveness check
  GET /pnl          — daily P&L
  GET /positions    — open positions
  GET /latency      — latency stats per pipeline step
  GET /markets      — number of tracked markets
"""

from fastapi import FastAPI
from datetime import datetime

from strategy.risk_manager import risk_manager
from strategy.position_manager import position_manager
from market.markets import registry
from utils.metrics import all_stats

app = FastAPI(title="Polybot Dashboard", version="0.1.0")


@app.get("/health")
def health():
    return {"status": "ok", "timestamp": datetime.utcnow().isoformat()}


@app.get("/pnl")
def pnl():
    return {
        "daily_pnl_usdc": round(risk_manager.daily_pnl(), 2),
        "halted": risk_manager._halted,
    }


@app.get("/positions")
def positions():
    return {
        "open_count": position_manager.open_count(),
        "positions": [
            {
                "market": p.market.question,
                "entry_price": p.entry_price,
                "size_usdc": p.size_usdc,
                "age_seconds": round(p.age_seconds(), 1),
                "entry_real_prob": p.entry_real_prob,
                "is_yes": p.is_yes,
            }
            for p in position_manager.all_positions()
        ],
    }


@app.get("/latency")
def latency():
    return all_stats()


@app.get("/markets")
def markets():
    all_markets = registry.all_markets()
    return {
        "total": len(all_markets),
        "sample": [m.question for m in all_markets[:10]],
    }

# Polybot — CLAUDE.md

## Project Overview

Polybot is a **latency sports arbitrage bot** for Polymarket prediction markets.

### The Edge

Sports data APIs (Sportradar) receive stadium sensor data with ~1-2s delay. TV broadcasts lag 15-40s. Polymarket traders watch TV and react late. The arbitrage window is the delta between these two.

```
Stadium Sensors (~0s)
      │
      ▼
Sportradar Push API (~1-2s)
      │
      ▼
[polybot] — detect stale odds → place trade
      │
      ▼
Polymarket CLOB (Polygon/USDC)
      │
      ▼
Market corrects → realize profit
```

---

## Tech Stack

| Layer | Choice |
|---|---|
| Language | Python 3.12+ (asyncio) |
| Sports feed | Sportradar Push API (WebSocket) |
| Market data | Polymarket CLOB WebSocket |
| State cache | Redis (sub-ms reads) |
| Order execution | `py-clob-client` (official) |
| Database | PostgreSQL (trade ledger, P&L) |
| Monitoring | FastAPI dashboard |
| Infra | AWS us-east-1 (co-located with Polymarket) |

---

## Project Structure

```
polybot/
├── CLAUDE.md
├── pyproject.toml
├── .env.example
├── main.py                      # Async entrypoint, orchestrates all tasks
│
├── feeds/                       # Real-time sports data ingestion
│   ├── base.py                  # Abstract feed interface
│   ├── sportradar.py            # Sportradar Push WebSocket client
│   └── game_state.py            # Canonical GameState dataclass
│
├── market/                      # Polymarket integration
│   ├── clob_client.py           # Thin wrapper around py-clob-client
│   ├── orderbook.py             # Live orderbook state via WebSocket
│   ├── markets.py               # Market discovery, maps sport events → market IDs
│   └── price_model.py           # GameState → implied probability conversion
│
├── strategy/
│   ├── arbitrage.py             # Core signal detection: real_prob vs market_mid
│   ├── executor.py              # Order placement, retry, partial fill handling
│   ├── position_manager.py      # Track open positions, auto-exit logic
│   └── risk_manager.py          # Exposure limits, daily loss circuit breaker
│
├── config/
│   ├── settings.py              # Pydantic settings, loaded from .env
│   └── markets.yaml             # Which sports/market types to trade
│
├── utils/
│   ├── logger.py                # Structured JSON logging
│   └── metrics.py               # Latency tracking at each pipeline step
│
└── dashboard/
    └── app.py                   # FastAPI: live P&L, positions, latency histogram
```

---

## Build Order

### Phase 1 — Foundation
1. `pyproject.toml` — deps: `py-clob-client`, `websockets`, `aiohttp`, `redis`, `asyncpg`, `pydantic`, `python-dotenv`, `fastapi`, `uvicorn`
2. `config/settings.py` — Pydantic `BaseSettings`: API keys, wallet private key, risk params
3. `.env.example` — template for all required env vars
4. `feeds/game_state.py` — `GameState` dataclass: sport, home_team, away_team, home_score, away_score, clock, period, event_id, timestamp
5. `feeds/sportradar.py` — WebSocket connection to Sportradar Push, parse score events → `GameState`
6. `market/clob_client.py` — Wrap `py-clob-client`, handle CLOB API key + Polygon wallet auth

### Phase 2 — Market Monitoring
7. `market/orderbook.py` — Stream Polymarket CLOB WebSocket, maintain live `{market_id: {bid, ask, mid}}` state
8. `market/markets.py` — Discover open sports markets on Polymarket, map Sportradar `event_id` → Polymarket `market_id`
9. `market/price_model.py` — Convert `GameState` → win probability (start: lookup tables by sport/score/time)

### Phase 3 — Signal & Execution
10. `strategy/arbitrage.py` — Compare `real_prob` vs `market_mid`, emit signal when `edge > MIN_EDGE_THRESHOLD`
11. `strategy/risk_manager.py` — Max position size (% of bankroll), max daily loss hard stop, per-event cooldown
12. `strategy/executor.py` — Place aggressive limit orders (best ask + aggression offset), handle fills
13. `strategy/position_manager.py` — Track fills, auto-exit when `real_prob ≈ market_mid` (market corrected)

### Phase 4 — Ops
14. `main.py` — `asyncio.gather()` all tasks: feed ingestion, orderbook streaming, arbitrage loop, position manager
15. `utils/metrics.py` — Timestamp at: feed event received, signal fired, order submitted, fill confirmed
16. `dashboard/app.py` — FastAPI endpoints: `/pnl`, `/positions`, `/latency`, `/health`

---

## Core Signal Logic

```python
# strategy/arbitrage.py (pseudocode)
async def check_for_edge(game_state: GameState):
    market_id = await markets.resolve(game_state.event_id)
    if not market_id:
        return

    real_prob = price_model.estimate(game_state)       # e.g. 0.94 after a goal
    market_mid = orderbook.mid_price(market_id)        # e.g. 0.72 (stale)
    edge = real_prob - market_mid                      # 0.22

    if edge > settings.MIN_EDGE_THRESHOLD:             # e.g. 0.05
        size = risk_manager.size_position(edge)
        await executor.buy(market_id, price=market_mid + AGGRESSION, size=size)
```

---

## Latency Budget

| Step | Target |
|---|---|
| Sportradar event → parsed GameState | < 50ms |
| GameState → signal decision | < 10ms |
| Signal → order submitted | < 100ms |
| **Total feed-to-order** | **< 200ms** |

Log actual latency at every step via `utils/metrics.py`.

---

## Risk Controls

- Max single trade: 2-5% of bankroll (configurable)
- Max daily loss: 15% of bankroll → hard stop, halt all trading
- Per-event cooldown: 2s after a fill on an event (no chasing)
- Never hold through period end (high uncertainty → exit before clock hits 0)
- `DRY_RUN=true` by default — paper trade and validate edge before going live

---

## APIs Required

| Service | Purpose | Notes |
|---|---|---|
| **Sportradar** | Real-time push feed | ~$500-2k/mo; start with trial/sandbox |
| **Polymarket CLOB** | Trading | Free; gas fees only (Polygon) |
| **Alchemy or Infura** | Polygon RPC | Free tier sufficient |

---

## Environment Variables (.env)

```
SPORTRADAR_API_KEY=
POLYMARKET_API_KEY=
POLYMARKET_API_SECRET=
POLYMARKET_API_PASSPHRASE=
POLYGON_WALLET_PRIVATE_KEY=
POLYGON_RPC_URL=
REDIS_URL=redis://localhost:6379
DATABASE_URL=postgresql://...
MIN_EDGE_THRESHOLD=0.05
MAX_POSITION_PCT=0.03
MAX_DAILY_LOSS_PCT=0.15
DRY_RUN=true
```

---

## Configuration: markets.yaml

Enables/disables sports and leagues independently:

```yaml
sports:
  soccer:
    enabled: true
    leagues: ["EPL", "LaLiga", "UCL", "MLS"]
  nba:
    enabled: true
  nfl:
    enabled: true
  nhl:
    enabled: false
  mlb:
    enabled: false
  tennis:
    enabled: false
```

---

## Bankroll Notes ($500-$5k range)

- Max single trade: ~$100-250 (3% of $5k)
- Daily loss limit: ~$750 (15% of $5k)
- Min edge threshold: 0.05 (5%) to filter noise

---

## Verification

1. **Unit tests** — `price_model`, `risk_manager` sizing, `arbitrage` edge calculation
2. **Feed test** — Connect to Sportradar sandbox, print parsed `GameState` events live
3. **Orderbook test** — Stream Polymarket CLOB WebSocket, verify bid/ask updates
4. **Dry-run integration** — Full pipeline with `DRY_RUN=true`, signals logged not executed
5. **Latency test** — Measure end-to-end feed-to-signal time, must be < 200ms
6. **Paper trade** — Monitor 48h minimum before committing real capital

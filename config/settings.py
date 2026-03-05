from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    # Sportradar
    sportradar_api_key: str = ""

    # Polymarket CLOB
    polymarket_api_key: str = ""
    polymarket_api_secret: str = ""
    polymarket_api_passphrase: str = ""

    # Polygon
    polygon_wallet_private_key: str = ""
    polygon_rpc_url: str = "https://polygon-rpc.com"

    # Infrastructure
    redis_url: str = "redis://localhost:6379"
    database_url: str = ""

    # Risk controls
    min_edge_threshold: float = Field(default=0.05, description="Minimum edge to trigger a trade")
    max_position_pct: float = Field(default=0.03, description="Max single trade as fraction of bankroll")
    max_daily_loss_pct: float = Field(default=0.15, description="Daily loss limit as fraction of bankroll")
    bankroll_usdc: float = Field(default=1000.0, description="Starting bankroll in USDC")
    order_aggression: float = Field(default=0.01, description="How much above mid to place limit orders")
    event_cooldown_seconds: float = Field(default=2.0, description="Cooldown per event after a fill")

    # Feed selection
    feed_type: str = Field(default="espn", description="'espn' (free, polling) or 'sportradar' (paid, push)")
    espn_poll_interval_seconds: float = Field(default=10.0, description="How often to poll ESPN endpoints")

    # Safety
    dry_run: bool = Field(default=True, description="If true, log signals but do not place orders")

    # Logging
    log_level: str = "INFO"


settings = Settings()

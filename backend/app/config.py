from functools import lru_cache
from typing import Optional, List
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field
import os


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore"
    )

    # App
    app_env: str = "development"
    debug: bool = True
    secret_key: str = "dev-secret-change-in-production"
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    cors_origins: List[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]

    # Database
    database_url: str = "sqlite:///./trading_agent.db"

    # Brokers - Zerodha
    zerodha_api_key: Optional[str] = None
    zerodha_api_secret: Optional[str] = None
    zerodha_access_token: Optional[str] = None
    zerodha_user_id: Optional[str] = None

    # Brokers - Upstox
    upstox_api_key: Optional[str] = None
    upstox_api_secret: Optional[str] = None
    upstox_access_token: Optional[str] = None

    # Brokers - Angel One
    angelone_api_key: Optional[str] = None
    angelone_client_id: Optional[str] = None
    angelone_pin: Optional[str] = None
    angelone_totp_secret: Optional[str] = None

    # Brokers - Fyers
    fyers_app_id: Optional[str] = None
    fyers_secret_key: Optional[str] = None
    fyers_access_token: Optional[str] = None

    # Data APIs
    nse_api_key: Optional[str] = None
    alpha_vantage_api_key: Optional[str] = None
    newsapi_key: Optional[str] = None
    twitter_bearer_token: Optional[str] = None

    # Risk Settings
    default_max_trade_risk_pct: float = 1.0
    default_max_daily_loss_pct: float = 3.0
    default_max_portfolio_risk_pct: float = 10.0
    default_starting_cash: float = 100000.0
    default_max_position_size_pct: float = 10.0

    # Analysis Weights (Composite Scorer)
    weight_technical: float = 0.40
    weight_fundamental: float = 0.25
    weight_options: float = 0.20
    weight_sentiment: float = 0.10
    weight_macro: float = 0.05

    # Scheduler
    scan_interval_minutes: int = 5
    data_refresh_interval_minutes: int = 1
    fundamental_refresh_hours: int = 24
    macro_refresh_hours: int = 6

    # Paper Trading
    paper_mode: bool = True
    auto_execute: bool = True
    manual_pause: bool = False

    # Logging
    log_level: str = "INFO"
    log_file: str = "logs/trading_agent.log"

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"

    @property
    def database_path(self) -> str:
        """Extract file path from sqlite URL"""
        if self.database_url.startswith("sqlite:///"):
            return self.database_url.replace("sqlite:///", "")
        return "./trading_agent.db"


@lru_cache()
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
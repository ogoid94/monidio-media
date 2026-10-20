"""Statistics domain package (M8, PRD §9)."""

from app.stats.router import router as stats_router
from app.stats.service import get_user_stats

__all__ = ["get_user_stats", "stats_router"]

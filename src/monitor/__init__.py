"""Standalone Google OAuth 2.0–protected monitoring dashboard service for Carp Radar Demo."""

from src.monitor.config import MonitorAuthConfig, load_monitor_auth_config

__all__ = [
    "MonitorAuthConfig",
    "load_monitor_auth_config",
]

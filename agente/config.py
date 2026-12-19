"""Configuración del agente. Todo sale de variables de entorno; nada de secretos en el código."""
import os
from dataclasses import dataclass


@dataclass
class Settings:
    mode: str = "draft"              # draft = nada se envía solo; auto = envío automático (requiere autorización)
    model: str = "claude-sonnet-5-5"
    db_path: str = "agent.db"
    app_secret: str = ""             # secreto de la app de Meta, para validar la firma del webhook
    verify_token: str = ""           # token de verificación del webhook
    admin_token: str = ""            # token del panel de supervisión y apagado
    anthropic_api_key: str = ""
    wa_token: str = ""               # token de WhatsApp Cloud API (solo cuando se conecte de verdad)
    phone_number_id: str = ""
    graph_version: str = "v25.0"     # verificar contra la documentación de Meta al conectar
    daily_cost_cap_usd: float = 5.0
    human_hold_hours: float = 12.0   # tras escribir un funcionario, el agente calla este tiempo
    max_bot_replies_per_hour: int = 8
    history_limit: int = 20
    retention_days: int = 180
    timezone: str = "America/Santiago"


def from_env() -> Settings:
    e = os.environ.get
    return Settings(
        mode=e("AGENT_MODE", "draft"),
        model=e("AGENT_MODEL", "claude-sonnet-5-5"),
        db_path=e("AGENT_DB", "agent.db"),
        app_secret=e("META_APP_SECRET", ""),
        verify_token=e("META_VERIFY_TOKEN", ""),
        admin_token=e("ADMIN_TOKEN", ""),
        anthropic_api_key=e("ANTHROPIC_API_KEY", ""),
        wa_token=e("WA_TOKEN", ""),
        phone_number_id=e("WA_PHONE_NUMBER_ID", ""),
        daily_cost_cap_usd=float(e("DAILY_COST_CAP_USD", "5")),
        human_hold_hours=float(e("HUMAN_HOLD_HOURS", "12")),
    )

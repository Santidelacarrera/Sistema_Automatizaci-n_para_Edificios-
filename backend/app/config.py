from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


JWT_POR_DEFECTO = "cambiar-en-produccion"


_RAIZ = Path(__file__).resolve().parents[2]  # raíz del repositorio (en Docker no existe ese archivo: no pasa nada)


class Settings(BaseSettings):
    # Primero el .env de la raíz (el que usa Docker Compose y el asistente), luego el del directorio actual.
    model_config = SettingsConfigDict(env_file=(_RAIZ / ".env", ".env"), extra="ignore")

    entorno: str = "desarrollo"  # desarrollo | produccion
    cors_origins: str = "http://localhost:3000"  # separados por coma
    database_url: str = "sqlite:///./dev.db"
    db_pool_size: int = 10     # conexiones por proceso (API, worker y beat abren las suyas)
    db_pool_timeout: int = 8   # segundos esperando una conexión libre; luego 503 (el lector reintenta, no se cuelga)
    db_max_overflow: int = 10  # conexiones extra en picos; el pooler de Supabase limita el total
    login_max_intentos: int = 5  # fallos por cuenta antes de bloquear
    login_max_intentos_ip: int = 30  # fallos por IP antes de bloquear
    login_ventana_min: int = 15  # ventana y duración del bloqueo
    # Retención de datos personales (días). Ver docs/PRIVACIDAD.md. 0 = no purgar (no recomendado).
    retencion_accesos_dias: int = 180      # bitácora del portón: patentes y códigos de sticker
    retencion_visitas_dias: int = 90       # nombre y patente de visitas ya terminadas
    retencion_eventos_dias: int = 365      # bitácora de eventos y auditoría
    retencion_intentos_login_dias: int = 30
    zona_horaria: str = "America/Santiago"  # hora de pared de los 4 edificios
    jwt_secret: str = JWT_POR_DEFECTO
    jwt_expire_minutes: int = 60 * 8
    redis_url: str = "redis://localhost:6379/0"
    celery_eager: bool = True  # sin broker: ejecuta tareas en el mismo proceso

    # WhatsApp (Evolution API)
    evolution_url: str = ""
    evolution_instance: str = ""
    evolution_apikey: str = ""
    whatsapp_webhook_token: str = ""

    # LLM opcional para clasificar mensajes (Anthropic)
    anthropic_api_key: str = ""
    llm_model: str = "claude-haiku-4-5-20251001"

    # SMTP / SES
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "administracion@example.com"
    # Un proyecto DOCMIND exclusivo por edificio. Las claves sólo se leen del entorno.
    docmind_url: str = ""
    docmind_tenants: dict[str, dict[str, str]] = {}
    whatsapp_cloud_token: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_app_secret: str = ""
    whatsapp_verify_token: str = ""
    payment_gateway_default: str = "sandbox"
    payment_webhook_secret: str = ""
    transbank_commerce_code: str = ""
    transbank_api_key: str = ""
    transbank_env: str = "integracion"
    mercadopago_access_token: str = ""
    khipu_api_key: str = ""
    fcm_server_key: str = ""
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_from_number: str = ""
    mfa_encryption_key: str = ""  # clave Fernet; independiente de JWT_SECRET
    mfa_required_privileged: bool = False  # producción siempre exige MFA a admin/superadmin


settings = Settings()


def validar_para_arranque(cfg: Settings = settings) -> None:
    """Se niega a arrancar con una configuración insegura para producción."""
    import logging
    if cfg.entorno not in ("desarrollo", "produccion"):
        raise RuntimeError("ENTORNO debe ser 'desarrollo' o 'produccion'")
    try:
        ZoneInfo(cfg.zona_horaria)
    except Exception:
        raise RuntimeError(f"ZONA_HORARIA inválida: {cfg.zona_horaria}") from None
    if cfg.jwt_expire_minutes <= 0:
        raise RuntimeError("JWT_EXPIRE_MINUTES debe ser mayor que cero")
    if cfg.db_pool_size <= 0 or cfg.db_pool_timeout <= 0:
        raise RuntimeError("DB_POOL_SIZE y DB_POOL_TIMEOUT deben ser mayores que cero")
    if cfg.login_max_intentos <= 0 or cfg.login_max_intentos_ip <= 0 or cfg.login_ventana_min <= 0:
        raise RuntimeError("Los parámetros de bloqueo de login deben ser mayores que cero")
    if cfg.entorno == "produccion":
        if cfg.jwt_secret == JWT_POR_DEFECTO or len(cfg.jwt_secret) < 32:
            raise RuntimeError("En producción JWT_SECRET debe ser propio y tener al menos 32 caracteres")
        if cfg.database_url.startswith("sqlite"):
            raise RuntimeError("En producción no se usa SQLite: configure DATABASE_URL (PostgreSQL)")
        origs = [o.strip() for o in cfg.cors_origins.split(",") if o.strip()]
        if "*" in origs:
            raise RuntimeError("En producción CORS_ORIGINS no puede incluir '*'")
        if not cfg.mfa_encryption_key:
            raise RuntimeError("En producción MFA_ENCRYPTION_KEY es obligatorio (clave Fernet para MFA de admin/superadmin)")
        try:
            from cryptography.fernet import Fernet
            Fernet(cfg.mfa_encryption_key.encode())
        except (ValueError, TypeError):
            raise RuntimeError("MFA_ENCRYPTION_KEY debe ser una clave Fernet válida") from None
        if cfg.celery_eager or "localhost" in cfg.cors_origins:
            logging.getLogger("edificio.config").warning(
                "Advertencia de despliegue: revise CELERY_EAGER=false y CORS_ORIGINS fuera de localhost en producción"
            )


def ahora_local() -> datetime:
    """Hora de pared en la zona del negocio, sin tzinfo.

    Las fechas que escribe una persona (reservas, ventanas de visita, horarios de reglas) se
    guardan y comparan en esta hora local. Los instantes técnicos (bitácora, lecturas, JWT)
    siguen en UTC con ``utcnow()``.
    """
    return datetime.now(ZoneInfo(settings.zona_horaria)).replace(tzinfo=None)


def hoy_local():
    return ahora_local().date()


def utcnow() -> datetime:
    """Datetime UTC sin tzinfo (consistente entre SQLite y PostgreSQL)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)

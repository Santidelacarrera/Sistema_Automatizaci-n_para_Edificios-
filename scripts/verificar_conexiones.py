"""Verifica, una por una, las conexiones configuradas en .env. No envía mensajes ni modifica datos.

    python scripts/verificar_conexiones.py            # lee la .env de la raíz
    python scripts/verificar_conexiones.py --env ruta/.env

Cada prueba responde OK, FALLÓ o NO CONFIGURADO con el motivo y qué hacer. Ningún secreto se imprime:
las cadenas de conexión y las claves se borran de los mensajes de error antes de mostrarlos.
Código de salida: 0 si nada falló, 1 si algún chequeo falló.
"""
import argparse
import os
import smtplib
import ssl
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, urlparse

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "backend"))

import httpx  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

OK, FALLO, NO_CONFIGURADO = "OK", "FALLÓ", "NO CONFIGURADO"
TIMEOUT = 8


@dataclass(frozen=True)
class Resultado:
    nombre: str
    estado: str
    mensaje: str


def limpiar(texto: str, secretos: list[str]) -> str:
    """Quita de un mensaje cualquier secreto que pudiera aparecer (claves, cadenas de conexión)."""
    for s in sorted({x for x in secretos if x}, key=len, reverse=True):
        texto = texto.replace(s, "****")
    return texto


def _secretos(cfg) -> list[str]:
    extra = [
        cfg.jwt_secret, cfg.mfa_encryption_key, cfg.evolution_apikey, cfg.smtp_password,
        cfg.anthropic_api_key, cfg.whatsapp_webhook_token, getattr(cfg, "redis_url", ""),
        getattr(cfg, "whatsapp_cloud_token", ""), getattr(cfg, "whatsapp_app_secret", ""),
        getattr(cfg, "whatsapp_verify_token", ""), getattr(cfg, "payment_webhook_secret", ""),
        getattr(cfg, "transbank_api_key", ""), getattr(cfg, "mercadopago_access_token", ""),
        getattr(cfg, "khipu_api_key", ""), getattr(cfg, "fcm_server_key", ""),
        getattr(cfg, "twilio_auth_token", ""),
    ]
    if getattr(cfg, "docmind_tenants", None) and isinstance(cfg.docmind_tenants, dict):
        for datos in cfg.docmind_tenants.values():
            if isinstance(datos, dict) and datos.get("api_key"):
                extra.append(str(datos["api_key"]))
    if cfg.database_url:
        try:
            url = make_url(cfg.database_url)
            pw = url.password or ""
            extra += [pw, quote(pw, safe="") if pw else "", cfg.database_url]
        except Exception:  # cadena mal formada: se borra completa
            extra.append(cfg.database_url)
    return extra


def chequear_jwt(cfg) -> Resultado:
    from app.config import JWT_POR_DEFECTO
    if cfg.jwt_secret == JWT_POR_DEFECTO:
        return Resultado("Clave de sesiones (JWT_SECRET)", FALLO, "Es el valor de ejemplo. Ejecute el asistente para generar uno.")
    if cfg.entorno == "produccion" and len(cfg.jwt_secret) < 32:
        return Resultado("Clave de sesiones (JWT_SECRET)", FALLO, "En producción JWT_SECRET debe tener al menos 32 caracteres.")
    return Resultado("Clave de sesiones (JWT_SECRET)", OK, f"largo {len(cfg.jwt_secret)} caracteres")


def chequear_mfa(cfg) -> Resultado:
    nombre = "Clave MFA (MFA_ENCRYPTION_KEY)"
    if not cfg.mfa_encryption_key:
        if cfg.entorno == "produccion":
            return Resultado(nombre, FALLO, "Obligatoria en producción para el segundo factor de administradores.")
        return Resultado(nombre, NO_CONFIGURADO, "Sin MFA_ENCRYPTION_KEY (opcional en desarrollo).")
    try:
        from cryptography.fernet import Fernet
        Fernet(cfg.mfa_encryption_key.encode())
    except (ValueError, TypeError):
        return Resultado(nombre, FALLO, "No es una clave Fernet válida. Genere una con configurar_entorno.py.")
    return Resultado(nombre, OK, "clave Fernet válida")


def chequear_webhook(cfg) -> Resultado:
    nombre = "Token del webhook de WhatsApp"
    if not cfg.whatsapp_webhook_token:
        return Resultado(nombre, NO_CONFIGURADO, "El webhook rechazará todas las llamadas. Ejecute el asistente.")
    if len(cfg.whatsapp_webhook_token) < 32:
        return Resultado(nombre, FALLO, "Muy corto (mínimo 32 caracteres). Vuelva a generarlo con el asistente.")
    return Resultado(nombre, OK, f"configurado (largo {len(cfg.whatsapp_webhook_token)})")


def chequear_base(cfg) -> Resultado:
    nombre = "Base de datos"
    if not cfg.database_url:
        return Resultado(nombre, NO_CONFIGURADO, "Se usaría SQLite local (sólo desarrollo). Ejecute el asistente si usa Supabase.")
    if ":6543/" in cfg.database_url:
        return Resultado(nombre, FALLO, "Puerto 6543 (transaction pooler de Supabase) rompe Alembic y transacciones. Use puerto 5432 (session pooler).")
    from app.db import normalizar_database_url
    db_url = normalizar_database_url(cfg.database_url)
    engine = None
    try:
        engine = create_engine(db_url, connect_args=_args_conexion(db_url), pool_pre_ping=True)
        with engine.connect() as c:
            c.execute(text("SELECT 1"))
    except Exception as e:
        return Resultado(nombre, FALLO, _explicar_error_base(limpiar(str(e), _secretos(cfg))))
    finally:
        if engine is not None:
            engine.dispose()
    return Resultado(nombre, OK, "conexión y SELECT 1 correctos")


def _args_conexion(url: str) -> dict:
    return {"check_same_thread": False} if url.startswith("sqlite") else {"connect_timeout": 6}


def _explicar_error_base(mensaje: str) -> str:
    pistas = {
        "password authentication failed": "Contraseña incorrecta. Revise la clave en el panel de Supabase.",
        "could not translate host": "No se encuentra el servidor. Revise que la cadena se copió completa.",
        "Tenant or user not found": "Usuario del pooler incorrecto: use la cadena 'Session pooler' de Supabase.",
        "timeout": "La base no respondió a tiempo. Revise la red o el firewall.",
        "SSL": "La base exige SSL: agregue sslmode=require a la cadena (el asistente lo hace en Supabase).",
    }
    for clave, ayuda in pistas.items():
        if clave.lower() in mensaje.lower():
            return f"{ayuda} Detalle: {mensaje[:200]}"
    return mensaje[:300]


def chequear_migraciones(cfg) -> Resultado:
    nombre = "Migraciones (Alembic)"
    if not cfg.database_url:
        return Resultado(nombre, NO_CONFIGURADO, "Sin base configurada.")
    from app.db import normalizar_database_url
    db_url = normalizar_database_url(cfg.database_url)
    engine = None
    try:
        from alembic.config import Config
        from alembic.runtime.migration import MigrationContext
        from alembic.script import ScriptDirectory
        acfg = Config(str(RAIZ / "backend" / "alembic.ini"))
        acfg.set_main_option("script_location", str(RAIZ / "backend" / "migrations"))
        head = ScriptDirectory.from_config(acfg).get_current_head()
        engine = create_engine(db_url, connect_args=_args_conexion(db_url))
        with engine.connect() as c:
            actual = MigrationContext.configure(c).get_current_revision()
    except Exception as e:
        return Resultado(nombre, FALLO, limpiar(str(e), _secretos(cfg))[:300])
    finally:
        if engine is not None:
            engine.dispose()
    if actual == head:
        return Resultado(nombre, OK, f"al día (revisión {head})")
    return Resultado(nombre, FALLO, "Faltan migraciones. Ejecute:  cd backend && alembic upgrade head")


def chequear_redis(cfg) -> Resultado:
    nombre = "Redis (cola de tareas)"
    cli = None
    try:
        import redis
        cli = redis.Redis.from_url(cfg.redis_url, socket_timeout=3, socket_connect_timeout=3)
        cli.ping()
    except Exception as e:
        nota = "Sólo es necesario con el worker de Celery (producción)." if cfg.entorno == "produccion" else \
            "Opcional en desarrollo: CELERY_EAGER=true no lo necesita."
        return Resultado(nombre, FALLO if cfg.entorno == "produccion" else NO_CONFIGURADO,
                         f"No responde ({e.__class__.__name__}). {nota}")
    finally:
        if cli is not None:
            try:
                cli.close()
            except Exception:  # noqa: BLE001
                pass
    return Resultado(nombre, OK, "responde PING")


def chequear_smtp(cfg) -> Resultado:
    nombre = "Correo (SMTP)"
    if not cfg.smtp_host:
        return Resultado(nombre, NO_CONFIGURADO, "Sin SMTP_HOST: los correos quedan 'no configurados'.")
    try:
        with smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=TIMEOUT) as s:
            s.ehlo()
            if s.has_extn("starttls"):
                s.starttls(context=ssl.create_default_context())
                s.ehlo()
            elif cfg.smtp_port == 587 or cfg.entorno == "produccion":
                return Resultado(nombre, FALLO, "El servidor SMTP no ofrece STARTTLS; se aborta para proteger credenciales.")
            if cfg.smtp_user:
                s.login(cfg.smtp_user, cfg.smtp_password)
            s.noop()
    except smtplib.SMTPAuthenticationError:
        return Resultado(nombre, FALLO, "El servidor rechazó el usuario o la clave SMTP (no se muestran por seguridad). "
                                        "En SES use las credenciales SMTP de la consola, no las de AWS.")
    except (smtplib.SMTPException, OSError) as e:
        return Resultado(nombre, FALLO, limpiar(f"No se pudo conectar ({e.__class__.__name__}).", _secretos(cfg)))
    return Resultado(nombre, OK, f"conexión y login correctos en {cfg.smtp_host}:{cfg.smtp_port} (no se envió nada)")


def chequear_evolution(cfg) -> Resultado:
    nombre = "WhatsApp (Evolution API)"
    if not (cfg.evolution_url and cfg.evolution_instance and cfg.evolution_apikey):
        return Resultado(nombre, NO_CONFIGURADO, "Faltan EVOLUTION_URL, EVOLUTION_INSTANCE o EVOLUTION_APIKEY.")
    url = f"{cfg.evolution_url.rstrip('/')}/instance/connectionState/{cfg.evolution_instance}"
    try:
        r = httpx.get(url, headers={"apikey": cfg.evolution_apikey}, timeout=TIMEOUT)
    except httpx.HTTPError as e:
        return Resultado(nombre, FALLO, limpiar(f"Sin respuesta del servidor ({e.__class__.__name__}).", _secretos(cfg)))
    if r.status_code in (401, 403):
        return Resultado(nombre, FALLO, "La API key de Evolution fue rechazada.")
    if r.status_code == 404:
        return Resultado(nombre, FALLO, "La instancia no existe con ese nombre. Revise EVOLUTION_INSTANCE.")
    if r.status_code != 200:
        return Resultado(nombre, FALLO, f"Evolution respondió HTTP {r.status_code}.")
    try:
        datos = r.json()
        inst = datos.get("instance") if isinstance(datos, dict) else None
        estado = inst.get("state", "desconocido") if isinstance(inst, dict) else "desconocido"
    except ValueError:
        estado = "desconocido"
    if estado == "open":
        return Resultado(nombre, OK, "instancia conectada (estado 'open')")
    return Resultado(nombre, FALLO, f"La instancia está en estado '{estado}'. Escanee el código QR de la instancia.")


def chequear_anthropic(cfg) -> Resultado:
    nombre = "Clasificación con IA (Anthropic)"
    if not cfg.anthropic_api_key:
        return Resultado(nombre, NO_CONFIGURADO, "Sin clave: los mensajes se clasifican por palabras clave.")
    try:
        r = httpx.get("https://api.anthropic.com/v1/models", timeout=TIMEOUT,
                      headers={"x-api-key": cfg.anthropic_api_key, "anthropic-version": "2023-06-01"})
    except httpx.HTTPError as e:
        return Resultado(nombre, FALLO, f"Sin respuesta ({e.__class__.__name__}).")
    if r.status_code == 200:
        return Resultado(nombre, OK, "clave válida")
    if r.status_code in (401, 403):
        return Resultado(nombre, FALLO, "La clave fue rechazada.")
    return Resultado(nombre, FALLO, f"Anthropic respondió HTTP {r.status_code}.")


def chequear_cors(cfg) -> Resultado:
    nombre = "Orígenes CORS (CORS_ORIGINS)"
    cors = (cfg.cors_origins or "").strip()
    if cfg.entorno == "produccion":
        if not cors:
            return Resultado(nombre, FALLO, "CORS_ORIGINS es obligatorio en producción.")
        if "localhost" in cors or "127.0.0.1" in cors:
            return Resultado(nombre, FALLO, "En producción CORS_ORIGINS no debe apuntar a localhost ni 127.0.0.1.")
    return Resultado(nombre, OK, cors or "(desarrollo)")


def chequear_whatsapp_cloud(cfg) -> Resultado:
    nombre = "WhatsApp Cloud API (Meta)"
    campos = {
        "WHATSAPP_CLOUD_TOKEN": getattr(cfg, "whatsapp_cloud_token", ""),
        "WHATSAPP_PHONE_NUMBER_ID": getattr(cfg, "whatsapp_phone_number_id", ""),
        "WHATSAPP_APP_SECRET": getattr(cfg, "whatsapp_app_secret", ""),
        "WHATSAPP_VERIFY_TOKEN": getattr(cfg, "whatsapp_verify_token", ""),
    }
    presentes = [k for k, v in campos.items() if v]
    if not presentes:
        return Resultado(nombre, NO_CONFIGURADO, "Sin credenciales de Meta Cloud API (opcional si usa Evolution API).")
    faltan = [k for k, v in campos.items() if not v]
    if faltan:
        return Resultado(nombre, FALLO, f"Configuración incompleta; falta(n): {', '.join(faltan)}.")
    return Resultado(nombre, OK, "credenciales y tokens de webhook presentes")


def chequear_pasarela(cfg) -> Resultado:
    nombre = "Pasarela de pagos"
    pref = (getattr(cfg, "payment_gateway_default", "sandbox") or "sandbox").strip().lower()
    if cfg.entorno == "produccion" and pref == "sandbox":
        return Resultado(nombre, FALLO, "PAYMENT_GATEWAY_DEFAULT no puede ser 'sandbox' en producción.")
    activos = []
    if getattr(cfg, "transbank_commerce_code", "") and getattr(cfg, "transbank_api_key", ""):
        activos.append("transbank")
    if getattr(cfg, "mercadopago_access_token", ""):
        activos.append("mercadopago")
    if getattr(cfg, "khipu_api_key", ""):
        activos.append("khipu")
    if not activos:
        if cfg.entorno == "produccion":
            return Resultado(nombre, NO_CONFIGURADO, "Sin pasarela real configurada (los pagos en línea quedan deshabilitados).")
        return Resultado(nombre, OK, "modo sandbox local (sólo desarrollo)")
    return Resultado(nombre, OK, f"habilitada(s): {', '.join(activos)} (predeterminada: {pref})")


def chequear_docmind(cfg) -> Resultado:
    nombre = "Documentos (DOCMIND)"
    url = (getattr(cfg, "docmind_url", "") or "").strip()
    tenants = getattr(cfg, "docmind_tenants", {}) or {}
    if not url and not tenants:
        return Resultado(nombre, NO_CONFIGURADO, "Sin DOCMIND_URL ni DOCMIND_TENANTS (opcional).")
    if not url or not isinstance(tenants, dict) or not tenants:
        return Resultado(nombre, FALLO, "Configuración incompleta: defina tanto DOCMIND_URL como DOCMIND_TENANTS.")
    parsed = urlparse(url)
    seguro = (parsed.scheme == "https" and bool(parsed.hostname)) or (
        cfg.entorno != "produccion" and parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1", "docmind")
    )
    if not seguro or parsed.username or parsed.password or parsed.query or parsed.fragment:
        return Resultado(nombre, FALLO, "DOCMIND_URL inválida (use https:// en producción sin credenciales ni query).")
    from uuid import UUID
    vistos: set[str] = set()
    for eid, datos in tenants.items():
        if not isinstance(datos, dict) or not all(datos.get(k) for k in ("organization_id", "project_id", "api_key")):
            return Resultado(nombre, FALLO, f"Faltan credenciales DOCMIND para el edificio '{eid}'.")
        try:
            UUID(str(datos["organization_id"]))
            pid = str(UUID(str(datos["project_id"])))
        except (ValueError, TypeError, AttributeError):
            return Resultado(nombre, FALLO, f"UUID inválido en DOCMIND_TENANTS para '{eid}'.")
        if pid in vistos:
            return Resultado(nombre, FALLO, "Cada edificio debe tener un project_id de DOCMIND exclusivo.")
        vistos.add(pid)
    return Resultado(nombre, OK, f"{len(tenants)} edificio(s) configurado(s)")


def chequear_lpr(env: dict[str, str] | None = None) -> Resultado:
    nombre = "Traductor LPR"
    fuente = env if env is not None else {}
    claves_lpr = ("LPR_BACKEND_URL", "LPR_EDIFICIO_ID", "LPR_DEVICE_KEY", "LPR_TOKEN_CAMARA")
    if not any(fuente.get(k) for k in (*claves_lpr, "LPR_REDIS_URL", "LPR_ADAPTADOR")):
        return Resultado(nombre, NO_CONFIGURADO, "Sin variables LPR_* (sólo necesario con --profile lpr).")
    faltan = [k for k in ("LPR_EDIFICIO_ID", "LPR_DEVICE_KEY", "LPR_TOKEN_CAMARA") if not fuente.get(k)]
    if faltan:
        return Resultado(nombre, FALLO, f"Faltan variables LPR: {', '.join(faltan)}.")
    from integraciones.lpr import adaptadores
    from integraciones.lpr.config import Config as LprConfig
    lpr_env = dict(fuente)
    lpr_env.setdefault("LPR_BACKEND_URL", "http://api:8000")
    try:
        lcfg = LprConfig.desde_entorno(lpr_env)
        adaptadores.cargar(lcfg.adaptador)
    except Exception as e:
        return Resultado(nombre, FALLO, limpiar(str(e), [fuente.get("LPR_DEVICE_KEY", ""), fuente.get("LPR_TOKEN_CAMARA", "")]))
    if len(lcfg.token_camara) < 16 or len(lcfg.device_key) < 16:
        return Resultado(nombre, FALLO, "LPR_TOKEN_CAMARA y LPR_DEVICE_KEY deben tener al menos 16 caracteres.")
    if lcfg.redis_url:
        cli = None
        try:
            import redis
            cli = redis.Redis.from_url(lcfg.redis_url, socket_timeout=2, socket_connect_timeout=2)
            cli.ping()
        except Exception as e:
            return Resultado(nombre, FALLO, f"LPR_REDIS_URL no responde ({e.__class__.__name__}).")
        finally:
            if cli is not None:
                try:
                    cli.close()
                except Exception:  # noqa: BLE001
                    pass
    return Resultado(nombre, OK, f"edificio={lcfg.edificio_id} adaptador={lcfg.adaptador}")


def _leer_env_archivo(ruta: Path) -> dict[str, str]:
    env = dict(os.environ)
    if ruta.exists():
        for raw in ruta.read_text(encoding="utf-8", errors="replace").splitlines():
            linea = raw.strip()
            if not linea or linea.startswith("#") or "=" not in linea:
                continue
            k, v = linea.split("=", 1)
            env.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    return env


def verificar_todo(cfg, env: dict[str, str] | None = None) -> list[Resultado]:
    return [chequear_jwt(cfg), chequear_mfa(cfg), chequear_cors(cfg), chequear_webhook(cfg),
            chequear_whatsapp_cloud(cfg), chequear_base(cfg), chequear_migraciones(cfg),
            chequear_redis(cfg), chequear_smtp(cfg), chequear_evolution(cfg), chequear_anthropic(cfg),
            chequear_pasarela(cfg), chequear_docmind(cfg), chequear_lpr(env)]


def codigo_salida(resultados: list[Resultado]) -> int:
    return 1 if any(r.estado == FALLO for r in resultados) else 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Verifica las conexiones configuradas en .env (sin enviar mensajes).")
    p.add_argument("--env", default=str(RAIZ / ".env"))
    a = p.parse_args(argv)
    ruta = Path(a.env)
    if not ruta.exists():
        print(f"No existe {ruta}. Ejecute primero: python scripts/configurar_entorno.py", file=sys.stderr)
        return 2
    from app.config import Settings
    cfg = Settings(_env_file=ruta)
    resultados = verificar_todo(cfg, env=_leer_env_archivo(ruta))
    marcas = {OK: "[OK]", FALLO: "[FALLÓ]", NO_CONFIGURADO: "[NO CONFIGURADO]"}
    for r in resultados:
        print(f"{marcas[r.estado]:<18} {r.nombre}: {r.mensaje}")
    print("\nTodo lo marcado OK funciona. FALLÓ requiere corregir la configuración antes de usar esa parte.")
    return codigo_salida(resultados)


if __name__ == "__main__":
    sys.exit(main())

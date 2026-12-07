"""Verificador pre-despliegue: valida secretos, Docker Compose, Caddyfile, Alembic y configuración."""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _cargar_entorno() -> dict[str, str]:
    env = dict(os.environ)
    env_file = ROOT / ".env"
    if env_file.exists():
        for raw in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    return env


def main() -> int:
    env = _cargar_entorno()
    strict_prod = "--prod" in sys.argv or env.get("ENTORNO") == "produccion"

    # 1. Escáner de secretos
    sec = subprocess.run([sys.executable, str(ROOT / "scripts/escaner_secretos.py")], cwd=ROOT)
    if sec.returncode != 0:
        print("ERROR: escaner_secretos.py detectó hallazgos.")
        return 1

    # 2. Validación de docker-compose.yml (incluyendo perfiles lpr y db-local)
    env_file = ROOT / ".env"
    creado_temporal = False
    try:
        if not env_file.exists():
            if not strict_prod or os.environ.get("JWT_SECRET"):
                env_file.write_text("DOMINIO=localhost.localdomain\n", encoding="utf-8")
                creado_temporal = True
            else:
                print("PRODUCCIÓN: Falta archivo .env. Ejecute: python scripts/configurar_entorno.py")
                return 2
        dc_env = os.environ.copy()
        if not dc_env.get("DOMINIO"):
            dc_env["DOMINIO"] = env.get("DOMINIO") or ("pendiente.invalid" if strict_prod else "localhost.localdomain")
        for args in (
            ["docker", "compose", "config", "-q"],
            ["docker", "compose", "--profile", "lpr", "config", "-q"],
            ["docker", "compose", "--profile", "db-local", "config", "-q"],
        ):
            try:
                dc = subprocess.run(args, cwd=ROOT, env=dc_env, capture_output=True, text=True)
            except FileNotFoundError:
                print("ERROR: comando 'docker' no encontrado en PATH.")
                return 1
            if dc.returncode != 0:
                print("ERROR:", " ".join(args), "falló:", dc.stderr)
                return 1
    finally:
        if creado_temporal:
            env_file.unlink(missing_ok=True)

    # 3. Verificación de rutas críticas y bloqueo de rutas internas en Caddyfile
    caddy = (ROOT / "Caddyfile").read_text(encoding="utf-8")
    for ruta in ("/auth/*", "/edificios", "/edificios/*", "/api/*", "/saas/*", "/webhooks/*", "/ws/*", "/ready", "/health", "/lpr/evento"):
        if ruta not in caddy:
            print(f"ERROR: Caddyfile no enruta {ruta}")
            return 1
    for prohibida in ("/docs", "/openapi.json", "/redoc", "/metrics"):
        if prohibida in caddy:
            print(f"ERROR: Caddyfile no debe exponer {prohibida}")
            return 1

    # 4. Cabeza única de Alembic
    heads = subprocess.run(
        [sys.executable, "-m", "alembic", "heads"],
        cwd=ROOT / "backend",
        capture_output=True,
        text=True,
    )
    if heads.returncode != 0 or len([l for l in heads.stdout.splitlines() if l.strip()]) != 1:
        print("ERROR: Alembic no tiene una cabeza única:", heads.stdout, heads.stderr)
        return 1

    # 5. Controles estrictos de producción (si --prod o ENTORNO=produccion)
    if strict_prod:
        from cryptography.fernet import Fernet

        errores = []
        jwt_s = env.get("JWT_SECRET", "")
        if len(jwt_s) < 32 or jwt_s.startswith(("cambiar", "demo")):
            errores.append("JWT_SECRET debe tener >= 32 caracteres y no usar valor de ejemplo.")
        mfa_key = env.get("MFA_ENCRYPTION_KEY", "")
        if not mfa_key:
            errores.append("MFA_ENCRYPTION_KEY es obligatorio en producción.")
        else:
            try:
                Fernet(mfa_key.encode())
            except (ValueError, TypeError):
                errores.append("MFA_ENCRYPTION_KEY no es una clave Fernet válida.")
        if not env.get("CORS_ORIGINS"):
            errores.append("CORS_ORIGINS es obligatorio en producción.")
        dominio = env.get("DOMINIO", "").strip()
        dom_low = dominio.lower()
        if not dominio:
            errores.append("DOMINIO es obligatorio en producción.")
        elif (dom_low.startswith(("http://", "https://")) or "/" in dominio or " " in dominio or ":" in dominio
              or "." not in dominio or dom_low == "localhost" or "ejemplo.cl" in dom_low or "ejemplo.com" in dom_low
              or "tu-dominio" in dom_low or dom_low.endswith((".local", ".invalid"))):
            errores.append("DOMINIO debe ser un dominio público real sin protocolo ni barra (ej. panel.miempresa.cl).")
        db_url = env.get("DATABASE_URL", "")
        db_pw = env.get("DB_PASSWORD", "")
        if db_url and not db_url.startswith(("postgresql://", "postgresql+psycopg://", "postgres://")):
            errores.append("DATABASE_URL debe apuntar a PostgreSQL en producción.")
        if db_url and ":6543/" in db_url:
            errores.append("DATABASE_URL usa puerto 6543 (transaction pooler); use puerto 5432 (session pooler) para Alembic y transacciones.")
        if (not db_url or "@db:" in db_url) and (len(db_pw) < 12 or db_pw.lower().startswith("cambiar")):
            errores.append("DB_PASSWORD debe tener al menos 12 caracteres y no usar 'cambiar'.")
        cors = env.get("CORS_ORIGINS", "")
        if "*" in [o.strip() for o in cors.split(",")]:
            errores.append("CORS_ORIGINS no puede incluir '*' en producción.")
        if "localhost" in cors or "127.0.0.1" in cors:
            errores.append("CORS_ORIGINS no debe apuntar a localhost/127.0.0.1 en producción.")
        if env.get("CELERY_EAGER", "").strip().lower() == "true":
            errores.append("CELERY_EAGER debe ser false en producción.")
        pasarela = (env.get("PAYMENT_GATEWAY_DEFAULT") or "sandbox").strip().lower()
        if pasarela not in ("transbank", "mercadopago", "khipu"):
            errores.append("PAYMENT_GATEWAY_DEFAULT en producción debe ser transbank, mercadopago o khipu (no 'sandbox').")
        if any(env.get(k) for k in ("LPR_BACKEND_URL", "LPR_EDIFICIO_ID", "LPR_DEVICE_KEY", "LPR_TOKEN_CAMARA")):
            faltan_lpr = [k for k in ("LPR_EDIFICIO_ID", "LPR_DEVICE_KEY", "LPR_TOKEN_CAMARA") if not env.get(k)]
            if faltan_lpr:
                errores.append(f"Configuración LPR incompleta; falta(n): {', '.join(faltan_lpr)}.")
            tok_lpr = env.get("LPR_TOKEN_CAMARA", "")
            if tok_lpr and (len(tok_lpr) < 16 or tok_lpr.lower().startswith(("cambiar", "ejemplo"))):
                errores.append("LPR_TOKEN_CAMARA debe tener al menos 16 caracteres y no usar valor de ejemplo.")
            key_lpr = env.get("LPR_DEVICE_KEY", "")
            if key_lpr and (len(key_lpr) < 16 or key_lpr.lower().startswith(("cambiar", "ejemplo", "pegar"))):
                errores.append("LPR_DEVICE_KEY debe tener al menos 16 caracteres y no usar valor de ejemplo.")
        if errores:
            for e in errores:
                print("PRODUCCIÓN:", e)
            return 2

    print("pre_deploy_check OK (head:", heads.stdout.strip(), ")")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

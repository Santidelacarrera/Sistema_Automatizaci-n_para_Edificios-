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

    # 2. Validación de docker-compose.yml (incluyendo perfil lpr)
    env_file = ROOT / ".env"
    creado_temporal = False
    try:
        if not strict_prod and not env_file.exists():
            env_file.write_text("DOMINIO=localhost.localdomain\n", encoding="utf-8")
            creado_temporal = True
        dc_env = os.environ.copy()
        if not strict_prod and not dc_env.get("DOMINIO"):
            dc_env["DOMINIO"] = "localhost.localdomain"
        for args in (["docker", "compose", "config", "-q"], ["docker", "compose", "--profile", "lpr", "config", "-q"]):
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

    # 3. Verificación de rutas críticas en Caddyfile
    caddy = (ROOT / "Caddyfile").read_text(encoding="utf-8")
    for ruta in ("/auth/*", "/edificios/*", "/api/*", "/saas/*", "/webhooks/*", "/ws/*", "/ready", "/health"):
        if ruta not in caddy:
            print(f"ERROR: Caddyfile no enruta {ruta}")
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
        if not env.get("DOMINIO"):
            errores.append("DOMINIO es obligatorio en producción.")
        db_url = env.get("DATABASE_URL", "")
        db_pw = env.get("DB_PASSWORD", "")
        if db_url and not db_url.startswith("postgresql"):
            errores.append("DATABASE_URL debe apuntar a PostgreSQL en producción.")
        if (not db_url or "@db:" in db_url) and (len(db_pw) < 12 or db_pw.lower().startswith("cambiar")):
            errores.append("DB_PASSWORD debe tener al menos 12 caracteres y no usar 'cambiar'.")
        cors = env.get("CORS_ORIGINS", "")
        if "localhost" in cors or "127.0.0.1" in cors:
            errores.append("CORS_ORIGINS no debe apuntar a localhost/127.0.0.1 en producción.")
        if env.get("CELERY_EAGER", "").strip().lower() == "true":
            errores.append("CELERY_EAGER debe ser false en producción.")
        if env.get("PAYMENT_GATEWAY_DEFAULT", "").strip().lower() == "sandbox":
            errores.append("PAYMENT_GATEWAY_DEFAULT no puede ser 'sandbox' en producción.")
        if errores:
            for e in errores:
                print("PRODUCCIÓN:", e)
            return 2

    print("pre_deploy_check OK (head:", heads.stdout.strip(), ")")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

# Checklist de puesta en producción

Lo que el código ya resuelve y lo que sólo puede hacer una persona con acceso al servidor, a las cuentas y al hardware.

## Resuelto en el repositorio
- `ENTORNO=produccion` por defecto en Docker Compose (`api`, `worker`, `beat` y `lpr`): exige `JWT_SECRET` propio, `MFA_ENCRYPTION_KEY` (Fernet) y PostgreSQL, activa HSTS y desactiva `create_all`.
- `/docs`, `/redoc`, `/openapi.json` y `/metrics` no pasan por el proxy público (`Caddyfile`); el proxy enruta `/auth/*`, `/edificios/*`, `/saas/*`, `/api/*`, `/webhooks/*`, `/ws/*`, `/ready`, `/health` y `/lpr/evento` (perfil `lpr`), con límites de cuerpo (`22MB` en cargas/webhooks, `2MB` resto) y cabeceras de seguridad.
- Contenedores endurecidos (`no-new-privileges:true`, `cap_drop: ALL`, `pids_limit: 200`, usuario no-root en API/panel/Redis) y rotación de logs (10 MB x 5 archivos) para no llenar el disco del VPS.
- Redis con healthcheck; `api`, `worker`, `beat` y `lpr` esperan dependencias sanas; `api` y `panel` tienen `HEALTHCHECK` en sus Dockerfiles.
- Migraciones Alembic verificadas hasta `0016_motor_qa_memoria` (cabeza única) y suite de pruebas en SQLite/PostgreSQL, Playwright E2E + axe-core WCAG 2.1 AA, respaldo/restauración (`pg_dump`/`pg_restore`), imágenes Docker y escáner de secretos en CI.
- Diagnóstico operativo visible en el panel (**Administración → Sistema** / `GET /edificios/{id}/diagnostico`) y pre-chequeo automatizado en `scripts/pre_deploy_check.py --prod`.

## Pendiente: requiere acción humana
- [ ] Contratar VPS y dominio; apuntar el DNS; abrir puertos 80 y 443 (docs/PUESTA_EN_MARCHA.md §7).
- [ ] Crear `.env` con `python scripts/configurar_entorno.py` (`ENTORNO`, `DATABASE_URL`, `JWT_SECRET`, `MFA_ENCRYPTION_KEY`, `CORS_ORIGINS`, `DOMINIO`, `PAYMENT_GATEWAY_DEFAULT`) y validar con `python scripts/pre_deploy_check.py --prod`.
- [ ] `docker compose up -d --build` (o `docker compose --profile lpr up -d --build` si hay cámara LPR) y comprobar `https://DOMINIO/ready` (primer certificado real).
- [ ] Migraciones contra Supabase/PostgreSQL de producción (corren al arrancar la API).
- [ ] Cargar la nómina de los 4 edificios (`scripts/seed.py`, `scripts/importar_csv.py`).
- [ ] Evolution API: instancia, QR, webhook con `X-Webhook-Token`; probar un envío y el QR de visita.
- [ ] SMTP/SES: dominio verificado, salir del sandbox, probar `scripts/verificar_conexiones.py`.
- [ ] Programar `scripts/respaldo_db.sh` diario (cron), copiar fuera del servidor y probar una restauración.
- [ ] ESP32: cargar firmware con HTTPS al dominio real; probar relé y lector Wiegand en terreno.
- [ ] Cámara LPR (Hikvision/Dahua): confirmar modelo y adaptador; definir `LPR_EDIFICIO_ID`, `LPR_DEVICE_KEY`, `LPR_TOKEN_CAMARA` y `LPR_REDIS_URL`.
- [ ] Completar la tabla "A quién avisar" de docs/OPERACION.md.
- [ ] Revisar `docs/PRIVACIDAD.md` con el responsable de datos de cada comunidad.

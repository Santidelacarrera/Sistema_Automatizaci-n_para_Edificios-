# Auditoría de seguridad

Fecha de revisión: 2026-11-16. No es una certificación ni un pentest externo.

## Modelo de amenazas

Actores: residente de otra unidad/edificio, conserje sin privilegios financieros, sesión robada,
lector comprometido, webhook falsificado y proveedor externo indisponible. Activos: información personal,
credenciales, fondos, documentos privados y actuadores físicos.

| Frontera | Control existente | Brecha inicial |
|---|---|---|
| Navegador/API | JWT, rol consultado en BD, HTTPS/Caddy, cabeceras | Sin MFA, recuperación ni revocación individual |
| Edificio/recurso | tenant_of y filtros | Auditar todas las rutas, especialmente finanzas y claves foráneas |
| Operación financiera | Rol admin, referencias únicas | Carreras, excedentes no persistidos, cancelación ambigua |
| Transacción/envío | Evento persistido | Efectos de red anteriores al commit |
| Lector/API | Hash de clave, fail-closed, antirrebote | Clave compartida, sin comandos individuales confirmados |
| Archivos | Sólo cartola con límite 5 MB | No existe repositorio documental privado |
| Respaldo/base | Scripts pg_dump/pg_restore | Error de expansión shell activa --clean sin intención |

Los hallazgos A01–A13 y su evidencia están en FULL_PROJECT_AUDIT. Su estado final se registrará en el informe,
incluidos los resultados de escaneo de secretos y dependencias ejecutados en esta sesión.
No se copiarán valores del `.env` al informe. Los tests deben neutralizar adaptadores externos para no emitir mensajes.

## Criterios de verificación

Pruebas de 401/403/404 por rol y recurso, intentos de acceso cruzado, repetición de solicitudes,
rollback sin envío, concurrencia real PostgreSQL, restauración en destino vacío y descarga privada.
El proxy TLS, cifrado de discos, políticas de retención y revisión jurídica necesitan verificación operativa.

## Controles implementados y comprobados

- JWT con expiración obligatoria, principal leído desde BD y versión de sesión. Logout/cambio de rol/contraseña
  revocan sesiones. TOTP cifrado, ventana limitada, código no reutilizable y bloqueo temporal; token de alta MFA
  no autoriza acceso a recursos normales.
- Conserjería no recibe importes del panel ni accede a cobranza, estados de cuenta o dashboard financiero.
- Operaciones de pago y reserva serializadas en PostgreSQL; anticipo persistente, aplicaciones por cargo,
  idempotencia, reversa con motivo y validación de desglose. Datos históricos incompletos rechazan reversa automática.
- Incidencias/documentos/soporte/asambleas autorizados por tenant y recurso. Padrón fijado, voto único por unidad,
  acta cerrada y recibo verificable dentro de la aplicación; no constituye firma legal ni prueba externa inmutable.
- Descargas documentales autorizadas. Consulta IA limitada a documentos seleccionados; citas ajenas se rechazan,
  respuestas sin fuentes se abstienen. No demuestra que cada afirmación del modelo esté sustentada por el fragmento.
- Dispositivos nuevos con clave individual almacenada como hash, rotación, nonce, expiración, confirmación y
  reautenticación. Sólo dispositivos de laboratorio aceptan órdenes de apertura desde el panel nuevo.
- Exportación CSV protege frente a fórmulas. Respuestas de IntegrityError no exponen SQL ni datos internos.
- Los límites comerciales se comprueban bajo bloqueo y se probaron con altas concurrentes. Los contratos no
  conceden permisos globales ni cambian decisiones de acceso físico.

## Análisis ejecutados

`npm audit --omit=dev`: cero vulnerabilidades en el árbol del lockfile examinado (`next` actualizado a `^15.5.29`).
`pip-audit -r backend/requirements.txt`: cero vulnerabilidades conocidas en la resolución auditada inicialmente; el backend
usa rangos sin lockfile, por lo que las instalaciones nuevas deben reevaluarse en el entorno destino.
Escáner de secretos ampliado (`scripts/escaner_secretos.py`): cero hallazgos al cierre. Es heurístico y no
constituye prueba de ausencia de secretos. Ruff pasó los selectores de errores usados por CI.

## Riesgos y trabajo pendiente

1. Recuperación autoservicio de contraseñas implementada con envío por outbox y rate limit (`429`); la pérdida de MFA
   todavía requiere procedimiento operativo verificado y respaldo cifrado separado de `MFA_ENCRYPTION_KEY` (sin códigos
   de emergencia).
2. JWT en `sessionStorage` sigue expuesto si ocurriera XSS; se endurecieron cabeceras (`Permissions-Policy`,
   `X-Permitted-Cross-Domain-Policies`, `Cache-Control: no-store` en `/saas` y `/webhooks`, sanitizador HTML en circulares
   y CORS acotado), pero falta CSP integral y pentest externo (sin certificación SOC 2 / ISO 27001).
3. RBAC de cuatro roles, con bloqueo para que `admin` no edite/anonimice `superadmin`, sin permisos delegables ni RLS
   en PostgreSQL (aislamiento en aplicación).
4. Auditar en infraestructura: privilegios del operador de base, cifrado en reposo, acceso al backup y rotación de secretos.
5. Exportación y anonimización ampliadas a avisos, visitas recurrentes, encuestas, suscripciones push y memoria/auditoría
   IA, más retención de errores y bitácora de portería; el texto libre de incidencias, actas y documentos aún requiere
   criterios de retención jurídica con la comunidad.
6. Adjuntos y documentos validan tamaño, extensión y magic bytes en servidor antes de entregar al motor documental; falta
   escaneo antivirus/cuarentena externo para malware embebido.
7. Outbox con entrega al menos una vez y adaptadores HTTP para Evolution API / Meta Cloud API; Redis/worker locales
   comprobados, falta failover multi-nodo y métricas en producción.
8. Contenedores endurecidos (`no-new-privileges`, `cap_drop: [ALL]`, `pids_limit`) y servidor LPR con límite de cuerpo e
   inspección opcional por perfil; el hardware físico (ESP32 y cámaras LPR) sigue pendiente de validación en terreno.
9. Pasarela de pagos (`Transbank`/`MercadoPago`/`Khipu`) integrada con webhook firmado HMAC-SHA256 e idempotencia; falta
   contratación y pruebas en vivo con credenciales comerciales reales de cada proveedor.
10. Los planes comerciales restringen altas por API y requieren token/credencial real; no gobiernan scripts ejecutados
    directamente sobre la base por un operador.

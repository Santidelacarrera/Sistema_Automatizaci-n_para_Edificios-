-- ==========================================================================
-- ESQUEMA COMPLETO Y DATOS INICIALES PARA 4 EDIFICIOS
-- Generado automáticamente desde migraciones Alembic (hasta head actual)
-- ==========================================================================

BEGIN;

CREATE TABLE alembic_version (
    version_num VARCHAR(32) NOT NULL, 
    CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)
);

-- Running upgrade  -> f1af332eaa4c

CREATE TABLE accesos_log (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    token VARCHAR(80) NOT NULL, 
    punto VARCHAR(40) NOT NULL, 
    permitido BOOLEAN NOT NULL, 
    motivo VARCHAR(120) NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_accesos_log_edificio_id ON accesos_log (edificio_id);

CREATE TABLE edificios (
    id VARCHAR(40) NOT NULL, 
    nombre VARCHAR(120) NOT NULL, 
    cupos_visitas INTEGER NOT NULL, 
    max_estac_por_unidad INTEGER NOT NULL, 
    tolerancia_visita_min INTEGER NOT NULL, 
    device_api_key VARCHAR(80) NOT NULL, 
    PRIMARY KEY (id), 
    UNIQUE (device_api_key)
);

CREATE TABLE eventos (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    tipo VARCHAR(60) NOT NULL, 
    payload JSON NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_eventos_edificio_id ON eventos (edificio_id);

CREATE INDEX ix_eventos_tipo ON eventos (tipo);

CREATE TABLE espacios_comunes (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    nombre VARCHAR(60) NOT NULL, 
    accion VARCHAR(60) NOT NULL, 
    tarifa NUMERIC(12, 2) NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id)
);

CREATE INDEX ix_espacios_comunes_edificio_id ON espacios_comunes (edificio_id);

CREATE TABLE reglas (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    accion VARCHAR(60) NOT NULL, 
    tipo VARCHAR(40) NOT NULL, 
    params JSON NOT NULL, 
    activa BOOLEAN NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id)
);

CREATE INDEX ix_reglas_edificio_id ON reglas (edificio_id);

CREATE TABLE unidades (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    numero VARCHAR(20) NOT NULL, 
    coeficiente NUMERIC(9, 6) NOT NULL, 
    codigo_cobro VARCHAR(30) NOT NULL, 
    estacionamientos INTEGER NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    UNIQUE (codigo_cobro), 
    UNIQUE (edificio_id, numero)
);

CREATE INDEX ix_unidades_edificio_id ON unidades (edificio_id);

CREATE TABLE cargos (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    unidad_id INTEGER NOT NULL, 
    periodo VARCHAR(7) NOT NULL, 
    concepto VARCHAR(80) NOT NULL, 
    monto NUMERIC(14, 2) NOT NULL, 
    saldo NUMERIC(14, 2) NOT NULL, 
    vencimiento DATE, 
    PRIMARY KEY (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(unidad_id) REFERENCES unidades (id)
);

CREATE INDEX ix_cargos_edificio_id ON cargos (edificio_id);

CREATE INDEX ix_cargos_unidad_id ON cargos (unidad_id);

CREATE TABLE lecturas_medidor (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    unidad_id INTEGER NOT NULL, 
    periodo VARCHAR(7) NOT NULL, 
    servicio VARCHAR(20) NOT NULL, 
    consumo NUMERIC(14, 3) NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(unidad_id) REFERENCES unidades (id), 
    UNIQUE (unidad_id, periodo, servicio)
);

CREATE INDEX ix_lecturas_medidor_edificio_id ON lecturas_medidor (edificio_id);

CREATE TABLE pagos (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    unidad_id INTEGER, 
    monto NUMERIC(14, 2) NOT NULL, 
    fecha DATE NOT NULL, 
    referencia VARCHAR(200) NOT NULL, 
    ref_banco VARCHAR(80) NOT NULL, 
    conciliado BOOLEAN NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(unidad_id) REFERENCES unidades (id), 
    UNIQUE (edificio_id, ref_banco)
);

CREATE INDEX ix_pagos_edificio_id ON pagos (edificio_id);

CREATE TABLE reservas_espacio (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    espacio_id INTEGER NOT NULL, 
    unidad_id INTEGER NOT NULL, 
    desde TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    hasta TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    estado VARCHAR(20) NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(espacio_id) REFERENCES espacios_comunes (id), 
    FOREIGN KEY(unidad_id) REFERENCES unidades (id)
);

CREATE INDEX ix_reservas_espacio_edificio_id ON reservas_espacio (edificio_id);

CREATE TYPE rol AS ENUM ('superadmin', 'admin', 'residente', 'conserje');

CREATE TABLE residentes (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    unidad_id INTEGER NOT NULL, 
    nombre VARCHAR(120) NOT NULL, 
    rut VARCHAR(15) NOT NULL, 
    email VARCHAR(160) NOT NULL, 
    telefono VARCHAR(20) NOT NULL, 
    password_hash VARCHAR(200) NOT NULL, 
    rol rol NOT NULL, 
    activo BOOLEAN NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(unidad_id) REFERENCES unidades (id)
);

CREATE INDEX ix_residentes_edificio_id ON residentes (edificio_id);

CREATE INDEX ix_residentes_rut ON residentes (rut);

CREATE INDEX ix_residentes_telefono ON residentes (telefono);

CREATE TYPE estadovisita AS ENUM ('reservada', 'llego', 'no_show', 'cancelada');

CREATE TABLE visitas (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    unidad_id INTEGER NOT NULL, 
    nombre_visita VARCHAR(120) NOT NULL, 
    patente VARCHAR(12) NOT NULL, 
    usa_estacionamiento BOOLEAN NOT NULL, 
    desde TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    hasta TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    codigo_qr VARCHAR(64) NOT NULL, 
    usos_max INTEGER NOT NULL, 
    usos INTEGER NOT NULL, 
    estado estadovisita NOT NULL, 
    llegada_at TIMESTAMP WITHOUT TIME ZONE, 
    PRIMARY KEY (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(unidad_id) REFERENCES unidades (id), 
    UNIQUE (codigo_qr)
);

CREATE INDEX ix_visitas_edificio_id ON visitas (edificio_id);

CREATE INDEX ix_visitas_ventana ON visitas (edificio_id, desde, hasta);

CREATE TYPE tipotag AS ENUM ('vehicular', 'peatonal');

CREATE TABLE tags (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    unidad_id INTEGER NOT NULL, 
    residente_id INTEGER, 
    uid VARCHAR(40) NOT NULL, 
    tipo tipotag NOT NULL, 
    activo BOOLEAN NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(residente_id) REFERENCES residentes (id), 
    FOREIGN KEY(unidad_id) REFERENCES unidades (id), 
    UNIQUE (edificio_id, uid)
);

CREATE INDEX ix_tags_edificio_id ON tags (edificio_id);

CREATE TABLE vehiculos (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    unidad_id INTEGER NOT NULL, 
    patente VARCHAR(10) NOT NULL, 
    descripcion VARCHAR(80) NOT NULL, 
    tag_id INTEGER, 
    activo BOOLEAN NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(tag_id) REFERENCES tags (id), 
    FOREIGN KEY(unidad_id) REFERENCES unidades (id), 
    UNIQUE (edificio_id, patente)
);

CREATE INDEX ix_vehiculos_edificio_id ON vehiculos (edificio_id);

CREATE INDEX ix_vehiculos_unidad_id ON vehiculos (unidad_id);

INSERT INTO alembic_version (version_num) VALUES ('f1af332eaa4c') RETURNING alembic_version.version_num;

-- Running upgrade f1af332eaa4c -> 0002_stickers

ALTER TABLE tags ADD COLUMN estado VARCHAR(12) DEFAULT 'activo' NOT NULL;

ALTER TABLE tags ADD COLUMN formato VARCHAR(12) DEFAULT 'epc' NOT NULL;

ALTER TABLE tags ADD COLUMN fecha_alta TIMESTAMP WITHOUT TIME ZONE;

ALTER TABLE tags ADD COLUMN ultima_lectura TIMESTAMP WITHOUT TIME ZONE;

UPDATE tags SET estado = 'bloqueado' WHERE activo = false;

UPDATE tags SET fecha_alta = CURRENT_TIMESTAMP WHERE fecha_alta IS NULL;

ALTER TABLE tags ALTER COLUMN fecha_alta SET NOT NULL;

ALTER TABLE tags DROP COLUMN activo;

ALTER TABLE edificios ADD COLUMN modo_acceso VARCHAR(30) DEFAULT 'sticker_o_patente' NOT NULL;

ALTER TABLE edificios ADD COLUMN ventana_coincidencia_s INTEGER DEFAULT '10' NOT NULL;

ALTER TABLE edificios ADD COLUMN antirrebote_s INTEGER DEFAULT '3' NOT NULL;

ALTER TABLE edificios ADD COLUMN anti_passback BOOLEAN DEFAULT false NOT NULL;

ALTER TABLE edificios ADD COLUMN umbral_confianza_patente FLOAT DEFAULT '0.85' NOT NULL;

ALTER TABLE vehiculos ADD COLUMN adentro BOOLEAN DEFAULT false NOT NULL;

ALTER TABLE accesos_log ADD COLUMN fuente VARCHAR(12) DEFAULT '' NOT NULL;

ALTER TABLE accesos_log ALTER COLUMN motivo TYPE VARCHAR(160);

CREATE TABLE lecturas_pendientes (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    punto VARCHAR(40) NOT NULL, 
    fuente VARCHAR(12) NOT NULL, 
    valor VARCHAR(80) NOT NULL, 
    vehiculo_id INTEGER, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(vehiculo_id) REFERENCES vehiculos (id)
);

CREATE INDEX ix_lecturas_pendientes_edificio_id ON lecturas_pendientes (edificio_id);

UPDATE alembic_version SET version_num='0002_stickers' WHERE alembic_version.version_num = 'f1af332eaa4c';

-- Running upgrade 0002_stickers -> 0003_intentos_login

CREATE TABLE intentos_login (
    id SERIAL NOT NULL, 
    clave VARCHAR(220) NOT NULL, 
    ip VARCHAR(64) DEFAULT '' NOT NULL, 
    exitoso BOOLEAN DEFAULT false NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_intentos_login_clave ON intentos_login (clave);

CREATE INDEX ix_intentos_login_ip ON intentos_login (ip);

CREATE INDEX ix_intentos_login_creado ON intentos_login (creado);

UPDATE alembic_version SET version_num='0003_intentos_login' WHERE alembic_version.version_num = '0002_stickers';

-- Running upgrade 0003_intentos_login -> 0004_clave_dispositivo_hash

UPDATE alembic_version SET version_num='0004_clave_dispositivo_hash' WHERE alembic_version.version_num = '0003_intentos_login';

-- Running upgrade 0004_clave_dispositivo_hash -> 0005_conversaciones_wa

CREATE TABLE conversaciones_wa (
    id SERIAL NOT NULL, 
    telefono VARCHAR(20) NOT NULL, 
    estado VARCHAR(20) NOT NULL, 
    datos JSON NOT NULL, 
    actualizado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    UNIQUE (telefono)
);

CREATE TABLE mensajes_wa (
    id SERIAL NOT NULL, 
    msg_id VARCHAR(120) NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    UNIQUE (msg_id)
);

CREATE INDEX ix_mensajes_wa_creado ON mensajes_wa (creado);

UPDATE alembic_version SET version_num='0005_conversaciones_wa' WHERE alembic_version.version_num = '0004_clave_dispositivo_hash';

-- Running upgrade 0005_conversaciones_wa -> 0006_comunidad

ALTER TABLE espacios_comunes ADD COLUMN aforo INTEGER DEFAULT '0' NOT NULL;

ALTER TABLE reservas_espacio ADD COLUMN asistentes INTEGER DEFAULT '0' NOT NULL;

CREATE TABLE comunicados (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    titulo VARCHAR(160) NOT NULL, 
    cuerpo VARCHAR(4000) NOT NULL, 
    categoria VARCHAR(20) DEFAULT 'aviso' NOT NULL, 
    fijado BOOLEAN DEFAULT false NOT NULL, 
    publicado_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    vigente_hasta TIMESTAMP WITHOUT TIME ZONE, 
    autor_id INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(autor_id) REFERENCES residentes (id)
);

CREATE INDEX ix_comunicados_edificio_id ON comunicados (edificio_id);

CREATE TABLE encomiendas (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    unidad_id INTEGER NOT NULL, 
    transportista VARCHAR(60) DEFAULT '' NOT NULL, 
    remitente VARCHAR(120) DEFAULT '' NOT NULL, 
    descripcion VARCHAR(200) DEFAULT '' NOT NULL, 
    estado VARCHAR(12) DEFAULT 'pendiente' NOT NULL, 
    recibida_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    recibida_por_id INTEGER, 
    entregada_at TIMESTAMP WITHOUT TIME ZONE, 
    entregada_por_id INTEGER, 
    retirada_por VARCHAR(120) DEFAULT '' NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(unidad_id) REFERENCES unidades (id), 
    FOREIGN KEY(recibida_por_id) REFERENCES residentes (id), 
    FOREIGN KEY(entregada_por_id) REFERENCES residentes (id)
);

CREATE INDEX ix_encomiendas_edificio_id ON encomiendas (edificio_id);

CREATE INDEX ix_encomiendas_unidad_id ON encomiendas (unidad_id);

CREATE INDEX ix_encomiendas_estado ON encomiendas (estado);

CREATE TABLE avisos_pago (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    unidad_id INTEGER NOT NULL, 
    residente_id INTEGER, 
    monto NUMERIC(14, 2) NOT NULL, 
    banco VARCHAR(60) NOT NULL, 
    nro_operacion VARCHAR(40) NOT NULL, 
    fecha_transferencia DATE NOT NULL, 
    estado VARCHAR(12) DEFAULT 'pendiente' NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    resuelto_at TIMESTAMP WITHOUT TIME ZONE, 
    motivo VARCHAR(200) DEFAULT '' NOT NULL, 
    PRIMARY KEY (id), 
    UNIQUE (edificio_id, banco, nro_operacion), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(unidad_id) REFERENCES unidades (id), 
    FOREIGN KEY(residente_id) REFERENCES residentes (id)
);

CREATE INDEX ix_avisos_pago_estado ON avisos_pago (estado);

CREATE INDEX ix_avisos_pago_unidad_id ON avisos_pago (unidad_id);

CREATE INDEX ix_avisos_pago_edificio_id ON avisos_pago (edificio_id);

UPDATE alembic_version SET version_num='0006_comunidad' WHERE alembic_version.version_num = '0005_conversaciones_wa';

-- Running upgrade 0006_comunidad -> 0007_cargo_categoria

ALTER TABLE cargos ADD COLUMN categoria VARCHAR(20) DEFAULT '' NOT NULL;

UPDATE alembic_version SET version_num='0007_cargo_categoria' WHERE alembic_version.version_num = '0006_comunidad';

-- Running upgrade 0007_cargo_categoria -> 0008_operaciones

CREATE TABLE automatizaciones_config (
    edificio_id VARCHAR(40) NOT NULL, 
    activa BOOLEAN NOT NULL, 
    recordatorios_pago BOOLEAN NOT NULL, 
    contratos_dias INTEGER NOT NULL, 
    max_notificaciones INTEGER NOT NULL, 
    PRIMARY KEY (edificio_id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id)
);

CREATE TABLE proveedores (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    nombre VARCHAR(120) NOT NULL, 
    rut VARCHAR(15) NOT NULL, 
    contacto VARCHAR(160) NOT NULL, 
    servicio VARCHAR(160) NOT NULL, 
    contrato_hasta DATE, 
    activo BOOLEAN NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    UNIQUE (edificio_id, rut)
);

CREATE INDEX ix_proveedores_edificio_id ON proveedores (edificio_id);

CREATE TABLE aplicaciones_pago (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    pago_id INTEGER NOT NULL, 
    cargo_id INTEGER NOT NULL, 
    monto NUMERIC(14, 2) NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(cargo_id) REFERENCES cargos (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(pago_id) REFERENCES pagos (id)
);

CREATE INDEX ix_aplicaciones_pago_cargo_id ON aplicaciones_pago (cargo_id);

CREATE INDEX ix_aplicaciones_pago_edificio_id ON aplicaciones_pago (edificio_id);

CREATE INDEX ix_aplicaciones_pago_pago_id ON aplicaciones_pago (pago_id);

CREATE TABLE asambleas (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    titulo VARCHAR(160) NOT NULL, 
    agenda TEXT NOT NULL, 
    fecha TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    estado VARCHAR(20) NOT NULL, 
    opciones JSON NOT NULL, 
    acta TEXT NOT NULL, 
    creado_por INTEGER NOT NULL, 
    cerrada TIMESTAMP WITHOUT TIME ZONE, 
    PRIMARY KEY (id), 
    FOREIGN KEY(creado_por) REFERENCES residentes (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id)
);

CREATE INDEX ix_asambleas_edificio_id ON asambleas (edificio_id);

CREATE TABLE documentos (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    externo_id VARCHAR(36) NOT NULL, 
    titulo VARCHAR(160) NOT NULL, 
    categoria VARCHAR(30) NOT NULL, 
    publico_comunidad BOOLEAN NOT NULL, 
    vence DATE, 
    creado_por INTEGER NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(creado_por) REFERENCES residentes (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    UNIQUE (edificio_id, externo_id)
);

CREATE INDEX ix_documentos_edificio_id ON documentos (edificio_id);

CREATE TABLE incidencias (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    unidad_id INTEGER, 
    autor_id INTEGER NOT NULL, 
    titulo VARCHAR(160) NOT NULL, 
    descripcion TEXT NOT NULL, 
    prioridad VARCHAR(12) NOT NULL, 
    estado VARCHAR(20) NOT NULL, 
    responsable_id INTEGER, 
    vencimiento DATE, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    actualizado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    version INTEGER NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(autor_id) REFERENCES residentes (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(responsable_id) REFERENCES residentes (id), 
    FOREIGN KEY(unidad_id) REFERENCES unidades (id)
);

CREATE INDEX ix_incidencias_edificio_id ON incidencias (edificio_id);

CREATE INDEX ix_incidencias_estado ON incidencias (estado);

CREATE TABLE notificaciones (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    residente_id INTEGER NOT NULL, 
    clave VARCHAR(120) NOT NULL, 
    canal VARCHAR(12) NOT NULL, 
    titulo VARCHAR(160) NOT NULL, 
    texto TEXT NOT NULL, 
    estado VARCHAR(20) NOT NULL, 
    intentos INTEGER NOT NULL, 
    proximo_intento TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    ultimo_error VARCHAR(200) NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    leido TIMESTAMP WITHOUT TIME ZONE, 
    PRIMARY KEY (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(residente_id) REFERENCES residentes (id), 
    UNIQUE (residente_id, clave, canal)
);

CREATE INDEX ix_notificaciones_edificio_id ON notificaciones (edificio_id);

CREATE INDEX ix_notificaciones_estado ON notificaciones (estado);

CREATE INDEX ix_notificaciones_residente_id ON notificaciones (residente_id);

CREATE TABLE comentarios_incidencia (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    incidencia_id INTEGER NOT NULL, 
    autor_id INTEGER NOT NULL, 
    texto TEXT NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(autor_id) REFERENCES residentes (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(incidencia_id) REFERENCES incidencias (id)
);

CREATE INDEX ix_comentarios_incidencia_edificio_id ON comentarios_incidencia (edificio_id);

CREATE INDEX ix_comentarios_incidencia_incidencia_id ON comentarios_incidencia (incidencia_id);

CREATE TABLE ordenes_trabajo (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    incidencia_id INTEGER NOT NULL, 
    proveedor_id INTEGER NOT NULL, 
    detalle TEXT NOT NULL, 
    presupuesto NUMERIC(14, 2) NOT NULL, 
    estado VARCHAR(20) NOT NULL, 
    aprobada_por INTEGER, 
    evaluacion INTEGER, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(aprobada_por) REFERENCES residentes (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(incidencia_id) REFERENCES incidencias (id), 
    FOREIGN KEY(proveedor_id) REFERENCES proveedores (id), 
    UNIQUE (incidencia_id)
);

CREATE INDEX ix_ordenes_trabajo_edificio_id ON ordenes_trabajo (edificio_id);

CREATE TABLE participantes_asamblea (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    asamblea_id INTEGER NOT NULL, 
    unidad_id INTEGER NOT NULL, 
    residente_id INTEGER NOT NULL, 
    coeficiente NUMERIC(9, 6) NOT NULL, 
    presente BOOLEAN NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(asamblea_id) REFERENCES asambleas (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(residente_id) REFERENCES residentes (id), 
    FOREIGN KEY(unidad_id) REFERENCES unidades (id), 
    UNIQUE (asamblea_id, residente_id), 
    UNIQUE (asamblea_id, unidad_id)
);

CREATE INDEX ix_participantes_asamblea_asamblea_id ON participantes_asamblea (asamblea_id);

CREATE INDEX ix_participantes_asamblea_edificio_id ON participantes_asamblea (edificio_id);

CREATE TABLE planes_mantenimiento (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    titulo VARCHAR(160) NOT NULL, 
    responsable_id INTEGER NOT NULL, 
    intervalo_dias INTEGER NOT NULL, 
    proxima_fecha DATE NOT NULL, 
    activo BOOLEAN NOT NULL, 
    ultima_incidencia_id INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(responsable_id) REFERENCES residentes (id), 
    FOREIGN KEY(ultima_incidencia_id) REFERENCES incidencias (id)
);

CREATE INDEX ix_planes_mantenimiento_edificio_id ON planes_mantenimiento (edificio_id);

CREATE INDEX ix_planes_mantenimiento_proxima_fecha ON planes_mantenimiento (proxima_fecha);

CREATE TABLE votos (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    asamblea_id INTEGER NOT NULL, 
    participante_id INTEGER NOT NULL, 
    opcion INTEGER NOT NULL, 
    recibo VARCHAR(64) NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(asamblea_id) REFERENCES asambleas (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(participante_id) REFERENCES participantes_asamblea (id), 
    UNIQUE (participante_id), 
    UNIQUE (recibo)
);

CREATE INDEX ix_votos_asamblea_id ON votos (asamblea_id);

CREATE INDEX ix_votos_edificio_id ON votos (edificio_id);

ALTER TABLE edificios ADD COLUMN activo BOOLEAN DEFAULT 'true' NOT NULL;

ALTER TABLE pagos ADD COLUMN excedente NUMERIC(14, 2) DEFAULT '0' NOT NULL;

ALTER TABLE pagos ADD COLUMN revertido BOOLEAN DEFAULT 'false' NOT NULL;

ALTER TABLE pagos ADD COLUMN duplicado_de_id INTEGER;

ALTER TABLE pagos ADD CONSTRAINT fk_pagos_duplicado FOREIGN KEY(duplicado_de_id) REFERENCES pagos (id);

ALTER TABLE reservas_espacio ADD COLUMN cargo_id INTEGER;

ALTER TABLE reservas_espacio ADD CONSTRAINT uq_reserva_cargo UNIQUE (cargo_id);

ALTER TABLE reservas_espacio ADD CONSTRAINT fk_reserva_cargo FOREIGN KEY(cargo_id) REFERENCES cargos (id);

ALTER TABLE residentes ADD COLUMN session_version INTEGER DEFAULT '0' NOT NULL;

ALTER TABLE unidades ADD COLUMN saldo_favor NUMERIC(14, 2) DEFAULT '0' NOT NULL;

UPDATE alembic_version SET version_num='0008_operaciones' WHERE alembic_version.version_num = '0007_cargo_categoria';

-- Running upgrade 0008_operaciones -> 0009_mfa

CREATE TABLE segundos_factores (
    residente_id INTEGER NOT NULL, 
    secreto_cifrado VARCHAR(500) NOT NULL, 
    activo BOOLEAN NOT NULL, 
    ultimo_paso INTEGER NOT NULL, 
    intentos INTEGER NOT NULL, 
    bloqueado_hasta TIMESTAMP WITHOUT TIME ZONE, 
    PRIMARY KEY (residente_id), 
    FOREIGN KEY(residente_id) REFERENCES residentes (id)
);

UPDATE alembic_version SET version_num='0009_mfa' WHERE alembic_version.version_num = '0008_operaciones';

-- Running upgrade 0009_mfa -> 0010_iot

CREATE TABLE dispositivos (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    nombre VARCHAR(80) NOT NULL, 
    punto VARCHAR(40) NOT NULL, 
    clave_hash VARCHAR(64) NOT NULL, 
    activo BOOLEAN NOT NULL, 
    laboratorio BOOLEAN NOT NULL, 
    firmware VARCHAR(80) NOT NULL, 
    ultima_comunicacion TIMESTAMP WITHOUT TIME ZONE, 
    bateria INTEGER, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    incidencia_id INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(incidencia_id) REFERENCES incidencias (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    UNIQUE (clave_hash), 
    UNIQUE (edificio_id, nombre)
);

CREATE INDEX ix_dispositivos_edificio_id ON dispositivos (edificio_id);

CREATE TABLE comandos_acceso (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    dispositivo_id INTEGER NOT NULL, 
    actor_id INTEGER NOT NULL, 
    idempotencia VARCHAR(64) NOT NULL, 
    nonce VARCHAR(64) NOT NULL, 
    motivo VARCHAR(200) NOT NULL, 
    estado VARCHAR(20) NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    expira TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    confirmado TIMESTAMP WITHOUT TIME ZONE, 
    PRIMARY KEY (id), 
    FOREIGN KEY(actor_id) REFERENCES residentes (id), 
    FOREIGN KEY(dispositivo_id) REFERENCES dispositivos (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    UNIQUE (dispositivo_id, idempotencia)
);

CREATE INDEX ix_comandos_acceso_dispositivo_id ON comandos_acceso (dispositivo_id);

CREATE INDEX ix_comandos_acceso_edificio_id ON comandos_acceso (edificio_id);

UPDATE alembic_version SET version_num='0010_iot' WHERE alembic_version.version_num = '0009_mfa';

-- Running upgrade 0010_iot -> 0011_comercial

CREATE TABLE clientes_saas (
    id SERIAL NOT NULL, 
    nombre VARCHAR(160) NOT NULL, 
    rut VARCHAR(15) NOT NULL, 
    contacto VARCHAR(160) NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    UNIQUE (rut)
);

CREATE TABLE planes_comerciales (
    id SERIAL NOT NULL, 
    nombre VARCHAR(100) NOT NULL, 
    precio_mensual NUMERIC(14, 2) NOT NULL, 
    max_unidades INTEGER NOT NULL, 
    max_residentes INTEGER NOT NULL, 
    max_dispositivos INTEGER NOT NULL, 
    activo BOOLEAN NOT NULL, 
    PRIMARY KEY (id), 
    UNIQUE (nombre)
);

CREATE TABLE cobros_saas (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    cliente_id INTEGER NOT NULL, 
    plan_id INTEGER NOT NULL, 
    periodo VARCHAR(7) NOT NULL, 
    monto NUMERIC(14, 2) NOT NULL, 
    vencimiento DATE NOT NULL, 
    estado VARCHAR(20) NOT NULL, 
    referencia VARCHAR(120) NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(cliente_id) REFERENCES clientes_saas (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(plan_id) REFERENCES planes_comerciales (id), 
    UNIQUE (edificio_id, periodo)
);

CREATE INDEX ix_cobros_saas_edificio_id ON cobros_saas (edificio_id);

CREATE TABLE suscripciones (
    edificio_id VARCHAR(40) NOT NULL, 
    cliente_id INTEGER NOT NULL, 
    plan_id INTEGER NOT NULL, 
    estado VARCHAR(20) NOT NULL, 
    vigente_hasta DATE NOT NULL, 
    version INTEGER NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (edificio_id), 
    FOREIGN KEY(cliente_id) REFERENCES clientes_saas (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(plan_id) REFERENCES planes_comerciales (id)
);

CREATE INDEX ix_suscripciones_cliente_id ON suscripciones (cliente_id);

CREATE TABLE tickets_soporte (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    autor_id INTEGER NOT NULL, 
    titulo VARCHAR(160) NOT NULL, 
    estado VARCHAR(20) NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    actualizado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(autor_id) REFERENCES residentes (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id)
);

CREATE INDEX ix_tickets_soporte_edificio_id ON tickets_soporte (edificio_id);

CREATE TABLE mensajes_soporte (
    id SERIAL NOT NULL, 
    ticket_id INTEGER NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    autor_id INTEGER NOT NULL, 
    texto TEXT NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(autor_id) REFERENCES residentes (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(ticket_id) REFERENCES tickets_soporte (id)
);

CREATE INDEX ix_mensajes_soporte_edificio_id ON mensajes_soporte (edificio_id);

CREATE INDEX ix_mensajes_soporte_ticket_id ON mensajes_soporte (ticket_id);

UPDATE alembic_version SET version_num='0011_comercial' WHERE alembic_version.version_num = '0010_iot';

-- Running upgrade 0011_comercial -> 0012_contabilidad_ia

CREATE TABLE movimientos_contables (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    fecha DATE NOT NULL, 
    periodo VARCHAR(7) NOT NULL, 
    tipo VARCHAR(20) NOT NULL, 
    categoria VARCHAR(40) NOT NULL, 
    cuenta_debe VARCHAR(60) NOT NULL, 
    cuenta_haber VARCHAR(60) NOT NULL, 
    concepto VARCHAR(200) NOT NULL, 
    monto NUMERIC(14, 2) NOT NULL, 
    estado VARCHAR(20) NOT NULL, 
    proveedor_id INTEGER, 
    documento_id INTEGER, 
    unidad_id INTEGER, 
    pago_id INTEGER, 
    creado_por INTEGER, 
    aprobado_por INTEGER, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(aprobado_por) REFERENCES residentes (id), 
    FOREIGN KEY(creado_por) REFERENCES residentes (id), 
    FOREIGN KEY(documento_id) REFERENCES documentos (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(pago_id) REFERENCES pagos (id), 
    FOREIGN KEY(proveedor_id) REFERENCES proveedores (id), 
    FOREIGN KEY(unidad_id) REFERENCES unidades (id)
);

CREATE INDEX ix_movimientos_contables_edificio_id ON movimientos_contables (edificio_id);

CREATE INDEX ix_movimientos_contables_fecha ON movimientos_contables (fecha);

CREATE INDEX ix_movimientos_contables_periodo ON movimientos_contables (periodo);

CREATE INDEX ix_movimientos_contables_tipo ON movimientos_contables (tipo);

CREATE TABLE presupuestos_rubro (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    periodo VARCHAR(7) NOT NULL, 
    categoria VARCHAR(40) NOT NULL, 
    monto_presupuestado NUMERIC(14, 2) NOT NULL, 
    notas VARCHAR(300) NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    UNIQUE (edificio_id, periodo, categoria)
);

CREATE INDEX ix_presupuestos_rubro_edificio_id ON presupuestos_rubro (edificio_id);

CREATE INDEX ix_presupuestos_rubro_periodo ON presupuestos_rubro (periodo);

CREATE TABLE convenios_pago (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    unidad_id INTEGER NOT NULL, 
    monto_total NUMERIC(14, 2) NOT NULL, 
    pie_inicial NUMERIC(14, 2) NOT NULL, 
    cuotas INTEGER NOT NULL, 
    cuotas_pagadas INTEGER NOT NULL, 
    tasa_interes_pct NUMERIC(6, 2) NOT NULL, 
    primer_vencimiento DATE NOT NULL, 
    estado VARCHAR(20) NOT NULL, 
    observaciones VARCHAR(400) NOT NULL, 
    creado_por INTEGER NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(creado_por) REFERENCES residentes (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(unidad_id) REFERENCES unidades (id)
);

CREATE INDEX ix_convenios_pago_edificio_id ON convenios_pago (edificio_id);

CREATE INDEX ix_convenios_pago_unidad_id ON convenios_pago (unidad_id);

CREATE TABLE transacciones_pasarela (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    unidad_id INTEGER NOT NULL, 
    residente_id INTEGER, 
    proveedor VARCHAR(20) NOT NULL, 
    idempotencia VARCHAR(64) NOT NULL, 
    orden_compra VARCHAR(64) NOT NULL, 
    token_pasarela VARCHAR(120) NOT NULL, 
    monto NUMERIC(14, 2) NOT NULL, 
    moneda VARCHAR(8) NOT NULL, 
    estado VARCHAR(20) NOT NULL, 
    url_pago VARCHAR(300) NOT NULL, 
    codigo_autorizacion VARCHAR(40) NOT NULL, 
    pago_id INTEGER, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    confirmado_at TIMESTAMP WITHOUT TIME ZONE, 
    PRIMARY KEY (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(pago_id) REFERENCES pagos (id), 
    FOREIGN KEY(residente_id) REFERENCES residentes (id), 
    FOREIGN KEY(unidad_id) REFERENCES unidades (id), 
    UNIQUE (edificio_id, idempotencia)
);

CREATE INDEX ix_transacciones_pasarela_edificio_id ON transacciones_pasarela (edificio_id);

CREATE UNIQUE INDEX ix_transacciones_pasarela_orden_compra ON transacciones_pasarela (orden_compra);

CREATE UNIQUE INDEX ix_transacciones_pasarela_token_pasarela ON transacciones_pasarela (token_pasarela);

CREATE INDEX ix_transacciones_pasarela_unidad_id ON transacciones_pasarela (unidad_id);

CREATE TABLE trabajadores_edificio (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    nombre VARCHAR(120) NOT NULL, 
    rut VARCHAR(15) NOT NULL, 
    cargo VARCHAR(60) NOT NULL, 
    turno VARCHAR(80) NOT NULL, 
    telefono VARCHAR(20) NOT NULL, 
    email VARCHAR(160) NOT NULL, 
    activo BOOLEAN NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    UNIQUE (edificio_id, rut)
);

CREATE INDEX ix_trabajadores_edificio_edificio_id ON trabajadores_edificio (edificio_id);

CREATE TABLE asistencia_personal (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    trabajador_id INTEGER NOT NULL, 
    fecha DATE NOT NULL, 
    tipo VARCHAR(20) NOT NULL, 
    entrada VARCHAR(10) NOT NULL, 
    salida VARCHAR(10) NOT NULL, 
    observacion VARCHAR(300) NOT NULL, 
    registrado_por INTEGER NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(registrado_por) REFERENCES residentes (id), 
    FOREIGN KEY(trabajador_id) REFERENCES trabajadores_edificio (id)
);

CREATE INDEX ix_asistencia_personal_edificio_id ON asistencia_personal (edificio_id);

CREATE INDEX ix_asistencia_personal_fecha ON asistencia_personal (fecha);

CREATE INDEX ix_asistencia_personal_trabajador_id ON asistencia_personal (trabajador_id);

CREATE TABLE compromisos_asamblea (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    asamblea_id INTEGER, 
    titulo VARCHAR(160) NOT NULL, 
    responsable_id INTEGER, 
    vencimiento DATE, 
    estado VARCHAR(20) NOT NULL, 
    notas VARCHAR(500) NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(asamblea_id) REFERENCES asambleas (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(responsable_id) REFERENCES residentes (id)
);

CREATE INDEX ix_compromisos_asamblea_asamblea_id ON compromisos_asamblea (asamblea_id);

CREATE INDEX ix_compromisos_asamblea_edificio_id ON compromisos_asamblea (edificio_id);

CREATE TABLE registros_comunidad (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    unidad_id INTEGER, 
    categoria VARCHAR(30) NOT NULL, 
    titulo VARCHAR(160) NOT NULL, 
    rut VARCHAR(15) NOT NULL, 
    contacto VARCHAR(160) NOT NULL, 
    detalle VARCHAR(500) NOT NULL, 
    desde DATE, 
    hasta DATE, 
    activo BOOLEAN NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(unidad_id) REFERENCES unidades (id)
);

CREATE INDEX ix_registros_comunidad_categoria ON registros_comunidad (categoria);

CREATE INDEX ix_registros_comunidad_edificio_id ON registros_comunidad (edificio_id);

CREATE INDEX ix_registros_comunidad_unidad_id ON registros_comunidad (unidad_id);

CREATE TABLE tokens_recuperacion (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    residente_id INTEGER NOT NULL, 
    token_hash VARCHAR(64) NOT NULL, 
    usado BOOLEAN NOT NULL, 
    expira TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(residente_id) REFERENCES residentes (id)
);

CREATE INDEX ix_tokens_recuperacion_edificio_id ON tokens_recuperacion (edificio_id);

CREATE INDEX ix_tokens_recuperacion_residente_id ON tokens_recuperacion (residente_id);

CREATE UNIQUE INDEX ix_tokens_recuperacion_token_hash ON tokens_recuperacion (token_hash);

UPDATE alembic_version SET version_num='0012_contabilidad_ia' WHERE alembic_version.version_num = '0011_comercial';

-- Running upgrade 0012_contabilidad_ia -> 0013_completar_18

ALTER TABLE unidades ADD COLUMN torre VARCHAR(40) DEFAULT '' NOT NULL;

ALTER TABLE espacios_comunes ADD COLUMN garantia NUMERIC(12, 2) DEFAULT '0' NOT NULL;

ALTER TABLE reservas_espacio ADD COLUMN garantia_estado VARCHAR(20) DEFAULT '' NOT NULL;

ALTER TABLE reservas_espacio ADD COLUMN penalizacion NUMERIC(12, 2) DEFAULT '0' NOT NULL;

ALTER TABLE presupuestos_rubro ADD COLUMN aprobado_asamblea_id INTEGER;

ALTER TABLE presupuestos_rubro ADD CONSTRAINT fk_presupuesto_asamblea FOREIGN KEY(aprobado_asamblea_id) REFERENCES asambleas (id);

CREATE TABLE visitas_recurrentes (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    unidad_id INTEGER NOT NULL, 
    nombre_visita VARCHAR(120) NOT NULL, 
    patente VARCHAR(12) NOT NULL, 
    dias_semana JSON NOT NULL, 
    hora_desde VARCHAR(5) NOT NULL, 
    hora_hasta VARCHAR(5) NOT NULL, 
    vigente_hasta DATE NOT NULL, 
    activa BOOLEAN NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(unidad_id) REFERENCES unidades (id)
);

CREATE INDEX ix_visitas_recurrentes_edificio_id ON visitas_recurrentes (edificio_id);

CREATE INDEX ix_visitas_recurrentes_unidad_id ON visitas_recurrentes (unidad_id);

CREATE TABLE adjuntos_operacion (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    entidad VARCHAR(20) NOT NULL, 
    entidad_id INTEGER NOT NULL, 
    nombre_archivo VARCHAR(160) NOT NULL, 
    mime_type VARCHAR(80) NOT NULL, 
    contenido_b64 TEXT NOT NULL, 
    autorizado_por INTEGER NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(autorizado_por) REFERENCES residentes (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id)
);

CREATE INDEX ix_adjuntos_operacion_edificio_id ON adjuntos_operacion (edificio_id);

CREATE INDEX ix_adjuntos_operacion_entidad ON adjuntos_operacion (entidad);

CREATE INDEX ix_adjuntos_operacion_entidad_id ON adjuntos_operacion (entidad_id);

CREATE TABLE suscripciones_push (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    residente_id INTEGER NOT NULL, 
    endpoint VARCHAR(500) NOT NULL, 
    p256dh VARCHAR(200) NOT NULL, 
    auth VARCHAR(100) NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(residente_id) REFERENCES residentes (id), 
    UNIQUE (residente_id, endpoint)
);

CREATE INDEX ix_suscripciones_push_edificio_id ON suscripciones_push (edificio_id);

CREATE INDEX ix_suscripciones_push_residente_id ON suscripciones_push (residente_id);

CREATE TABLE encuestas_comunidad (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    titulo VARCHAR(160) NOT NULL, 
    pregunta VARCHAR(400) NOT NULL, 
    activa BOOLEAN NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id)
);

CREATE INDEX ix_encuestas_comunidad_edificio_id ON encuestas_comunidad (edificio_id);

CREATE TABLE respuestas_encuesta (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    encuesta_id INTEGER NOT NULL, 
    residente_id INTEGER NOT NULL, 
    puntaje INTEGER NOT NULL, 
    comentario VARCHAR(400) NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(encuesta_id) REFERENCES encuestas_comunidad (id), 
    FOREIGN KEY(residente_id) REFERENCES residentes (id), 
    UNIQUE (encuesta_id, residente_id)
);

CREATE INDEX ix_respuestas_encuesta_edificio_id ON respuestas_encuesta (edificio_id);

CREATE INDEX ix_respuestas_encuesta_encuesta_id ON respuestas_encuesta (encuesta_id);

UPDATE alembic_version SET version_num='0013_completar_18' WHERE alembic_version.version_num = '0012_contabilidad_ia';

-- Running upgrade 0013_completar_18 -> 0014_reservas_porteria_pisos

ALTER TABLE unidades ADD COLUMN piso INTEGER;

CREATE TABLE bloqueos_espacio (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    espacio_id INTEGER NOT NULL, 
    desde TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    hasta TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    motivo VARCHAR(200) NOT NULL, 
    creado_por INTEGER NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(espacio_id) REFERENCES espacios_comunes (id), 
    FOREIGN KEY(creado_por) REFERENCES residentes (id)
);

CREATE INDEX ix_bloqueos_espacio_edificio_id ON bloqueos_espacio (edificio_id);

CREATE INDEX ix_bloqueos_espacio_espacio_id ON bloqueos_espacio (espacio_id);

CREATE TABLE registros_porteria (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    tipo VARCHAR(20) NOT NULL, 
    nombre VARCHAR(120) NOT NULL, 
    empresa VARCHAR(120) DEFAULT '' NOT NULL, 
    rut VARCHAR(20) DEFAULT '' NOT NULL, 
    unidad_id INTEGER, 
    motivo VARCHAR(200) DEFAULT '' NOT NULL, 
    entrada TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    salida TIMESTAMP WITHOUT TIME ZONE, 
    registrado_por INTEGER NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(unidad_id) REFERENCES unidades (id), 
    FOREIGN KEY(registrado_por) REFERENCES residentes (id)
);

CREATE INDEX ix_registros_porteria_edificio_id ON registros_porteria (edificio_id);

CREATE INDEX ix_registros_porteria_tipo ON registros_porteria (tipo);

UPDATE alembic_version SET version_num='0014_reservas_porteria_pisos' WHERE alembic_version.version_num = '0013_completar_18';

-- Running upgrade 0014_reservas_porteria_pisos -> 0015_obs_org_cotiz_regl

CREATE TABLE errores_log (
    id SERIAL NOT NULL, 
    ruta VARCHAR(200) NOT NULL, 
    metodo VARCHAR(12) NOT NULL, 
    edificio_id VARCHAR(40) DEFAULT '' NOT NULL, 
    mensaje VARCHAR(300) NOT NULL, 
    detalle TEXT DEFAULT '' NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE TABLE organizaciones (
    id SERIAL NOT NULL, 
    nombre VARCHAR(160) NOT NULL, 
    slug VARCHAR(60) NOT NULL, 
    activo BOOLEAN DEFAULT true NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE UNIQUE INDEX ix_organizaciones_slug ON organizaciones (slug);

CREATE TABLE miembros_organizacion (
    id SERIAL NOT NULL, 
    organizacion_id INTEGER NOT NULL, 
    email VARCHAR(160) NOT NULL, 
    rol VARCHAR(30) DEFAULT 'gestor' NOT NULL, 
    activo BOOLEAN DEFAULT true NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    UNIQUE (organizacion_id, email), 
    FOREIGN KEY(organizacion_id) REFERENCES organizaciones (id)
);

CREATE INDEX ix_miembros_organizacion_organizacion_id ON miembros_organizacion (organizacion_id);

CREATE TABLE cotizaciones_proveedor (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    incidencia_id INTEGER NOT NULL, 
    proveedor_id INTEGER NOT NULL, 
    monto NUMERIC(14, 2) NOT NULL, 
    plazo_dias INTEGER DEFAULT '7' NOT NULL, 
    detalle VARCHAR(400) DEFAULT '' NOT NULL, 
    estado VARCHAR(20) DEFAULT 'pendiente' NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(incidencia_id) REFERENCES incidencias (id), 
    FOREIGN KEY(proveedor_id) REFERENCES proveedores (id)
);

CREATE INDEX ix_cotizaciones_proveedor_edificio_id ON cotizaciones_proveedor (edificio_id);

CREATE INDEX ix_cotizaciones_proveedor_incidencia_id ON cotizaciones_proveedor (incidencia_id);

CREATE TABLE reglamentos_internos (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    titulo VARCHAR(160) NOT NULL, 
    version VARCHAR(20) DEFAULT '1.0' NOT NULL, 
    contenido TEXT NOT NULL, 
    vigente BOOLEAN DEFAULT true NOT NULL, 
    creado_por INTEGER NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(creado_por) REFERENCES residentes (id)
);

CREATE INDEX ix_reglamentos_internos_edificio_id ON reglamentos_internos (edificio_id);

UPDATE alembic_version SET version_num='0015_obs_org_cotiz_regl' WHERE alembic_version.version_num = '0014_reservas_porteria_pisos';

-- Running upgrade 0015_obs_org_cotiz_regl -> 0016_motor_qa_memoria

CREATE TABLE fuentes_conocimiento (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    tipo_fuente VARCHAR(40) NOT NULL, 
    referencia_id INTEGER NOT NULL, 
    titulo VARCHAR(200) NOT NULL, 
    publico_comunidad BOOLEAN DEFAULT true NOT NULL, 
    unidad_id INTEGER, 
    hash_contenido VARCHAR(64) NOT NULL, 
    actualizado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    UNIQUE (edificio_id, tipo_fuente, referencia_id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(unidad_id) REFERENCES unidades (id)
);

CREATE INDEX ix_fuentes_conocimiento_edificio_id ON fuentes_conocimiento (edificio_id);

CREATE INDEX ix_fuentes_conocimiento_tipo_fuente ON fuentes_conocimiento (tipo_fuente);

CREATE INDEX ix_fuentes_conocimiento_unidad_id ON fuentes_conocimiento (unidad_id);

CREATE TABLE fragmentos_conocimiento (
    id SERIAL NOT NULL, 
    fuente_id INTEGER NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    unidad_id INTEGER, 
    publico_comunidad BOOLEAN DEFAULT true NOT NULL, 
    orden INTEGER DEFAULT '0' NOT NULL, 
    seccion VARCHAR(200) DEFAULT 'General' NOT NULL, 
    tipo_bloque VARCHAR(20) DEFAULT 'texto' NOT NULL, 
    contenido TEXT NOT NULL, 
    tokens_bm25 JSON NOT NULL, 
    embedding_json JSON NOT NULL, 
    metadatos_json JSON NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(fuente_id) REFERENCES fuentes_conocimiento (id) ON DELETE CASCADE, 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(unidad_id) REFERENCES unidades (id)
);

CREATE INDEX ix_fragmentos_conocimiento_fuente_id ON fragmentos_conocimiento (fuente_id);

CREATE INDEX ix_fragmentos_conocimiento_edificio_id ON fragmentos_conocimiento (edificio_id);

CREATE INDEX ix_fragmentos_conocimiento_unidad_id ON fragmentos_conocimiento (unidad_id);

CREATE TABLE sesiones_memoria (
    id SERIAL NOT NULL, 
    sesion_uuid VARCHAR(64) NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    residente_id INTEGER NOT NULL, 
    unidad_id INTEGER, 
    entidades_activas JSON NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    actualizado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(residente_id) REFERENCES residentes (id), 
    FOREIGN KEY(unidad_id) REFERENCES unidades (id)
);

CREATE UNIQUE INDEX ix_sesiones_memoria_sesion_uuid ON sesiones_memoria (sesion_uuid);

CREATE INDEX ix_sesiones_memoria_edificio_id ON sesiones_memoria (edificio_id);

CREATE INDEX ix_sesiones_memoria_residente_id ON sesiones_memoria (residente_id);

CREATE TABLE mensajes_memoria (
    id SERIAL NOT NULL, 
    sesion_id INTEGER NOT NULL, 
    rol VARCHAR(20) NOT NULL, 
    contenido TEXT NOT NULL, 
    metadatos_json JSON NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(sesion_id) REFERENCES sesiones_memoria (id) ON DELETE CASCADE
);

CREATE INDEX ix_mensajes_memoria_sesion_id ON mensajes_memoria (sesion_id);

CREATE TABLE memorias_episodicas (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    residente_id INTEGER, 
    unidad_id INTEGER, 
    categoria VARCHAR(50) NOT NULL, 
    clave_tema VARCHAR(120) NOT NULL, 
    resumen TEXT NOT NULL, 
    hechos_clave_json JSON NOT NULL, 
    fuente_ref VARCHAR(200) DEFAULT '' NOT NULL, 
    vigente BOOLEAN DEFAULT true NOT NULL, 
    reemplaza_id INTEGER, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(residente_id) REFERENCES residentes (id), 
    FOREIGN KEY(unidad_id) REFERENCES unidades (id), 
    FOREIGN KEY(reemplaza_id) REFERENCES memorias_episodicas (id)
);

CREATE INDEX ix_memorias_episodicas_edificio_id ON memorias_episodicas (edificio_id);

CREATE INDEX ix_memorias_episodicas_residente_id ON memorias_episodicas (residente_id);

CREATE INDEX ix_memorias_episodicas_unidad_id ON memorias_episodicas (unidad_id);

CREATE INDEX ix_memorias_episodicas_categoria ON memorias_episodicas (categoria);

CREATE INDEX ix_memorias_episodicas_clave_tema ON memorias_episodicas (clave_tema);

CREATE INDEX ix_memorias_episodicas_vigente ON memorias_episodicas (vigente);

CREATE TABLE memorias_entidad (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    unidad_id INTEGER, 
    entidad_tipo VARCHAR(40) NOT NULL, 
    entidad_clave VARCHAR(120) NOT NULL, 
    atributos_json JSON NOT NULL, 
    hechos_verificados JSON NOT NULL, 
    confianza FLOAT DEFAULT '1.0' NOT NULL, 
    fuente_ref VARCHAR(200) DEFAULT '' NOT NULL, 
    actualizado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    UNIQUE (edificio_id, entidad_tipo, entidad_clave), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(unidad_id) REFERENCES unidades (id)
);

CREATE INDEX ix_memorias_entidad_edificio_id ON memorias_entidad (edificio_id);

CREATE INDEX ix_memorias_entidad_unidad_id ON memorias_entidad (unidad_id);

CREATE INDEX ix_memorias_entidad_entidad_tipo ON memorias_entidad (entidad_tipo);

CREATE TABLE auditoria_consultas_ia (
    id SERIAL NOT NULL, 
    edificio_id VARCHAR(40) NOT NULL, 
    residente_id INTEGER NOT NULL, 
    rol VARCHAR(20) NOT NULL, 
    pregunta_sanitizada TEXT NOT NULL, 
    variantes_consulta JSON NOT NULL, 
    filtros_alcance JSON NOT NULL, 
    fuentes_citadas JSON NOT NULL, 
    bloqueo_seguridad BOOLEAN DEFAULT false NOT NULL, 
    modo_respuesta VARCHAR(40) NOT NULL, 
    creado TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(edificio_id) REFERENCES edificios (id), 
    FOREIGN KEY(residente_id) REFERENCES residentes (id)
);

CREATE INDEX ix_auditoria_consultas_ia_edificio_id ON auditoria_consultas_ia (edificio_id);

CREATE INDEX ix_auditoria_consultas_ia_residente_id ON auditoria_consultas_ia (residente_id);

UPDATE alembic_version SET version_num='0016_motor_qa_memoria' WHERE alembic_version.version_num = '0015_obs_org_cotiz_regl';

COMMIT;


-- ==========================================================================
-- SEMILLA DE 4 EDIFICIOS CON DEPARTAMENTOS Y ADMINISTRADORES
-- ==========================================================================

BEGIN;

-- Edificio: Torre A (Norte) (edificio_1)
INSERT INTO edificios (id, nombre, cupos_visitas, max_estac_por_unidad, tolerancia_visita_min, device_api_key, modo_acceso, ventana_coincidencia_s, antirrebote_s, anti_passback, umbral_confianza_patente) VALUES ('edificio_1', 'Torre A (Norte)', 6, 2, 20, 'e54343bf3429cd017fed8eab9094083fee97191dd3752227ad7137d344c28956', 'sticker_o_patente', 10, 3, false, 0.85);
INSERT INTO unidades (edificio_id, numero, coeficiente, codigo_cobro, estacionamientos) VALUES ('edificio_1', '101', 0.125, 'CC-EDIFICIO_1-101', 1);
INSERT INTO unidades (edificio_id, numero, coeficiente, codigo_cobro, estacionamientos) VALUES ('edificio_1', '102', 0.125, 'CC-EDIFICIO_1-102', 1);
INSERT INTO unidades (edificio_id, numero, coeficiente, codigo_cobro, estacionamientos) VALUES ('edificio_1', '103', 0.125, 'CC-EDIFICIO_1-103', 1);
INSERT INTO unidades (edificio_id, numero, coeficiente, codigo_cobro, estacionamientos) VALUES ('edificio_1', '104', 0.125, 'CC-EDIFICIO_1-104', 1);
INSERT INTO unidades (edificio_id, numero, coeficiente, codigo_cobro, estacionamientos) VALUES ('edificio_1', '201', 0.125, 'CC-EDIFICIO_1-201', 1);
INSERT INTO unidades (edificio_id, numero, coeficiente, codigo_cobro, estacionamientos) VALUES ('edificio_1', '202', 0.125, 'CC-EDIFICIO_1-202', 1);
INSERT INTO unidades (edificio_id, numero, coeficiente, codigo_cobro, estacionamientos) VALUES ('edificio_1', '203', 0.125, 'CC-EDIFICIO_1-203', 1);
INSERT INTO unidades (edificio_id, numero, coeficiente, codigo_cobro, estacionamientos) VALUES ('edificio_1', '204', 0.125, 'CC-EDIFICIO_1-204', 1);
INSERT INTO residentes (edificio_id, unidad_id, nombre, rut, email, telefono, password_hash, rol, activo) SELECT 'edificio_1', id, 'Administrador Torre A', '11111111-1', 'admin.torrea@edificios.cl', '56911112222', 'df2c5b269bb63a9f974491bacf2c90de$5791298d6ff43eacd370a22b881fd0c3b58eaef98e21b6ba453b62757ff60c25bafce2ca36f35ae280f80445f8c65c3b670d30d0ae1d8e43f691eef5683ee9d0', 'admin', true FROM unidades WHERE edificio_id = 'edificio_1' AND numero = '101';

-- Edificio: Torre B (Sur) (edificio_2)
INSERT INTO edificios (id, nombre, cupos_visitas, max_estac_por_unidad, tolerancia_visita_min, device_api_key, modo_acceso, ventana_coincidencia_s, antirrebote_s, anti_passback, umbral_confianza_patente) VALUES ('edificio_2', 'Torre B (Sur)', 6, 2, 20, '3f6f94ff90bb1f52cf9b262f9e0302e9b912361b204b55849f7a6d5356aa1d0d', 'sticker_o_patente', 10, 3, false, 0.85);
INSERT INTO unidades (edificio_id, numero, coeficiente, codigo_cobro, estacionamientos) VALUES ('edificio_2', '101', 0.125, 'CC-EDIFICIO_2-101', 1);
INSERT INTO unidades (edificio_id, numero, coeficiente, codigo_cobro, estacionamientos) VALUES ('edificio_2', '102', 0.125, 'CC-EDIFICIO_2-102', 1);
INSERT INTO unidades (edificio_id, numero, coeficiente, codigo_cobro, estacionamientos) VALUES ('edificio_2', '103', 0.125, 'CC-EDIFICIO_2-103', 1);
INSERT INTO unidades (edificio_id, numero, coeficiente, codigo_cobro, estacionamientos) VALUES ('edificio_2', '104', 0.125, 'CC-EDIFICIO_2-104', 1);
INSERT INTO unidades (edificio_id, numero, coeficiente, codigo_cobro, estacionamientos) VALUES ('edificio_2', '201', 0.125, 'CC-EDIFICIO_2-201', 1);
INSERT INTO unidades (edificio_id, numero, coeficiente, codigo_cobro, estacionamientos) VALUES ('edificio_2', '202', 0.125, 'CC-EDIFICIO_2-202', 1);
INSERT INTO unidades (edificio_id, numero, coeficiente, codigo_cobro, estacionamientos) VALUES ('edificio_2', '203', 0.125, 'CC-EDIFICIO_2-203', 1);
INSERT INTO unidades (edificio_id, numero, coeficiente, codigo_cobro, estacionamientos) VALUES ('edificio_2', '204', 0.125, 'CC-EDIFICIO_2-204', 1);
INSERT INTO residentes (edificio_id, unidad_id, nombre, rut, email, telefono, password_hash, rol, activo) SELECT 'edificio_2', id, 'Administrador Torre B', '22222222-2', 'admin.torreb@edificios.cl', '56911112222', 'df2c5b269bb63a9f974491bacf2c90de$5791298d6ff43eacd370a22b881fd0c3b58eaef98e21b6ba453b62757ff60c25bafce2ca36f35ae280f80445f8c65c3b670d30d0ae1d8e43f691eef5683ee9d0', 'admin', true FROM unidades WHERE edificio_id = 'edificio_2' AND numero = '101';

-- Edificio: Torre C (Oriente) (edificio_3)
INSERT INTO edificios (id, nombre, cupos_visitas, max_estac_por_unidad, tolerancia_visita_min, device_api_key, modo_acceso, ventana_coincidencia_s, antirrebote_s, anti_passback, umbral_confianza_patente) VALUES ('edificio_3', 'Torre C (Oriente)', 6, 2, 20, '666e6c37b8981b9a9bb82659ef302691734ee4c6c6061f1e578b9a91208afe79', 'sticker_o_patente', 10, 3, false, 0.85);
INSERT INTO unidades (edificio_id, numero, coeficiente, codigo_cobro, estacionamientos) VALUES ('edificio_3', '101', 0.125, 'CC-EDIFICIO_3-101', 1);
INSERT INTO unidades (edificio_id, numero, coeficiente, codigo_cobro, estacionamientos) VALUES ('edificio_3', '102', 0.125, 'CC-EDIFICIO_3-102', 1);
INSERT INTO unidades (edificio_id, numero, coeficiente, codigo_cobro, estacionamientos) VALUES ('edificio_3', '103', 0.125, 'CC-EDIFICIO_3-103', 1);
INSERT INTO unidades (edificio_id, numero, coeficiente, codigo_cobro, estacionamientos) VALUES ('edificio_3', '104', 0.125, 'CC-EDIFICIO_3-104', 1);
INSERT INTO unidades (edificio_id, numero, coeficiente, codigo_cobro, estacionamientos) VALUES ('edificio_3', '201', 0.125, 'CC-EDIFICIO_3-201', 1);
INSERT INTO unidades (edificio_id, numero, coeficiente, codigo_cobro, estacionamientos) VALUES ('edificio_3', '202', 0.125, 'CC-EDIFICIO_3-202', 1);
INSERT INTO unidades (edificio_id, numero, coeficiente, codigo_cobro, estacionamientos) VALUES ('edificio_3', '203', 0.125, 'CC-EDIFICIO_3-203', 1);
INSERT INTO unidades (edificio_id, numero, coeficiente, codigo_cobro, estacionamientos) VALUES ('edificio_3', '204', 0.125, 'CC-EDIFICIO_3-204', 1);
INSERT INTO residentes (edificio_id, unidad_id, nombre, rut, email, telefono, password_hash, rol, activo) SELECT 'edificio_3', id, 'Administrador Torre C', '33333333-3', 'admin.torrec@edificios.cl', '56911112222', 'df2c5b269bb63a9f974491bacf2c90de$5791298d6ff43eacd370a22b881fd0c3b58eaef98e21b6ba453b62757ff60c25bafce2ca36f35ae280f80445f8c65c3b670d30d0ae1d8e43f691eef5683ee9d0', 'admin', true FROM unidades WHERE edificio_id = 'edificio_3' AND numero = '101';

-- Edificio: Torre D (Poniente) (edificio_4)
INSERT INTO edificios (id, nombre, cupos_visitas, max_estac_por_unidad, tolerancia_visita_min, device_api_key, modo_acceso, ventana_coincidencia_s, antirrebote_s, anti_passback, umbral_confianza_patente) VALUES ('edificio_4', 'Torre D (Poniente)', 6, 2, 20, 'b76a0a6681142a534a4de26a69e54c6447cf61cf6be6319545ebab4d1b06063c', 'sticker_o_patente', 10, 3, false, 0.85);
INSERT INTO unidades (edificio_id, numero, coeficiente, codigo_cobro, estacionamientos) VALUES ('edificio_4', '101', 0.125, 'CC-EDIFICIO_4-101', 1);
INSERT INTO unidades (edificio_id, numero, coeficiente, codigo_cobro, estacionamientos) VALUES ('edificio_4', '102', 0.125, 'CC-EDIFICIO_4-102', 1);
INSERT INTO unidades (edificio_id, numero, coeficiente, codigo_cobro, estacionamientos) VALUES ('edificio_4', '103', 0.125, 'CC-EDIFICIO_4-103', 1);
INSERT INTO unidades (edificio_id, numero, coeficiente, codigo_cobro, estacionamientos) VALUES ('edificio_4', '104', 0.125, 'CC-EDIFICIO_4-104', 1);
INSERT INTO unidades (edificio_id, numero, coeficiente, codigo_cobro, estacionamientos) VALUES ('edificio_4', '201', 0.125, 'CC-EDIFICIO_4-201', 1);
INSERT INTO unidades (edificio_id, numero, coeficiente, codigo_cobro, estacionamientos) VALUES ('edificio_4', '202', 0.125, 'CC-EDIFICIO_4-202', 1);
INSERT INTO unidades (edificio_id, numero, coeficiente, codigo_cobro, estacionamientos) VALUES ('edificio_4', '203', 0.125, 'CC-EDIFICIO_4-203', 1);
INSERT INTO unidades (edificio_id, numero, coeficiente, codigo_cobro, estacionamientos) VALUES ('edificio_4', '204', 0.125, 'CC-EDIFICIO_4-204', 1);
INSERT INTO residentes (edificio_id, unidad_id, nombre, rut, email, telefono, password_hash, rol, activo) SELECT 'edificio_4', id, 'Administrador Torre D', '44444444-4', 'admin.torred@edificios.cl', '56911112222', 'df2c5b269bb63a9f974491bacf2c90de$5791298d6ff43eacd370a22b881fd0c3b58eaef98e21b6ba453b62757ff60c25bafce2ca36f35ae280f80445f8c65c3b670d30d0ae1d8e43f691eef5683ee9d0', 'admin', true FROM unidades WHERE edificio_id = 'edificio_4' AND numero = '101';

-- Superadministrador Global (ve y gestiona los 4 edificios)
INSERT INTO residentes (edificio_id, unidad_id, nombre, rut, email, telefono, password_hash, rol, activo) SELECT 'edificio_1', id, 'Superadministrador General', '99999999-9', 'superadmin@edificios.cl', '56999999999', 'df2c5b269bb63a9f974491bacf2c90de$5791298d6ff43eacd370a22b881fd0c3b58eaef98e21b6ba453b62757ff60c25bafce2ca36f35ae280f80445f8c65c3b670d30d0ae1d8e43f691eef5683ee9d0', 'superadmin', true FROM unidades WHERE edificio_id = 'edificio_1' AND numero = '101';

COMMIT;

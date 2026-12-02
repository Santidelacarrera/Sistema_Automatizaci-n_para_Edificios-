from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel as PydanticBaseModel, ConfigDict, Field, model_validator


class BaseModel(PydanticBaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
from .models import Rol, TipoTag


class LoginIn(BaseModel):
    edificio_id: str = Field(min_length=1, max_length=40)
    email: str = Field(min_length=3, max_length=160)
    password: str = Field(min_length=1, max_length=1024)
    codigo_mfa: str | None = Field(None, pattern=r"^\d{6}$")

    @model_validator(mode="after")
    def limpiar_campos(self):
        self.edificio_id = self.edificio_id.strip()
        self.email = self.email.strip()
        if not self.edificio_id or len(self.email) < 3:
            raise ValueError("Edificio y correo válidos son obligatorios")
        return self


class RecuperarSolicitarIn(BaseModel):
    edificio_id: str = Field(min_length=1, max_length=40)
    email: str = Field(min_length=3, max_length=160)

    @model_validator(mode="after")
    def limpiar(self):
        self.edificio_id = self.edificio_id.strip()
        self.email = self.email.strip().lower()
        if not self.edificio_id or not self.email:
            raise ValueError("Indique edificio y correo")
        return self


class RecuperarConfirmarIn(BaseModel):
    token: str = Field(min_length=1, max_length=256)
    nueva_password: str = Field(min_length=8, max_length=1024)

    @model_validator(mode="after")
    def limpiar(self):
        self.token = self.token.strip()
        if not self.token or not self.nueva_password.strip():
            raise ValueError("Token válido y contraseña entre 8 y 1024 caracteres son obligatorios")
        return self


class ValidarAccesoIn(BaseModel):
    edificio_id: str = Field(min_length=1, max_length=40)
    token_acceso: str = Field(min_length=1, max_length=80)
    punto: str = Field("peatonal", min_length=1, max_length=40)
    tipo: Literal["sticker", "patente"] | None = None  # None = comportamiento anterior
    confianza: float | None = Field(None, ge=0, le=1)  # sólo patentes (LPR)
    direccion: Literal["entrada", "salida"] | None = None  # sólo con anti-passback


class UnidadIn(BaseModel):
    numero: str = Field(min_length=1, max_length=20)
    coeficiente: float = Field(gt=0, le=1)
    codigo_cobro: str = Field(min_length=1, max_length=30)
    estacionamientos: int = Field(0, ge=0, le=100)

    @model_validator(mode="after")
    def limpiar_unidad(self):
        self.numero = self.numero.strip()
        self.codigo_cobro = self.codigo_cobro.strip()
        if not self.numero or not self.codigo_cobro:
            raise ValueError("Número y código de cobro son obligatorios")
        return self


class ResidenteIn(BaseModel):
    unidad_id: int
    nombre: str
    rut: str
    email: str = ""
    telefono: str = ""
    password: str | None = Field(None, min_length=8, max_length=1024)
    rol: Rol = Rol.residente

    @model_validator(mode="after")
    def validar_password_no_blanco(self):
        if self.password is not None and not self.password.strip():
            raise ValueError("La contraseña no puede contener sólo espacios")
        return self


class TagIn(BaseModel):
    unidad_id: int
    uid: str
    tipo: TipoTag
    residente_id: int | None = None


class ReglaIn(BaseModel):
    accion: str = Field(min_length=1, max_length=60)
    tipo: str = Field(min_length=1, max_length=40)
    params: dict = {}


class VisitaIn(BaseModel):
    unidad_id: int | None = None
    nombre_visita: str = Field(min_length=1, max_length=120)
    desde: datetime
    hasta: datetime
    patente: str = Field("", max_length=12)
    usa_estacionamiento: bool = True
    usos_max: int = Field(2, ge=1, le=20)

    @model_validator(mode="after")
    def fechas_locales(self):
        self.nombre_visita = self.nombre_visita.strip()
        self.patente = self.patente.strip()
        if not self.nombre_visita:
            raise ValueError("Nombre de visita obligatorio")
        if self.desde.tzinfo or self.hasta.tzinfo:
            raise ValueError("Use hora local del edificio sin desplazamiento UTC")
        if self.hasta <= self.desde:
            raise ValueError("Rango horario inválido")
        return self


class ReservaEspacioIn(BaseModel):
    espacio_id: int
    unidad_id: int | None = None
    desde: datetime
    hasta: datetime
    asistentes: int = Field(0, ge=0, le=1000)

    @model_validator(mode="after")
    def fechas_locales(self):
        if self.desde.tzinfo or self.hasta.tzinfo:
            raise ValueError("Use hora local del edificio sin desplazamiento UTC")
        if self.hasta <= self.desde:
            raise ValueError("Rango horario inválido")
        return self


class GastoIn(BaseModel):
    concepto: str = Field(min_length=1, max_length=55)
    monto: float = Field(gt=0, le=999999999999)
    tipo: Literal["ordinario", "extraordinario"] = "ordinario"
    base: Literal["coeficiente", "consumo"] = "coeficiente"
    servicio: str = Field("agua", min_length=1, max_length=20)
    categoria: Literal["cuota_base", "agua", "otros"] | None = None  # None: se deduce del tipo de base

    @model_validator(mode="after")
    def limpiar_gasto(self):
        self.concepto = self.concepto.strip()
        self.servicio = self.servicio.strip().lower()
        if not self.concepto or not self.servicio:
            raise ValueError("Concepto y servicio son obligatorios")
        return self


class GenerarGastosIn(BaseModel):
    periodo: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    vencimiento: date
    gastos: list[GastoIn] = Field(min_length=1, max_length=500)
    fondo_reserva_pct: float = Field(0, ge=0, le=100)  # % sobre los gastos ordinarios


class ResidentePatch(BaseModel):
    """Edición parcial: sólo se aplica lo que llega con valor (null = no cambiar)."""
    unidad_id: int | None = None
    nombre: str | None = None
    rut: str | None = None
    email: str | None = None
    telefono: str | None = None
    rol: Rol | None = None
    activo: bool | None = None
    password: str | None = Field(None, min_length=8, max_length=1024)

    @model_validator(mode="after")
    def validar_password_no_blanco(self):
        if self.password is not None and not self.password.strip():
            raise ValueError("La contraseña no puede contener sólo espacios")
        return self


class TagPatch(BaseModel):
    residente_id: int | None = None  # null = desvincular el tag de su residente
    activo: bool | None = None


class ReglaPatch(BaseModel):
    tipo: str | None = None
    params: dict | None = None
    activa: bool | None = None


class TagReasignar(BaseModel):
    unidad_id: int
    residente_id: int | None = None
    vehiculo_id: int | None = None  # patente que queda asociada a este sticker (opcional)


class TagVincular(BaseModel):
    vehiculo_id: int


class PruebaAlcanceIn(BaseModel):
    distancia_m: float = Field(ge=0, le=50)
    resultado: Literal["leyo", "no_leyo", "parcial"]
    tag_uid: str = Field("", max_length=40)
    nota: str = Field("", max_length=200)


class TagMotivo(BaseModel):
    motivo: str = Field("", max_length=200)


class AjustesAccesoIn(BaseModel):
    """Cómo se decide la entrada vehicular y los tiempos de la lectura."""
    modo_acceso: Literal["sticker_o_patente", "sticker_y_patente", "solo_sticker", "solo_patente"] | None = None
    ventana_coincidencia_s: int | None = Field(None, ge=1, le=120)
    antirrebote_s: int | None = Field(None, ge=0, le=60)
    anti_passback: bool | None = None
    umbral_confianza_patente: float | None = Field(None, ge=0, le=1)


class CircularIn(BaseModel):
    asunto: str = Field(min_length=1, max_length=200, pattern=r"^[^\r\n]+$")
    cuerpo_html: str = Field(min_length=1, max_length=50000)

    @model_validator(mode="after")
    def limpiar_circular(self):
        self.asunto = self.asunto.strip()
        self.cuerpo_html = self.cuerpo_html.strip()
        if not self.asunto or not self.cuerpo_html:
            raise ValueError("Asunto y contenido son obligatorios")
        return self


class LecturaIn(BaseModel):
    unidad_id: int
    periodo: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    servicio: str = Field("agua", min_length=1, max_length=20)
    consumo: float = Field(ge=0, le=99999999999)

    @model_validator(mode="after")
    def limpiar_lectura(self):
        self.servicio = self.servicio.strip().lower()
        if not self.servicio:
            raise ValueError("El servicio es obligatorio")
        return self


class VehiculoIn(BaseModel):
    unidad_id: int
    patente: str = Field(min_length=1, max_length=20)
    descripcion: str = Field("", max_length=80)
    tag_id: int | None = None


class PagoIn(BaseModel):
    """Pago confirmado por la pasarela/banco ya resuelto: sólo se registra y se comunica."""
    unidad_id: int
    monto: float = Field(gt=0, le=999999999999, multiple_of=0.01)
    referencia: str = ""
    ref_externa: str = Field(min_length=1, max_length=80)

    @model_validator(mode="after")
    def limpiar_pago(self):
        self.ref_externa = self.ref_externa.strip()
        self.referencia = self.referencia.strip()
        if not self.ref_externa:
            raise ValueError("Referencia externa obligatoria")
        return self


class RecordatorioIn(BaseModel):
    unidad_ids: list[int] | None = Field(None, max_length=2000)  # None = todas las unidades con deuda
    canales: list[Literal["whatsapp", "email"]] = Field(default=["whatsapp", "email"], min_length=1, max_length=2)
    mensaje_extra: str = Field("", max_length=500)


class ComunicadoIn(BaseModel):
    titulo: str = Field(min_length=3, max_length=160)
    cuerpo: str = Field(min_length=1, max_length=4000)
    categoria: Literal["aviso", "mantencion", "asamblea", "urgente"] = "aviso"
    fijado: bool = False
    vigente_hasta: datetime | None = None

    @model_validator(mode="after")
    def vigencia_local(self):
        self.titulo = self.titulo.strip()
        self.cuerpo = self.cuerpo.strip()
        if len(self.titulo) < 3 or not self.cuerpo:
            raise ValueError("Título (mínimo 3 caracteres) y cuerpo son obligatorios")
        if self.vigente_hasta and self.vigente_hasta.tzinfo:
            raise ValueError("Use hora local del edificio sin desplazamiento UTC")
        return self


class ComunicadoPatch(BaseModel):
    titulo: str | None = Field(None, min_length=3, max_length=160)
    cuerpo: str | None = Field(None, min_length=1, max_length=4000)
    categoria: Literal["aviso", "mantencion", "asamblea", "urgente"] | None = None
    fijado: bool | None = None
    vigente_hasta: datetime | None = None

    @model_validator(mode="after")
    def vigencia_local(self):
        if self.titulo is not None:
            self.titulo = self.titulo.strip()
            if len(self.titulo) < 3:
                raise ValueError("El título debe tener al menos 3 caracteres")
        if self.cuerpo is not None:
            self.cuerpo = self.cuerpo.strip()
            if not self.cuerpo:
                raise ValueError("El cuerpo no puede quedar vacío")
        if self.vigente_hasta and self.vigente_hasta.tzinfo:
            raise ValueError("Use hora local del edificio sin desplazamiento UTC")
        return self


class EncomiendaIn(BaseModel):
    unidad_id: int
    transportista: str = Field("", max_length=60)
    remitente: str = Field("", max_length=120)
    descripcion: str = Field("", max_length=200)


class EntregaIn(BaseModel):
    retirada_por: str = Field(min_length=2, max_length=120)  # quien firma el retiro

    @model_validator(mode="after")
    def limpiar_entrega(self):
        self.retirada_por = self.retirada_por.strip()
        if len(self.retirada_por) < 2:
            raise ValueError("Indique quien retira la encomienda")
        return self


class AvisoPagoIn(BaseModel):
    unidad_id: int | None = None
    monto: float = Field(gt=0, le=999999999999)
    banco: str = Field(min_length=2, max_length=60)
    nro_operacion: str = Field(min_length=3, max_length=40, pattern=r"^[A-Za-z0-9\-]+$")
    fecha_transferencia: date

    @model_validator(mode="after")
    def limpiar_aviso(self):
        self.banco = self.banco.strip()
        if len(self.banco) < 2:
            raise ValueError("Indique el banco de origen")
        return self


class ResolverAvisoIn(BaseModel):
    aprobar: bool
    motivo: str = Field("", max_length=200)


class InteresesIn(BaseModel):
    tasa_mensual_pct: float = Field(gt=0, le=10)
    periodo: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")  # mes al que se imputa el interés


class EspacioPatch(BaseModel):
    tarifa: float | None = Field(None, ge=0, le=9999999999)
    garantia: float | None = Field(None, ge=0, le=9999999999)
    aforo: int | None = Field(None, ge=0, le=1000)

"""Correo masivo: plantillas HTML personalizadas y envío SMTP/SES."""
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from html import escape, unescape
from html.parser import HTMLParser
import re
import smtplib
import ssl
from string import Template

from ..config import settings
from .resultado import ENVIADO, ERROR, NO_CONFIGURADO, ResultadoEnvio

CANAL = "correo"

_HTML_PERMITIDO = {"p", "br", "b", "strong", "i", "em", "u", "ul", "ol", "li", "h2", "h3", "h4", "blockquote", "hr", "span", "div"}
_HTML_VACIO = {"br", "hr"}
_HTML_BLOQUEADO = {"script", "style", "iframe", "object", "embed", "form"}


class _SanitizadorHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.partes: list[str] = []
        self.ocultar = 0

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t in _HTML_BLOQUEADO:
            self.ocultar += 1
            return
        if self.ocultar == 0 and t in _HTML_PERMITIDO:
            self.partes.append(f"<{t}>")

    def handle_endtag(self, tag):
        t = tag.lower()
        if t in _HTML_BLOQUEADO:
            self.ocultar = max(0, self.ocultar - 1)
            return
        if self.ocultar == 0 and t in _HTML_PERMITIDO and t not in _HTML_VACIO:
            self.partes.append(f"</{t}>")

    def handle_data(self, data):
        if self.ocultar == 0:
            self.partes.append(escape(data))


def sanitizar_html(html_sucio: str) -> str:
    """Allowlist de etiquetas HTML seguras sin atributos; elimina scripts, iframes y manejadores inline."""
    parser = _SanitizadorHTML()
    parser.feed(html_sucio or "")
    parser.close()
    return "".join(parser.partes)


def _html_a_texto(html: str) -> str:
    """Convierte HTML en texto plano legible para la parte text/plain multipart."""
    con_saltos = re.sub(r"(?i)<(?:br|p|div|li|tr|h[1-6]|hr)[^>]*>", "\n", html or "")
    sin_tags = re.sub(r"<[^>]+>", " ", con_saltos)
    texto = unescape(sin_tags)
    lineas = [re.sub(r"[ \t]+", " ", ln).strip() for ln in texto.splitlines()]
    limpio = "\n".join(ln for ln in lineas if ln)
    return limpio or "Mensaje de administración."


_BASE_HTML = """<!DOCTYPE html>
<html lang="es"><body style="margin:0;padding:0;background:#f6f4ef;color:#1c1917;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background:#f6f4ef;padding:24px 12px;">
<tr><td align="center">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:560px;background:#fffefa;border:1px solid #e5e0d5;border-radius:12px;overflow:hidden;">
<tr><td style="background:#1b5e4b;height:5px;font-size:0;line-height:0;">&nbsp;</td></tr>
<tr><td style="padding:24px 28px 10px;font-size:12px;letter-spacing:0.08em;text-transform:uppercase;color:#57534e;font-weight:700;">$edificio</td></tr>
<tr><td style="padding:0 28px 24px;font-size:15px;line-height:1.55;color:#1c1917;">__CONTENIDO__</td></tr>
<tr><td style="padding:14px 28px;background:#f1ede4;border-top:1px solid #e5e0d5;font-size:12px;color:#57534e;">Aviso enviado por la administración de su comunidad.</td></tr>
</table>
</td></tr></table></body></html>"""

PLANTILLA_GASTO_COMUN = Template(_BASE_HTML.replace("__CONTENIDO__", """
<h2 style="margin:0 0 12px;font-size:20px;color:#1c1917;">Gastos comunes — $periodo</h2>
<p style="margin:0 0 12px;">Hola $nombre (departamento $unidad),</p>
<p style="margin:0 0 16px;">Te informamos el detalle de tu gasto común del periodo <b>$periodo</b>:</p>
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background:#f6f4ef;border:1px solid #e5e0d5;border-radius:8px;margin-bottom:16px;">
<tr><td style="padding:12px 16px;font-size:14px;color:#57534e;">Monto del periodo</td><td align="right" style="padding:12px 16px;font-size:18px;font-weight:700;color:#1c1917;">$monto</td></tr>
<tr><td style="padding:8px 16px;border-top:1px solid #e5e0d5;font-size:14px;color:#57534e;">Vencimiento</td><td align="right" style="padding:8px 16px;border-top:1px solid #e5e0d5;font-size:14px;font-weight:600;color:#1c1917;">$vencimiento</td></tr>
<tr><td style="padding:8px 16px 12px;border-top:1px solid #e5e0d5;font-size:14px;color:#57534e;">Código de transferencia</td><td align="right" style="padding:8px 16px 12px;border-top:1px solid #e5e0d5;font-family:monospace;font-size:14px;font-weight:700;color:#1b5e4b;">$codigo_cobro</td></tr>
</table>
<p style="margin:0;color:#57534e;font-size:14px;">Incluye ese código en el comentario de tu transferencia para conciliación automática.</p>"""))

PLANTILLA_CIRCULAR = Template(_BASE_HTML.replace("__CONTENIDO__", """
<h2 style="margin:0 0 12px;font-size:20px;color:#1c1917;">$asunto</h2>
<p style="margin:0 0 12px;">Estimado(a) $nombre:</p>
<div style="color:#1c1917;">$cuerpo</div>"""))

PLANTILLA_NOTIFICACION = Template(_BASE_HTML.replace("__CONTENIDO__", """
<h2 style="margin:0 0 12px;font-size:19px;color:#1c1917;">$titulo</h2>
<p style="margin:0;color:#1c1917;">$mensaje</p>"""))


def render(plantilla: Template, **ctx) -> str:
    limpio = {k: escape(str(v)) for k, v in ctx.items() if k != "cuerpo"}
    if "cuerpo" in ctx:
        limpio["cuerpo"] = sanitizar_html(str(ctx["cuerpo"]))
    return plantilla.safe_substitute(limpio)


def configurado() -> bool:
    return bool(settings.smtp_host)


def motivo_no_configurado() -> str:
    return "" if configurado() else "Falta SMTP_HOST en .env (servidor de correo no configurado)"


def enviar(destino: str, asunto: str, html: str) -> ResultadoEnvio:
    """Envía un correo y devuelve el resultado. Marca ``transitorio`` los fallos de red para que el worker reintente."""
    if not destino:
        return ResultadoEnvio(CANAL, NO_CONFIGURADO, "El residente no tiene correo registrado")
    if not configurado():
        return ResultadoEnvio(CANAL, NO_CONFIGURADO, motivo_no_configurado())
    if "\r" in str(destino) or "\n" in str(destino):
        return ResultadoEnvio(CANAL, ERROR, "Destinatario inválido")
    asunto_limpio = re.sub(r"[\r\n]+", " ", str(asunto or "")).strip() or "Notificación"
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = settings.smtp_from, destino.strip(), asunto_limpio
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid()
    msg.set_content(_html_a_texto(html))
    msg.add_alternative(html, subtype="html")
    ctx = ssl.create_default_context()
    try:
        if int(settings.smtp_port) == 465:
            with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=15, context=ctx) as s:
                if settings.smtp_user:
                    s.login(settings.smtp_user, settings.smtp_password)
                s.send_message(msg)
        else:
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as s:
                s.starttls(context=ctx)
                if settings.smtp_user:
                    s.login(settings.smtp_user, settings.smtp_password)
                s.send_message(msg)
    except smtplib.SMTPAuthenticationError:
        return ResultadoEnvio(CANAL, ERROR, "El servidor rechazó las credenciales (SMTP_USER / SMTP_PASSWORD)")
    except smtplib.SMTPRecipientsRefused:
        return ResultadoEnvio(CANAL, ERROR, f"El servidor rechazó el destinatario {destino}")
    except (smtplib.SMTPServerDisconnected, TimeoutError, OSError) as e:
        return ResultadoEnvio(CANAL, ERROR, f"Conexión con el servidor SMTP fallida ({e.__class__.__name__})",
                              transitorio=True)
    except smtplib.SMTPResponseException as e:
        return ResultadoEnvio(CANAL, ERROR, f"El servidor SMTP respondió {e.smtp_code}",
                              transitorio=400 <= e.smtp_code < 500)
    except smtplib.SMTPException as e:
        return ResultadoEnvio(CANAL, ERROR, f"Error SMTP ({e.__class__.__name__})")
    return ResultadoEnvio(CANAL, ENVIADO)

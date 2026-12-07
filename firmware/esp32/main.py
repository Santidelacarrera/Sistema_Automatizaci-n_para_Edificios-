"""Lector de acceso del portón: ESP32 + W5500 (Ethernet) + lector configurable + relé. MicroPython.

Flujo: leer credencial -> antirrebote local -> POST /api/v1/{edificio}/validar-acceso (X-Device-Key)
       -> relé SÓLO con HTTP 200. Sin red o sin respuesta: no abre. Errores de red: reintento corto.
Watchdog de hardware: reinicia el equipo si el bucle principal se queda bloqueado.

ESTADO: sin probar en equipo real. Probado con simulador (modo SIMULAR y firmware/tools/simular_lector.py).
Ver firmware/esp32/README.md para cableado, advertencias de niveles lógicos y lista de pruebas de banco.
"""
import time

import machine
import network
import ujson
import urequests
from machine import Pin

import config
from lectores import LectorSimulado, crear_lector

relay = None if config.SIMULAR else Pin(25, Pin.OUT, value=0)
led = None if config.SIMULAR else Pin(2, Pin.OUT, value=0)


def log(msg):
    print("[%7ds] %s" % (time.ticks_ms() // 1000, msg))


def _enmascarar(token):
    """Nunca se escribe la credencial completa en la consola: sólo los últimos 4 caracteres."""
    return "****" + token[-4:] if len(token) > 4 else "****"


def conectar_ethernet():
    from machine import SPI
    spi = SPI(1, 10_000_000, sck=Pin(14), mosi=Pin(13), miso=Pin(12))
    nic = network.WIZNET5K(spi, Pin(15), Pin(4))
    nic.active(True)
    nic.ifconfig(config.IP)
    return _esperar_enlace(nic, 50)


def _esperar_enlace(nic, intentos, wdt=None):
    for _ in range(intentos):
        if wdt:
            wdt.feed()
        if nic.isconnected():
            return nic
        time.sleep_ms(200)
    return nic


def reconectar(nic, wdt=None):
    """Reinicia la interfaz Ethernet. Mientras no haya enlace, el portón no abre."""
    log("reconectando Ethernet")
    nic.active(False)
    time.sleep_ms(500)
    if wdt:
        wdt.feed()
    nic.active(True)
    nic.ifconfig(config.IP)
    _esperar_enlace(nic, 25, wdt=wdt)
    log("Ethernet %s" % ("conectada" if nic.isconnected() else "sin enlace"))


def sincronizar_ntp(nic):
    """Sincroniza el reloj del RTC por NTP. Esencial para TLS/HTTPS."""
    if not getattr(config, "SINCRONIZAR_NTP", True):
        return True
    if nic is None or not nic.isconnected():
        return False
    try:
        import ntptime
        ntptime.host = getattr(config, "NTP_HOST", "pool.ntp.org")
        ntptime.settime()
        log("reloj RTC sincronizado vía NTP (%s)" % ntptime.host)
        return True
    except Exception as e:
        log("aviso NTP: %s (si usa HTTPS, verifique conectividad saliente para validar certificados)" % e)
        return False


def abrir(wdt=None):
    if config.SIMULAR:
        log("SIMULADO: relé activo %d ms" % config.RELAY_MS)
        return
    if wdt:
        wdt.feed()
    relay.value(1)
    if led:
        led.value(1)
    try:
        time.sleep_ms(config.RELAY_MS)
    finally:
        relay.value(0)
        if led:
            led.value(0)
        if wdt:
            wdt.feed()


def _post_http(url, data, headers, timeout_s):
    try:
        return urequests.post(url, data=data, headers=headers, timeout=timeout_s)
    except TypeError:
        import socket
        if hasattr(socket, "setdefaulttimeout"):
            socket.setdefaulttimeout(timeout_s)
        return urequests.post(url, data=data, headers=headers)


def enviar(token, tipo, wdt=None):
    """Devuelve (codigo_http, abrir_autorizado) fail-closed."""
    cuerpo = {"edificio_id": config.EDIFICIO_ID, "token_acceso": token, "punto": config.PUNTO}
    if tipo:
        cuerpo["tipo"] = tipo
    if config.DIRECCION:
        cuerpo["direccion"] = config.DIRECCION
    if config.SIMULAR:
        aceptado = token in config.SIMULAR_ACEPTADOS
        codigo = 200 if aceptado else 403
        log("SIMULADO POST validar-acceso %s -> %d" % (_enmascarar(token), codigo))
        return codigo, aceptado
    api_base = str(config.API_BASE or "").rstrip("/")
    url = "%s/api/v1/%s/validar-acceso" % (api_base, config.EDIFICIO_ID)
    headers = {"Content-Type": "application/json", "X-Device-Key": config.DEVICE_KEY}
    timeout_s = getattr(config, "TIMEOUT_HTTP_S", 3)
    ultimo_codigo = None
    for intento in range(1 + config.REINTENTOS):
        if wdt:
            wdt.feed()
        resp = None
        try:
            resp = _post_http(url, ujson.dumps(cuerpo), headers, timeout_s)
            ultimo_codigo = resp.status_code
            if ultimo_codigo in (502, 503, 504):
                # Error transitorio (base ocupada o proxy reiniciando): se reintenta como fallo de red.
                log("servidor ocupado (%d), intento %d" % (ultimo_codigo, intento + 1))
                if intento < config.REINTENTOS:
                    time.sleep_ms(config.REINTENTO_MS)
                continue
            if ultimo_codigo != 200:
                return ultimo_codigo, False
            try:
                datos = ujson.loads(resp.text)
            except ValueError:
                return 200, False
            return 200, isinstance(datos, dict) and datos.get("abrir") is True
        except Exception as e:  # error de red: se reintenta; una respuesta 403 nunca se reintenta
            log("red, intento %d: %s" % (intento + 1, e))
            if intento < config.REINTENTOS:
                time.sleep_ms(config.REINTENTO_MS)
        finally:
            if resp:
                resp.close()
    return ultimo_codigo, False


def main():
    if config.DEVICE_KEY is None and not config.SIMULAR:
        raise RuntimeError("falta DEVICE_KEY: crear config_local.py a partir de config_local.example.py")
    nic = None if config.SIMULAR else conectar_ethernet()
    ntp_ok = sincronizar_ntp(nic) if nic is not None else True
    lector = LectorSimulado(config.SIMULAR_CODIGOS) if config.SIMULAR else crear_lector()
    wdt = None if config.SIMULAR else machine.WDT(timeout=config.WATCHDOG_MS)
    log("listo: lector=%s punto=%s direccion=%s simulado=%s" % (
        lector.nombre, config.PUNTO, config.DIRECCION, config.SIMULAR))
    ultimo, ultimo_ms = None, 0
    ultimo_chequeo = None
    while True:
        if wdt:
            wdt.feed()
        ahora_chk = time.ticks_ms()
        if ultimo is not None and time.ticks_diff(ahora_chk, ultimo_ms) >= config.ANTIRREBOTE_MS:
            ultimo = None
        if nic is not None and (ultimo_chequeo is None or time.ticks_diff(ahora_chk, ultimo_chequeo) >= 5000):
            ultimo_chequeo = ahora_chk
            if not nic.isconnected():
                reconectar(nic, wdt=wdt)
            if nic.isconnected() and not ntp_ok:
                ntp_ok = sincronizar_ntp(nic)
        lectura = lector.leer()
        if lectura is None:
            time.sleep_ms(50)
            continue
        token, tipo = lectura
        ahora = time.ticks_ms()
        if token == ultimo and time.ticks_diff(ahora, ultimo_ms) < config.ANTIRREBOTE_MS:
            log("lectura repetida %s: ignorada (antirrebote)" % _enmascarar(token))
            continue
        ultimo, ultimo_ms = token, ahora
        if nic is not None and not nic.isconnected():
            log("sin red: no se abre")
            continue
        codigo, autorizado = enviar(token, tipo, wdt=wdt)
        if autorizado:
            log("ABRE %s" % _enmascarar(token))
            abrir(wdt=wdt)
        elif codigo is None:
            log("sin respuesta del servidor: no se abre %s" % _enmascarar(token))
        else:
            log("no abre %s: HTTP %d (abrir=false)" % (_enmascarar(token), codigo))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # fallo irrecuperable: reiniciar tras una pausa
        log("fatal: %s" % e)
        time.sleep(5)
        machine.reset()

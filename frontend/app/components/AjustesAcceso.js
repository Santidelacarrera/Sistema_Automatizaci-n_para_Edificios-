import { useEffect, useRef, useState } from "react";
import { mensajeError } from "../../lib/validar";
import { BannerProximamente } from "./ui";

export const MODOS = [
  { valor: "sticker_o_patente", titulo: "Sticker o patente", texto: "Abre con cualquiera de las dos. Es lo más cómodo; si alguien copia el sticker, puede abrir sin el auto." },
  { valor: "sticker_y_patente", titulo: "Sticker y patente", texto: "Abre sólo si el sticker y la patente son del mismo vehículo y se leen dentro de la ventana. Más seguro frente a clonación; exige buena lectura de patente." },
  { valor: "solo_sticker", titulo: "Sólo sticker", texto: "Ignora la cámara. Si el sticker no se lee, no abre." },
  { valor: "solo_patente", titulo: "Sólo patente", texto: "Ignora el sticker. Depende por completo de la cámara y de la luz." },
];

function ClaveLectores({ api }) {
  const [confirmar, setConfirmar] = useState(false);
  const [clave, setClave] = useState(null);
  const [copiado, setCopiado] = useState(false);
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);
  const confRef = useRef(null);
  useEffect(() => {
    if (!confirmar) return undefined;
    confRef.current?.focus();
    const onKey = (e) => { if (e.key === "Escape") setConfirmar(false); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [confirmar]);
  const rotar = async () => {
    if (busy) return;
    setBusy(true); setMsg(null); setCopiado(false);
    try { setClave((await api.rotarClaveLectores()).device_key); setConfirmar(false); }
    catch (e) { setMsg(mensajeError(e.detail ?? e.message)); }
    finally { setBusy(false); }
  };
  return (
    <section className="clave-lectores" aria-labelledby="clave-titulo">
      <h3 id="clave-titulo">Clave de los lectores</h3>
      <p className="ayuda">Cada lector se identifica con una clave. Si se pierde un lector o sospecha de una filtración, genere una nueva: los lectores con la clave anterior dejan de abrir hasta que se les cargue la nueva.</p>
      {clave ? (
        <div role="status" className="aviso ok">
          <p>Nueva clave (se muestra una sola vez; cópiela ahora):</p>
          <p><code className="clave-visible">{clave}</code></p>
          <button type="button" className="btn sec" onClick={() => { navigator.clipboard?.writeText(clave).then(() => { setCopiado(true); setTimeout(() => setCopiado(false), 2000); }).catch(() => {}); }}>{copiado ? "Copiado" : "Copiar"}</button>{" "}
          <button type="button" className="btn sec" onClick={() => { setClave(null); setCopiado(false); }}>Ya la guardé</button>
        </div>
      ) : confirmar ? (
        <div ref={confRef} tabIndex={-1} className="aviso err" role="alertdialog" aria-label="Confirmar cambio de clave" onKeyDown={(e) => { if (e.key === "Escape") setConfirmar(false); }}>
          <p>Los lectores dejarán de abrir hasta que les cargue la clave nueva. ¿Continuar?</p>
          <button type="button" className="btn" disabled={busy} onClick={rotar}>Sí, generar clave nueva</button>{" "}
          <button type="button" className="btn sec" onClick={() => setConfirmar(false)}>Cancelar</button>
        </div>
      ) : (
        <button type="button" className="btn sec" onClick={() => setConfirmar(true)}>Generar clave nueva</button>
      )}
      {msg && <p role="alert" className="aviso err">{msg}</p>}
    </section>
  );
}

export default function AjustesAcceso({ api }) {
  const [a, setA] = useState(null);
  const [errores, setErrores] = useState({});
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => { api.ajustesAcceso().then(setA).catch((e) => setMsg({ ok: false, t: mensajeError(e) })); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  if (!a) return msg ? <p role="alert" className="aviso err">{msg.t}</p> : <p className="vacio">Cargando ajustes…</p>;
  const set = (k) => (e) => {
    const v = e.target.type === "checkbox" ? e.target.checked
      : e.target.type === "number" ? (e.target.value === "" ? "" : Number(e.target.value))
        : e.target.value;
    setA({ ...a, [k]: v });
  };

  const guardar = async (e) => {
    e.preventDefault();
    if (busy) return;
    const err = {};
    const vCoinc = a.ventana_coincidencia_s;
    const vReb = a.antirrebote_s;
    const vUmbral = a.umbral_confianza_patente;
    if (!Number.isInteger(vCoinc) || vCoinc < 1 || vCoinc > 120) err.ventana_coincidencia_s = "Entre 1 y 120 segundos.";
    if (!Number.isInteger(vReb) || vReb < 0 || vReb > 60) err.antirrebote_s = "Entre 0 y 60 segundos (0 = sin antirrebote).";
    if (!Number.isFinite(vUmbral) || vUmbral < 0 || vUmbral > 1) err.umbral_confianza_patente = "Entre 0 y 1 (por ejemplo 0,85).";
    setErrores(err);
    if (Object.keys(err).length) { setMsg({ ok: false, t: "Revisa los valores marcados." }); return; }
    setBusy(true); setMsg(null);
    try {
      setA(await api.guardarAjustes({
        modo_acceso: a.modo_acceso, ventana_coincidencia_s: vCoinc, antirrebote_s: vReb,
        anti_passback: a.anti_passback, umbral_confianza_patente: vUmbral,
      }));
      setMsg({ ok: true, t: "Ajustes guardados. Rigen desde la próxima lectura." });
    } catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
    finally { setBusy(false); }
  };

  const modo = MODOS.find((m) => m.valor === a.modo_acceso);
  return (
    <>
    <BannerProximamente
      modulo="Modos de lectura y claves de lectores físicos"
      detalle="Los ajustes de hardware para lectores y antenas quedan listos para Fase 2. Puedes conservar la configuración o volver a ajustarla cuando conecten el portón físico."
    />
    <form className="form-admin" onSubmit={guardar} noValidate aria-labelledby="ajustes-titulo">
      <h3 id="ajustes-titulo">Cómo abre el portón</h3>
      <fieldset className="modos">
        <legend>Modo de acceso vehicular</legend>
        {MODOS.map((m) => (
          <label key={m.valor} className={`modo ${a.modo_acceso === m.valor ? "on" : ""}`}>
            <input type="radio" name="modo" value={m.valor} checked={a.modo_acceso === m.valor} onChange={set("modo_acceso")} />
            <span><b>{m.titulo}</b><span className="ayuda">{m.texto}</span></span>
          </label>
        ))}
      </fieldset>
      <p className="nota" role="note">Modo elegido: <b>{modo?.titulo}</b>. {modo?.valor === "sticker_y_patente" ? "Recomendado donde el riesgo de clonación sea alto." : ""}</p>

      <div className="grilla-form">
        <div className="campo">
          <label htmlFor="aj-ventana">Ventana de coincidencia (segundos)</label>
          <input id="aj-ventana" type="number" min="1" max="120" value={a.ventana_coincidencia_s} onChange={set("ventana_coincidencia_s")} aria-invalid={!!errores.ventana_coincidencia_s} aria-describedby={errores.ventana_coincidencia_s ? "aj-ventana-err" : "aj-ventana-ayuda"} />
          <span className="ayuda" id="aj-ventana-ayuda">Tiempo máximo entre el sticker y la patente en modo "sticker y patente". Por defecto 10 s.</span>
          {errores.ventana_coincidencia_s && <span id="aj-ventana-err" className="error-campo">{errores.ventana_coincidencia_s}</span>}
        </div>
        <div className="campo">
          <label htmlFor="aj-rebote">Antirrebote (segundos)</label>
          <input id="aj-rebote" type="number" min="0" max="60" value={a.antirrebote_s} onChange={set("antirrebote_s")} aria-invalid={!!errores.antirrebote_s} aria-describedby={errores.antirrebote_s ? "aj-rebote-err" : "aj-rebote-ayuda"} />
          <span className="ayuda" id="aj-rebote-ayuda">Ignora la misma credencial repetida en este tiempo. Por defecto 3 s.</span>
          {errores.antirrebote_s && <span id="aj-rebote-err" className="error-campo">{errores.antirrebote_s}</span>}
        </div>
        <div className="campo">
          <label htmlFor="aj-umbral">Confianza mínima de la patente</label>
          <input id="aj-umbral" type="number" step="0.05" min="0" max="1" value={a.umbral_confianza_patente} onChange={set("umbral_confianza_patente")} aria-invalid={!!errores.umbral_confianza_patente} aria-describedby={errores.umbral_confianza_patente ? "aj-umbral-err" : "aj-umbral-ayuda"} />
          <span className="ayuda" id="aj-umbral-ayuda">Lecturas de cámara por debajo de este valor no abren. Por defecto 0,85.</span>
          {errores.umbral_confianza_patente && <span id="aj-umbral-err" className="error-campo">{errores.umbral_confianza_patente}</span>}
        </div>
        <label className="chk">
          <input type="checkbox" checked={a.anti_passback} onChange={set("anti_passback")} aria-describedby="aj-ap-ayuda" />
          Anti-passback
        </label>
        <p className="ayuda" id="aj-ap-ayuda">Sólo funciona si el lector informa la dirección (entrada o salida). Impide entrar dos veces seguidas sin salir.</p>
      </div>
      <div className="acciones"><button className="btn" disabled={busy}>Guardar ajustes</button></div>
      {msg && <p role={msg.ok ? "status" : "alert"} className={`aviso ${msg.ok ? "ok" : "err"}`}>{msg.t}</p>}
    </form>
    <ClaveLectores api={api} />
    </>
  );
}

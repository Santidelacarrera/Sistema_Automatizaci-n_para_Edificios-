import { useEffect, useMemo, useRef, useState } from "react";
import { clp } from "../../lib/api";
import { mensajeError } from "../../lib/validar";
import { Morosidad, Resumen } from "./Morosidad";
import { hoyISO } from "./ui";

const SECCIONES = [["gastos", "Gastos comunes"], ["cartola", "Cartola bancaria"], ["circular", "Circular"], ["medidores", "Medidores"], ["mora", "Mora e intereses"], ["extras", "Multas y Fondo"]];
const mesActual = () => hoyISO().slice(0, 7);
const FILA = () => ({ k: Math.random().toString(36).slice(2), concepto: "", monto: "", tipo: "ordinario", base: "coeficiente", servicio: "agua" });

function Aviso({ msg }) {
  return msg ? <p role="status" aria-live={msg.ok ? "polite" : "assertive"} className={`aviso ${msg.ok ? "ok" : "err"}`}>{msg.t}</p> : null;
}
function Campo({ id, label, error, ayuda, children }) {
  return (
    <div className="campo">
      <label htmlFor={id}>{label}</label>
      {children}
      {ayuda && !error && <span className="ayuda" id={`${id}-ayuda`}>{ayuda}</span>}
      {error && <span className="error-campo" id={`${id}-error`}>{error}</span>}
    </div>
  );
}
// Mensaje claro para el resultado de un envío masivo (el backend dice si se encoló o por qué no).
const textoEnvio = (r) => r.encolado ? { ok: true, t: "Se están enviando en segundo plano. Los que no tengan correo se omiten." }
  : { ok: false, t: r.motivo || "No se envió." };

function GenerarGastos({ api, unidades, onGenerado }) {
  const [periodo, setPeriodo] = useState(mesActual());
  const [venc, setVenc] = useState("");
  const [fondo, setFondo] = useState("0");
  const [filas, setFilas] = useState([FILA()]);
  const [err, setErr] = useState({});
  const [confirmar, setConfirmar] = useState(false);
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);
  const setFila = (k, campo, v) => setFilas(filas.map((f) => (f.k === k ? { ...f, [campo]: v } : f)));
  const total = filas.reduce((s, f) => s + (Number(f.monto) || 0), 0);
  const confirmarRef = useRef(null);
  useEffect(() => {
    if (!confirmar) return undefined;
    confirmarRef.current?.focus();
    const onKey = (e) => { if (e.key === "Escape") setConfirmar(false); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [confirmar]);

  const validar = () => {
    const x = {};
    if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(periodo)) x.periodo = "Elige el mes y el año.";
    if (!venc) x.venc = "Indica la fecha de vencimiento.";
    const fPct = Number(fondo);
    if (fondo === "" || !Number.isFinite(fPct) || fPct < 0 || fPct > 100) x.fondo = "El fondo debe estar entre 0 y 100%.";
    filas.forEach((f) => {
      if (!f.concepto.trim()) x[`c${f.k}`] = "Escribe el concepto.";
      else if (f.concepto.trim().length > 55) x[`c${f.k}`] = "El concepto no debe superar 55 caracteres.";
      if (!(Number(f.monto) > 0)) x[`m${f.k}`] = "El monto debe ser mayor que 0.";
    });
    setErr(x);
    return Object.keys(x).length === 0;
  };
  const pedirConfirmacion = (e) => { e.preventDefault(); setMsg(null); if (validar()) setConfirmar(true); else setMsg({ ok: false, t: "Revisa los campos marcados." }); };
  const generar = async () => {
    if (busy) return;
    setBusy(true); setMsg(null);
    try {
      const r = await api.generarGastos({ periodo, vencimiento: venc, fondo_reserva_pct: Number(fondo) || 0, gastos: filas.map(({ k, ...g }) => ({ ...g, concepto: g.concepto.trim(), monto: Number(g.monto) })) });
      setMsg({ ok: true, t: `Gastos de ${periodo} generados: ${clp(r.total)} repartidos entre ${r.unidades} departamentos.` });
      setConfirmar(false); setFilas([FILA()]); onGenerado();
    } catch (e) { setMsg({ ok: false, t: mensajeError(e) }); setConfirmar(false); }
    finally { setBusy(false); }
  };

  return (
    <form className="form-admin" onSubmit={pedirConfirmacion} noValidate aria-labelledby="gg-titulo">
      <h3 id="gg-titulo">Generar gastos comunes</h3>
      <div className="grid-form">
        <Campo id="gg-periodo" label="Mes" error={err.periodo}><input id="gg-periodo" type="month" value={periodo} onChange={(e) => setPeriodo(e.target.value)} aria-invalid={!!err.periodo} aria-describedby={err.periodo ? "gg-periodo-error" : undefined} /></Campo>
        <Campo id="gg-venc" label="Vence el" error={err.venc}><input id="gg-venc" type="date" value={venc} onChange={(e) => setVenc(e.target.value)} aria-invalid={!!err.venc} aria-describedby={err.venc ? "gg-venc-error" : undefined} /></Campo>
        <Campo id="gg-fondo" label="Fondo de reserva (%)" error={err.fondo} ayuda="Opcional. Se suma sobre los gastos ordinarios y se reparte por coeficiente; 0 no agrega nada."><input id="gg-fondo" type="number" min="0" max="100" step="0.5" value={fondo} onChange={(e) => setFondo(e.target.value)} aria-invalid={!!err.fondo} aria-describedby={err.fondo ? "gg-fondo-error" : "gg-fondo-ayuda"} /></Campo>
      </div>
      <fieldset className="gastos-filas">
        <legend>Gastos del mes</legend>
        {filas.map((f, i) => (
          <div className="gasto-fila" key={f.k}>
            <Campo id={`gg-c-${f.k}`} label={i === 0 ? "Concepto" : `Concepto ${i + 1}`} error={err[`c${f.k}`]}>
              <input id={`gg-c-${f.k}`} value={f.concepto} onChange={(e) => setFila(f.k, "concepto", e.target.value)} maxLength={55} placeholder="Administración, agua, remuneraciones…" aria-invalid={!!err[`c${f.k}`]} aria-describedby={err[`c${f.k}`] ? `gg-c-${f.k}-error` : undefined} />
            </Campo>
            <Campo id={`gg-m-${f.k}`} label="Monto total (CLP)" error={err[`m${f.k}`]}>
              <input id={`gg-m-${f.k}`} type="number" min="1" step="1" value={f.monto} onChange={(e) => setFila(f.k, "monto", e.target.value)} aria-invalid={!!err[`m${f.k}`]} aria-describedby={err[`m${f.k}`] ? `gg-m-${f.k}-error` : undefined} />
            </Campo>
            <Campo id={`gg-t-${f.k}`} label="Tipo">
              <select id={`gg-t-${f.k}`} value={f.tipo} onChange={(e) => setFila(f.k, "tipo", e.target.value)}><option value="ordinario">Ordinario</option><option value="extraordinario">Extraordinario</option></select>
            </Campo>
            <Campo id={`gg-b-${f.k}`} label="Se reparte por">
              <select id={`gg-b-${f.k}`} value={f.base} onChange={(e) => setFila(f.k, "base", e.target.value)}><option value="coeficiente">Coeficiente de copropiedad</option><option value="consumo">Consumo del medidor</option></select>
            </Campo>
            {f.base === "consumo" && (
              <Campo id={`gg-s-${f.k}`} label="Servicio medido">
                <select id={`gg-s-${f.k}`} value={f.servicio} onChange={(e) => setFila(f.k, "servicio", e.target.value)}><option value="agua">Agua</option><option value="gas">Gas</option><option value="calefaccion">Calefacción</option></select>
              </Campo>)}
            {filas.length > 1 && <button type="button" className="mini" onClick={() => setFilas(filas.filter((x) => x.k !== f.k))} aria-label={`Quitar gasto ${i + 1}`}>Quitar</button>}
          </div>))}
        <button type="button" className="btn sec" onClick={() => setFilas([...filas, FILA()])}>Agregar otro gasto</button>
      </fieldset>
      <p className="total-gastos">Total del mes: <b>{clp(total)}</b> entre {unidades} departamentos</p>
      {!confirmar && <div className="acciones"><button className="btn">Revisar y generar</button></div>}
      {confirmar && (
        <div ref={confirmarRef} tabIndex={-1} className="aviso err" role="alertdialog" aria-label="Confirmar generación de gastos comunes"
          onKeyDown={(e) => { if (e.key === "Escape") setConfirmar(false); }}>
          <p>Se emitirán <b>{clp(total)}</b> a {unidades} departamentos por {periodo}. Un mes ya generado no se puede volver a generar. ¿Continuar?</p>
          <button type="button" className="btn" disabled={busy} onClick={generar}>Sí, generar</button>{" "}
          <button type="button" className="btn sec" onClick={() => setConfirmar(false)}>Volver</button>
        </div>)}
      <Aviso msg={msg} />
    </form>
  );
}

function CoberturaComunicaciones({ api }) {
  const [cob, setCob] = useState(null);
  useEffect(() => {
    if (!api.operar) return;
    let vivo = true;
    api.operar("GET", "/comunicaciones/cobertura").then((r) => { if (vivo) setCob(r); }).catch(() => {});
    return () => { vivo = false; };
  }, [api]);
  if (!cob) return null;
  return (
    <p className={`cobertura-com ${cob.correo_configurado ? "ok" : "aviso-suave"}`}>
      <b>Cobertura:</b> {cob.con_correo} de {cob.activos} residente(s) activos con correo registrado
      {cob.sin_correo > 0 ? ` (${cob.sin_correo} sin correo se omiten)` : ""}.{" "}
      <span>{cob.correo_configurado ? "SMTP activo para envíos." : "SMTP aún pendiente de configurar."}</span>
    </p>
  );
}

function Periodos({ periodos, api }) {
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(null);
  const enviar = async (p) => {
    if (busy) return;
    setBusy(p); setMsg(null);
    try { setMsg(textoEnvio(await api.enviarGastos(p))); } catch (e) { setMsg({ ok: false, t: mensajeError(e) }); }
    finally { setBusy(null); }
  };
  return (
    <section aria-labelledby="pg-titulo" className="lista-reservas">
      <h3 id="pg-titulo">Meses generados</h3>
      <CoberturaComunicaciones api={api} />
      {periodos.length === 0 ? <p className="vacio">Aún no se genera ningún mes.</p> : (
        <table className="tabla">
          <thead><tr><th>Mes</th><th className="der">Emitido</th><th className="der">Por cobrar</th><th>Deptos</th><th><span className="solo-lector">Acciones</span></th></tr></thead>
          <tbody>{periodos.map((p) => (
            <tr key={p.periodo}><td className="n">{p.periodo}</td><td className="der">{clp(p.emitido)}</td><td className="der">{clp(p.pendiente)}</td><td>{p.unidades}</td>
              <td><button type="button" className="mini" disabled={Boolean(busy)} onClick={() => enviar(p.periodo)} aria-label={`Enviar el gasto común de ${p.periodo} por correo`}>Enviar por correo</button></td></tr>))}</tbody>
        </table>)}
      <Aviso msg={msg} />
    </section>
  );
}

function Cartola({ api, onListo }) {
  const [archivo, setArchivo] = useState(null);
  const [res, setRes] = useState(null);
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);
  const enviar = async (e) => {
    e.preventDefault();
    if (busy) return;
    setMsg(null); setRes(null);
    if (!archivo) { setMsg({ ok: false, t: "Elige el archivo CSV de la cartola." }); return; }
    if (archivo.size > 5_000_000) { setMsg({ ok: false, t: "El archivo supera 5 MB. Divídalo por meses." }); return; }
    setBusy(true);
    try { setRes(await api.conciliar(archivo)); onListo(); } catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
    finally { setBusy(false); }
  };
  return (
    <form className="form-admin" onSubmit={enviar} noValidate aria-labelledby="ca-titulo">
      <h3 id="ca-titulo">Conciliar cartola bancaria</h3>
      <p className="ayuda">Archivo CSV con las columnas <code>fecha</code>, <code>descripcion</code>, <code>monto</code> y, si el banco lo da, <code>id</code>. Se buscan el RUT o el código de pago (CC-…) en la descripción y se abona a la deuda más antigua. Subir dos veces la misma cartola no duplica abonos.</p>
      <div className="campo">
        <label htmlFor="ca-archivo">Archivo de la cartola</label>
        <input id="ca-archivo" type="file" accept=".csv,text/csv" onChange={(e) => { setArchivo(e.target.files?.[0] || null); setMsg(null); setRes(null); }} />
      </div>
      <div className="acciones"><button className="btn" disabled={busy}>Conciliar</button></div>
      <Aviso msg={msg} />
      {res && (
        <div className="resultado-cartola" role="status">
          <p><b>{res.conciliados.length}</b> pagos conciliados, <b>{res.sin_match.length}</b> sin identificar, <b>{res.duplicados}</b> ya registrados.</p>
          {res.sin_match.length > 0 && (<>
            <h4>Sin identificar (revise a mano)</h4>
            <table className="tabla"><thead><tr><th>Descripción</th><th className="der">Monto</th></tr></thead>
              <tbody>{res.sin_match.map((m) => <tr key={m.id}><td>{m.descripcion}</td><td className="der">{clp(m.monto)}</td></tr>)}</tbody></table>
          </>)}
        </div>)}
    </form>
  );
}

function Circular({ api }) {
  const [asunto, setAsunto] = useState("");
  const [cuerpo, setCuerpo] = useState("");
  const [err, setErr] = useState({});
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);
  const esc = (t) => t.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  const enviar = async (e) => {
    e.preventDefault();
    if (busy) return;
    setMsg(null);
    const x = {};
    if (!asunto.trim()) x.asunto = "Escribe el asunto.";
    if (!cuerpo.trim()) x.cuerpo = "Escribe el mensaje.";
    setErr(x);
    if (Object.keys(x).length) return;
    setBusy(true);
    try {
      // Texto plano del administrador → párrafos HTML escapados (nunca HTML suelto en el correo).
      const html = cuerpo.trim().split(/\n{2,}/).map((p) => `<p>${esc(p).replace(/\n/g, "<br>")}</p>`).join("");
      const r = await api.enviarCircular({ asunto: asunto.trim(), cuerpo_html: html });
      setMsg(textoEnvio(r));
      if (r?.encolado) { setAsunto(""); setCuerpo(""); }
    } catch (x2) { setMsg({ ok: false, t: mensajeError(x2) }); }
    finally { setBusy(false); }
  };
  return (
    <form className="form-admin" onSubmit={enviar} noValidate aria-labelledby="ci-titulo">
      <h3 id="ci-titulo">Enviar una circular</h3>
      <p className="ayuda">Se envía por correo a todos los residentes activos que tengan correo registrado.</p>
      <CoberturaComunicaciones api={api} />
      <Campo id="ci-asunto" label="Asunto" error={err.asunto}><input id="ci-asunto" value={asunto} onChange={(e) => setAsunto(e.target.value)} maxLength={150} aria-invalid={!!err.asunto} aria-describedby={err.asunto ? "ci-asunto-error" : undefined} /></Campo>
      <Campo id="ci-cuerpo" label="Mensaje" error={err.cuerpo} ayuda="Una línea en blanco separa los párrafos.">
        <textarea id="ci-cuerpo" rows={8} maxLength={10000} value={cuerpo} onChange={(e) => setCuerpo(e.target.value)} aria-invalid={!!err.cuerpo} aria-describedby={err.cuerpo ? "ci-cuerpo-error" : "ci-cuerpo-ayuda"} />
      </Campo>
      {(asunto.trim() || cuerpo.trim()) && (
        <aside className="vista-previa-correo" aria-label="Vista previa del correo">
          <div className="vista-previa-cab">Vista previa del correo</div>
          <h4>{asunto.trim() || "(Sin asunto)"}</h4>
          <p className="ayuda">Estimado(a) residente:</p>
          <div className="vista-previa-cuerpo">
            {cuerpo.trim() ? cuerpo.trim().split(/\n{2,}/).map((p, idx) => <p key={idx}>{p}</p>) : <p className="vacio">Escribe el contenido para previsualizarlo…</p>}
          </div>
        </aside>
      )}
      <div className="acciones"><button className="btn" disabled={busy}>Enviar a los residentes</button></div>
      <Aviso msg={msg} />
    </form>
  );
}

function Medidores({ api, unidades }) {
  const orden = useMemo(() => [...unidades].sort((a, b) => a.numero.localeCompare(b.numero)), [unidades]);
  const [f, setF] = useState({ unidad_id: "", periodo: mesActual(), servicio: "agua", consumo: "" });
  const [err, setErr] = useState({});
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);
  const [compPeriodoA, setCompPeriodoA] = useState(mesActual());
  const [compPeriodoB, setCompPeriodoB] = useState(mesActual());
  const [comparativa, setComparativa] = useState(null);
  const [errComp, setErrComp] = useState(null);
  const enviar = async (e) => {
    e.preventDefault();
    if (busy) return;
    setMsg(null);
    const x = {};
    if (!f.unidad_id) x.unidad_id = "Elige el departamento.";
    if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(f.periodo)) x.periodo = "Elige el mes.";
    const cons = Number(f.consumo);
    if (f.consumo === "" || !Number.isFinite(cons) || cons < 0) x.consumo = "Escribe el consumo (0 o más).";
    setErr(x);
    if (Object.keys(x).length) return;
    setBusy(true);
    try {
      await api.cargarLectura({ unidad_id: Number(f.unidad_id), periodo: f.periodo, servicio: f.servicio, consumo: cons });
      setMsg({ ok: true, t: "Lectura guardada." }); setF((prev) => ({ ...prev, consumo: "" }));
    } catch (x2) { setMsg({ ok: false, t: mensajeError(x2) }); }
    finally { setBusy(false); }
  };
  const compararConsumos = async (e) => {
    e.preventDefault();
    if (busy || !api.operar) return;
    setBusy(true); setErrComp(null);
    try {
      setComparativa(await api.operar("GET", `/medidores/comparar?periodo_a=${encodeURIComponent(compPeriodoA)}&periodo_b=${encodeURIComponent(compPeriodoB)}`));
    } catch (x2) { setErrComp({ ok: false, t: mensajeError(x2) }); }
    finally { setBusy(false); }
  };
  return (
    <div className="seccion-vista">
      <form className="form-admin" onSubmit={enviar} noValidate aria-labelledby="me-titulo">
        <h3 id="me-titulo">Lectura de medidor</h3>
        <p className="ayuda">Las lecturas del mes se usan al generar los gastos que se reparten por consumo.</p>
        <div className="grid-form">
          <Campo id="me-depto" label="Departamento" error={err.unidad_id}>
            <select id="me-depto" value={f.unidad_id} onChange={(e) => setF({ ...f, unidad_id: e.target.value })} aria-invalid={!!err.unidad_id}><option value="">Elegir…</option>{orden.map((u) => <option key={u.id} value={u.id}>{u.numero}</option>)}</select>
          </Campo>
          <Campo id="me-periodo" label="Mes" error={err.periodo}><input id="me-periodo" type="month" value={f.periodo} onChange={(e) => setF({ ...f, periodo: e.target.value })} aria-invalid={!!err.periodo} /></Campo>
          <Campo id="me-serv" label="Servicio"><select id="me-serv" value={f.servicio} onChange={(e) => setF({ ...f, servicio: e.target.value })}><option value="agua">Agua</option><option value="gas">Gas</option><option value="calefaccion">Calefacción</option></select></Campo>
          <Campo id="me-cons" label="Consumo" error={err.consumo}><input id="me-cons" type="number" min="0" step="0.001" value={f.consumo} onChange={(e) => setF({ ...f, consumo: e.target.value })} aria-invalid={!!err.consumo} /></Campo>
        </div>
        <div className="acciones"><button className="btn" disabled={busy}>Guardar lectura</button></div>
        <Aviso msg={msg} />
      </form>
      {api.operar && (
        <section className="form-admin" style={{ marginTop: "1rem" }} aria-labelledby="me-comp">
          <h3 id="me-comp">Comparar consumos entre períodos</h3>
          <form className="grid-form" onSubmit={compararConsumos}>
            <Campo id="me-pa" label="Período A"><input id="me-pa" type="month" value={compPeriodoA} onChange={(e) => setCompPeriodoA(e.target.value)} required /></Campo>
            <Campo id="me-pb" label="Período B"><input id="me-pb" type="month" value={compPeriodoB} onChange={(e) => setCompPeriodoB(e.target.value)} required /></Campo>
            <div className="acciones"><button className="btn sec" disabled={busy}>Comparar</button></div>
          </form>
          <Aviso msg={errComp} />
          {comparativa && (comparativa.comparativa.length === 0 ? <p className="vacio">Sin lecturas registradas para esos períodos.</p> : (
            <table className="tabla" style={{ marginTop: "0.75rem" }}>
              <thead><tr><th>Servicio</th><th className="der">{comparativa.periodo_a}</th><th className="der">{comparativa.periodo_b}</th><th className="der">Variación</th></tr></thead>
              <tbody>{comparativa.comparativa.map((c) => (
                <tr key={c.tipo}><td>{c.tipo}</td><td className="der">{c.periodo_a}</td><td className="der">{c.periodo_b}</td><td className="der">{c.variacion > 0 ? `+${c.variacion}` : c.variacion}</td></tr>
              ))}</tbody>
            </table>
          ))}
        </section>
      )}
    </div>
  );
}

function MultasYFondo({ api, unidades, onChange }) {
  const orden = useMemo(() => [...unidades].sort((a, b) => a.numero.localeCompare(b.numero)), [unidades]);
  const [multa, setMulta] = useState({ unidad_id: "", monto: "", motivo: "" });
  const [fondo, setFondo] = useState(null);
  const [movFondo, setMovFondo] = useState({ tipo: "ingreso", monto: "", concepto: "" });
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);

  const cargarFondo = async () => {
    if (!api.operar) return;
    try { setFondo(await api.operar("GET", "/finanzas/fondo-reserva")); }
    catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
  };
  useEffect(() => { cargarFondo(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  if (!api.operar) {
    return <p className="vacio">Multas y fondo de reserva requieren conexión al servidor.</p>;
  }

  const aplicarMulta = async (e) => {
    e.preventDefault();
    if (busy) return;
    const m = Number(multa.monto);
    if (!multa.unidad_id || !Number.isFinite(m) || m <= 0 || m > 999_999_999 || !multa.motivo.trim()) {
      setMsg({ ok: false, t: "Completa el departamento, un monto válido y el motivo de la multa." });
      return;
    }
    setMsg(null); setBusy(true);
    try {
      const r = await api.operar("POST", "/finanzas/multas", {
        unidad_id: Number(multa.unidad_id),
        monto: m,
        motivo: multa.motivo.trim(),
      });
      setMulta({ unidad_id: "", monto: "", motivo: "" });
      setMsg({ ok: true, t: `Multa aplicada (${clp(r.monto)}): ${r.concepto}.` });
      onChange();
    } catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
    finally { setBusy(false); }
  };

  const registrarFondo = async (e) => {
    e.preventDefault();
    if (busy) return;
    const m = Number(movFondo.monto);
    if (!Number.isFinite(m) || m <= 0 || m > 999_999_999 || !movFondo.concepto.trim()) {
      setMsg({ ok: false, t: "Indica un monto válido y el concepto del movimiento." });
      return;
    }
    setMsg(null); setBusy(true);
    try {
      await api.operar("POST", "/finanzas/fondo-reserva", {
        tipo: movFondo.tipo,
        monto: m,
        concepto: movFondo.concepto.trim(),
      });
      setMovFondo({ tipo: "ingreso", monto: "", concepto: "" });
      setMsg({ ok: true, t: "Movimiento del fondo de reserva registrado." });
      await cargarFondo();
    } catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
    finally { setBusy(false); }
  };

  return (
    <div className="seccion-vista">
      <form className="form-admin" onSubmit={aplicarMulta} aria-labelledby="mf-multa">
        <h3 id="mf-multa">Aplicar multa a unidad</h3>
        <div className="grid-form">
          <Campo id="mf-depto" label="Departamento multado">
            <select id="mf-depto" value={multa.unidad_id} onChange={(e) => setMulta({ ...multa, unidad_id: e.target.value })} required>
              <option value="">Elegir…</option>{orden.map((u) => <option key={u.id} value={u.id}>{u.numero}</option>)}
            </select>
          </Campo>
          <Campo id="mf-monto" label="Monto multa (CLP)"><input id="mf-monto" type="number" min="1" max="999999999" step="1" value={multa.monto} onChange={(e) => setMulta({ ...multa, monto: e.target.value })} required /></Campo>
          <Campo id="mf-motivo" label="Motivo de multa"><input id="mf-motivo" value={multa.motivo} onChange={(e) => setMulta({ ...multa, motivo: e.target.value })} maxLength={180} required /></Campo>
        </div>
        <div className="acciones"><button className="btn" disabled={busy}>Aplicar multa</button></div>
      </form>

      <section className="form-admin" aria-labelledby="mf-fondo" style={{ marginTop: "1rem" }}>
        <h3 id="mf-fondo">Fondo de reserva</h3>
        {fondo && <p className="ayuda">Saldo actual: <b>{clp(fondo.saldo)}</b> · Aportes: {clp(fondo.aportes)} · Egresos: {clp(fondo.egresos)}</p>}
        <form onSubmit={registrarFondo}>
          <div className="grid-form">
            <Campo id="fr-tipo" label="Tipo de movimiento">
              <select id="fr-tipo" value={movFondo.tipo} onChange={(e) => setMovFondo({ ...movFondo, tipo: e.target.value })}>
                <option value="ingreso">Aporte (ingreso)</option>
                <option value="egreso">Uso (egreso)</option>
              </select>
            </Campo>
            <Campo id="fr-monto" label="Monto fondo (CLP)"><input id="fr-monto" type="number" min="1" max="999999999" step="1" value={movFondo.monto} onChange={(e) => setMovFondo({ ...movFondo, monto: e.target.value })} required /></Campo>
            <Campo id="fr-concepto" label="Concepto fondo"><input id="fr-concepto" value={movFondo.concepto} onChange={(e) => setMovFondo({ ...movFondo, concepto: e.target.value })} maxLength={180} required /></Campo>
          </div>
          <div className="acciones"><button className="btn sec" disabled={busy}>Registrar en fondo</button></div>
        </form>
        {fondo?.movimientos?.length > 0 && (
          <ul className="items compacta" style={{ marginTop: "0.75rem" }}>
            {fondo.movimientos.slice(0, 10).map((m) => (
              <li key={m.id}>{m.fecha} · <b>{m.tipo === "ingreso" ? "+" : "-"}{clp(m.monto)}</b> · {m.concepto}</li>
            ))}
          </ul>
        )}
      </section>
      <Aviso msg={msg} />
    </div>
  );
}

export default function Finanzas({ api, data, onChange }) {
  const [sec, setSec] = useState("gastos");
  const [periodos, setPeriodos] = useState([]);
  const [errCarga, setErrCarga] = useState("");
  const [descargandoPdf, setDescargandoPdf] = useState(false);
  const [refrescoMora, setRefrescoMora] = useState(0);
  const cargar = async () => { try { setPeriodos(await api.periodosGastos()); setErrCarga(""); } catch (e) { setErrCarga(mensajeError(e)); } };
  const refrescar = () => { setRefrescoMora((r) => r + 1); onChange(); };
  useEffect(() => { cargar(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const descargarResumen = async () => {
    if (descargandoPdf) return;
    setDescargandoPdf(true); setErrCarga("");
    try { await api.descargar("/finanzas/resumen.pdf", "resumen-finanzas.pdf"); }
    catch (e) { setErrCarga(mensajeError(e)); }
    finally { setDescargandoPdf(false); }
  };
  return (
    <div className="finanzas-vista">
      <header className="vista-cab">
        <h2>Finanzas</h2>
        <p>Genere los gastos comunes del mes, concilie pagos con la cartola y avise a los residentes.</p>
        {api.descargar && <button type="button" className="btn sec" disabled={descargandoPdf} onClick={descargarResumen}>Descargar resumen financiero PDF</button>}
      </header>
      <div className="subtabs" role="tablist" aria-label="Secciones de finanzas" onKeyDown={(e) => {
        const idx = SECCIONES.findIndex(([k]) => k === sec);
        let n = -1;
        if (e.key === "ArrowRight") n = (idx + 1) % SECCIONES.length;
        else if (e.key === "ArrowLeft") n = (idx - 1 + SECCIONES.length) % SECCIONES.length;
        else if (e.key === "Home") n = 0;
        else if (e.key === "End") n = SECCIONES.length - 1;
        if (n >= 0) { e.preventDefault(); setSec(SECCIONES[n][0]); e.currentTarget.children[n]?.focus(); }
      }}>
        {SECCIONES.map(([k, t]) => <button key={k} type="button" id={`fin-tab-${k}`} role="tab" aria-selected={sec === k} aria-controls={`fin-panel-${k}`} tabIndex={sec === k ? 0 : -1} className={sec === k ? "tab on" : "tab"} onClick={() => setSec(k)}>{t}</button>)}
      </div>
      {errCarga && <p role="alert" className="aviso err">{errCarga}</p>}
      <div role="tabpanel" id={`fin-panel-${sec}`} aria-labelledby={`fin-tab-${sec}`}>
      {sec === "gastos" && (<><GenerarGastos api={api} unidades={data.unidades.length} onGenerado={() => { cargar(); refrescar(); }} /><Periodos periodos={periodos} api={api} /></>)}
      {sec === "cartola" && <Cartola api={api} onListo={refrescar} />}
      {sec === "circular" && <Circular api={api} />}
      {sec === "medidores" && <Medidores api={api} unidades={data.unidades} />}
      {sec === "mora" && (<div className="seccion-vista"><Resumen api={api} refresco={refrescoMora} /><Morosidad api={api} onChange={refrescar} /></div>)}
      {sec === "extras" && <MultasYFondo api={api} unidades={data.unidades} onChange={refrescar} />}
      </div>
    </div>
  );
}

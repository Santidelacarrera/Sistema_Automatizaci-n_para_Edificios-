"use client";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { apiHasBackend, cerrarSesion, client, confirmarMfa, confirmarRecuperacion, crearEdificio, demoSession, editarEdificio, listarEdificios, login, prepararMfa, session, solicitarRecuperacion } from "../lib/api";
import { mensajeError } from "../lib/validar";
import Operaciones from "./components/Operaciones";
import Comercial from "./components/Comercial";
import Administracion from "./components/Administracion";
import Edificios from "./components/Edificios";
import Cobranza from "./components/Cobranza";
import Comunidad from "./components/Comunidad";
import MiDepto from "./components/MiDepto";
import Drawer from "./components/Drawer";
import Fachada from "./components/Fachada";
import Finanzas from "./components/Finanzas";
import Porton from "./components/Porton";
import Reservas from "./components/Reservas";
import Visitas from "./components/Visitas";
import PortalPropietario from "./components/PortalPropietario";

const VISTAS = [["fachada", "Fachada"], ["propietario", "Mi Depto"], ["porton", "Portón"], ["visitas", "Visitas"], ["reservas", "Reservas"], ["cobranza", "Cobranza"], ["comunidad", "Conserjería"], ["finanzas", "Finanzas"], ["admin", "Administración"]];
const SOLO_ADMIN = ["admin", "finanzas", "reservas", "cobranza", "propietario"];
const PUEDE_ADMIN = (sess) => sess.demo || sess.rol === "admin" || sess.rol === "superadmin";
const ES_SUPERADMIN = (sess) => !sess.demo && sess.rol === "superadmin";

function Login({ onOk }) {
  const [f, setF] = useState({ edificio_id: "", email: "", password: "" });
  const [err, setErr] = useState("");
  const [info, setInfo] = useState("");
  const [busy, setBusy] = useState(false);
  const [codigo, setCodigo] = useState("");
  const [setup, setSetup] = useState(null);
  const [recModo, setRecModo] = useState(null); // null | "solicitar" | "confirmar"
  const [recToken, setRecToken] = useState("");
  const [nuevaPass, setNuevaPass] = useState("");
  const submit = async (e) => {
    e.preventDefault();
    if (busy) return;
    setBusy(true); setErr(""); setInfo("");
    try {
      if (recModo === "solicitar") {
        const res = await solicitarRecuperacion(f.edificio_id.trim(), f.email.trim());
        setInfo(res.mensaje);
        if (res.token_desarrollo) setRecToken(res.token_desarrollo);
        setRecModo("confirmar");
      } else if (recModo === "confirmar") {
        await confirmarRecuperacion(recToken.trim(), nuevaPass);
        setInfo("Contraseña actualizada. Ya puede iniciar sesión.");
        setRecModo(null); setRecToken(""); setNuevaPass(""); setF((x) => ({ ...x, password: "" }));
      } else if (setup) { onOk(await confirmarMfa(setup.token, codigo)); }
      else {
        const s = await login(f.edificio_id.trim(), f.email.trim(), f.password, codigo);
        if (s.mfa_setup_required) {
          const provision = await prepararMfa(s.setup_token, f.password);
          setSetup({ ...provision, token: s.setup_token }); setCodigo("");
        } else onOk(s);
      }
    }
    catch (x) { setErr(mensajeError(x)); }
    finally { setBusy(false); }
  };
  return (
    <main className="entrada">
      <div className="entrada-fachada" aria-hidden="true">
        {Array.from({ length: 28 }, (_, i) => <span key={i} className={[3, 9, 10, 17, 22].includes(i) ? "e-on" : [5, 14, 25].includes(i) ? "e-off" : ""} />)}
      </div>
      <form className="entrada-form" onSubmit={submit}>
        <h1>Fachada</h1>
        <p>{recModo ? "Recupere el acceso a su cuenta." : "Comunicaciones, gastos comunes, conserjería y vida en comunidad en un solo lugar."}</p>
        {apiHasBackend() && !recModo && (<>
          <label>Edificio<input value={f.edificio_id} onChange={(e) => setF({ ...f, edificio_id: e.target.value })} placeholder="edificio_a" required /></label>
          <label>Correo<input type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} required autoComplete="username" /></label>
          <label>Contraseña<input type="password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} required autoComplete="current-password" /></label>
          {setup && <div className="aviso"><p>Agregue esta clave a su aplicación autenticadora y confirme el código de seis dígitos para proteger la cuenta.</p><code className="gestion-recibo">{setup.secreto}</code></div>}
          <label>Código de autenticador{!setup && " (si está activo)"}<input value={codigo} onChange={(e) => setCodigo(e.target.value)} inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" maxLength={6} required={Boolean(setup)} /></label>
          <button className="btn" disabled={busy}>Entrar</button>
          <button type="button" className="mini" onClick={() => { setRecModo("solicitar"); setErr(""); setInfo(""); }}>¿Olvidaste tu contraseña?</button>
        </>)}
        {apiHasBackend() && recModo === "solicitar" && (<>
          <label>Edificio<input value={f.edificio_id} onChange={(e) => setF({ ...f, edificio_id: e.target.value })} placeholder="edificio_a" required /></label>
          <label>Correo<input type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} required autoComplete="username" /></label>
          <button className="btn" disabled={busy}>Enviar código de recuperación</button>
          <button type="button" className="mini" onClick={() => { setRecModo(null); setErr(""); setInfo(""); }}>Volver al inicio de sesión</button>
        </>)}
        {apiHasBackend() && recModo === "confirmar" && (<>
          <label>Código de recuperación<input value={recToken} onChange={(e) => setRecToken(e.target.value)} required /></label>
          <label>Nueva contraseña<input type="password" value={nuevaPass} onChange={(e) => setNuevaPass(e.target.value)} minLength={8} required autoComplete="new-password" /></label>
          <button className="btn" disabled={busy}>Cambiar contraseña</button>
          <button type="button" className="mini" onClick={() => { setRecModo(null); setErr(""); setInfo(""); }}>Volver al inicio de sesión</button>
        </>)}
        {info && <p role="status" className="aviso ok">{info}</p>}
        {err && <p role="alert" className="aviso err">{err}</p>}
        <button type="button" className="btn sec" disabled={busy} onClick={() => onOk(demoSession())}>Ver con datos de ejemplo</button>
      </form>
      <section className="landing-publica" aria-label="Información de la plataforma">
        <h2>Administración residencial pensada para comunidades reales</h2>
        <ul>
          <li><strong>Comunicaciones automáticas:</strong> envío transaccional de colillas, circulares, avisos de encomiendas y recordatorios por correo o WhatsApp sin pérdida de envíos.</li>
          <li><strong>Finanzas y gastos comunes:</strong> prorrateo por alícuota, conciliación bancaria por cartola, fondo de reserva, convenios y reportes PDF.</li>
          <li><strong>Conserjería y comunidad:</strong> libro de portería, visitas con QR, reservas, asambleas con actas PDF y control de portón físico (<em>Próximamente · Fase 2</em>).</li>
        </ul>
      </section>
    </main>
  );
}

function Panel({ sess: sesionInicial, onSalir, tema, alternarTema }) {
  const [edificioId, setEdificioId] = useState(sesionInicial.edificio_id);
  const [edificios, setEdificios] = useState([]);
  const [errEdificios, setErrEdificios] = useState("");
  const sess = useMemo(() => ({ ...sesionInicial, edificio_id: edificioId }), [sesionInicial, edificioId]);
  const api = useMemo(() => client(sess), [sess]);
  const [vista, setVista] = useState("fachada");
  const [data, setData] = useState(null);
  const [accesos, setAccesos] = useState([]);
  const [visitas, setVisitas] = useState([]);
  const [cob, setCob] = useState({ morosos: [], total: 0 });
  const [sel, setSel] = useState(null);
  const [filtro, setFiltro] = useState(null);
  const [err, setErr] = useState("");
  const [sidebarAbierto, setSidebarAbierto] = useState(true);
  const [busqueda, setBusqueda] = useState("");
  const [resultadosBusq, setResultadosBusq] = useState(null);
  const cargaSeq = useRef(0);

  useEffect(() => {
    const q = busqueda.trim();
    if (q.length < 2) { setResultadosBusq(null); return; }
    if (sess.demo && data) {
      const t = q.toLowerCase();
      setResultadosBusq({
        unidades: data.unidades.filter((x) => x.numero.toLowerCase().includes(t)).slice(0, 6),
        residentes: [], incidencias: [], documentos: [], proveedores: [],
      });
      return;
    }
    let activo = true;
    const timer = setTimeout(() => {
      api.operar("GET", `/buscar?q=${encodeURIComponent(q)}`)
        .then((res) => { if (activo) setResultadosBusq(res); })
        .catch(() => { if (activo) setResultadosBusq(null); });
    }, 250);
    return () => { activo = false; clearTimeout(timer); };
  }, [busqueda, edificioId]); // eslint-disable-line react-hooks/exhaustive-deps

  const cargar = useCallback(async () => {
    const seq = ++cargaSeq.current;
    try {
      const [d, a, v, c] = await Promise.all([api.panel(), api.accesos(), api.visitas(),
        PUEDE_ADMIN(sess) ? api.cobranza() : Promise.resolve({ morosos: [], total: 0 })]);
      if (seq !== cargaSeq.current) return;
      setData(d); setAccesos(a); setVisitas(v); setCob(c); setErr("");
    } catch (e) {
      if (seq !== cargaSeq.current) return;
      if (e.status === 401) onSalir(); else setErr(mensajeError(e));
    }
  }, [sess.token, edificioId]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { setData(null); setSel(null); cargar(); const t = setInterval(cargar, 10000); return () => clearInterval(t); }, [cargar]);

  // Sincronización en tiempo real por WebSocket; el polling de 10 s permanece activo como respaldo.
  useEffect(() => {
    if (sess.demo || !sess.token || typeof WebSocket === "undefined" || typeof window === "undefined") return undefined;
    const base = (process.env.NEXT_PUBLIC_API_URL || window.location.origin).replace(/^http/, "ws").replace(/\/$/, "");
    let ws = null;
    let keepalive = null;
    try {
      ws = new WebSocket(`${base}/ws/edificios/${encodeURIComponent(edificioId)}?token=${encodeURIComponent(sess.token)}`);
      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data);
          if (msg?.tipo && msg.tipo !== "conectado" && msg.tipo !== "pong") cargar();
        } catch { /* ignorar mensajes no JSON */ }
      };
      ws.onerror = () => {};
      keepalive = setInterval(() => {
        try { if (ws?.readyState === WebSocket.OPEN) ws.send("ping"); } catch {}
      }, 30000);
    } catch { /* fallback silencioso al polling de 10 s */ }
    return () => {
      if (keepalive) clearInterval(keepalive);
      try { ws?.close(); } catch {}
    };
  }, [edificioId, sess.demo, sess.token, cargar]);

  // Al cambiar de sección se refresca al tiro: el portón y la cobranza no deben mostrar datos de hace 10 s.
  const primeraVista = useRef(true);
  useEffect(() => {
    if (primeraVista.current) { primeraVista.current = false; return; }
    cargar();
  }, [vista]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!ES_SUPERADMIN(sesionInicial)) return;
    listarEdificios(sesionInicial).then(setEdificios).catch((e) => setErrEdificios(mensajeError(e)));
  }, [sesionInicial.token]); // eslint-disable-line react-hooks/exhaustive-deps

  const abrirEdificio = (id) => { setEdificioId(id); setVista("fachada"); };

  if (!data) {
    if (!err) return <main className="cargando" role="status">Abriendo el edificio…</main>;
    return (
      <main className="cargando">
        <div className="cargando-err">
          <p role="alert" className="aviso err">{err}</p>
          <div className="acciones">
            <button type="button" className="btn" onClick={cargar}>Reintentar</button>
            <button type="button" className="btn sec" onClick={onSalir}>Salir</button>
          </div>
        </div>
      </main>
    );
  }
  const u = data.unidades.find((x) => x.id === sel);
  const n = (p) => data.unidades.filter(p).length;
  const resumen = [
    ...(PUEDE_ADMIN(sess) ? [["persiana", `${n((x) => x.vencida > 0)} con deuda vencida`]] : []),
    ["encendida", `${n((x) => x.visitas_activas > 0)} con visita`],
    ["vacia", `${n((x) => !x.residentes.length)} sin residentes`],
  ];

  return (
    <div className="shell">
      <header className="cab">
        <div className="cab-izq">
          <button type="button" className="btn-icono" aria-label="Alternar barra lateral" aria-expanded={sidebarAbierto} onClick={() => setSidebarAbierto((v) => !v)}>☰</button>
          <div className="marca">
            <svg aria-hidden="true" className="marca-icono" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
              <path d="M4 21V5a1 1 0 0 1 1-1h8a1 1 0 0 1 1 1v16" />
              <path d="M14 9h5a1 1 0 0 1 1 1v11" />
              <path d="M2 21h20" />
              <path d="M7 8h2M7 12h2M7 16h2M17 13h1M17 17h1" />
            </svg>
            <b>Fachada</b>
            <span>{data.edificio.nombre}{sess.demo ? " · ejemplo" : ""}</span>
          </div>
        </div>
        {ES_SUPERADMIN(sesionInicial) && (
          <label className="selector-edificio">Edificio
            <select value={edificioId} onChange={(e) => abrirEdificio(e.target.value)}>
              {(edificios.length ? edificios : [{ id: edificioId, nombre: data.edificio.nombre }]).map((e) => <option key={e.id} value={e.id}>{e.nombre}</option>)}
            </select>
          </label>)}
        <div className="busqueda-global" onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setResultadosBusq(null); }}>
          <input type="search" aria-label="Búsqueda global" placeholder="Buscar depto, residente, documento…"
            value={busqueda} onChange={(e) => setBusqueda(e.target.value)} onKeyDown={(e) => { if (e.key === "Escape") setResultadosBusq(null); }} />
          {resultadosBusq && (
            <div className="busqueda-resultados" role="region" aria-label="Resultados de búsqueda">
              {resultadosBusq.unidades?.map((uItem) => (
                <button key={`u-${uItem.id}`} type="button" onClick={() => { setSel(uItem.id); setVista("fachada"); setBusqueda(""); setResultadosBusq(null); }}>
                  Depto {uItem.numero}{uItem.torre ? ` · Torre ${uItem.torre}` : ""}
                </button>
              ))}
              {resultadosBusq.residentes?.map((rItem) => (
                <button key={`r-${rItem.id}`} type="button" onClick={() => { setSel(rItem.unidad_id); setVista("fachada"); setBusqueda(""); setResultadosBusq(null); }}>
                  Residente: {rItem.nombre}
                </button>
              ))}
              {resultadosBusq.incidencias?.map((iItem) => (
                <button key={`i-${iItem.id}`} type="button" onClick={() => { setVista("operaciones"); setBusqueda(""); setResultadosBusq(null); }}>
                  Incidencia: {iItem.titulo} ({iItem.estado})
                </button>
              ))}
              {resultadosBusq.documentos?.map((dItem) => (
                <button key={`d-${dItem.id}`} type="button" onClick={() => { setVista("operaciones"); setBusqueda(""); setResultadosBusq(null); }}>
                  Doc: {dItem.titulo}
                </button>
              ))}
              {resultadosBusq.proveedores?.map((pItem) => (
                <button key={`p-${pItem.id}`} type="button" onClick={() => { setVista("operaciones"); setBusqueda(""); setResultadosBusq(null); }}>
                  Proveedor: {pItem.nombre}{pItem.servicio ? ` (${pItem.servicio})` : ""}
                </button>
              ))}
              {(!resultadosBusq.unidades?.length && !resultadosBusq.residentes?.length && !resultadosBusq.incidencias?.length && !resultadosBusq.documentos?.length && !resultadosBusq.proveedores?.length) && (
                <span className="busqueda-vacia">Sin coincidencias</span>
              )}
            </div>
          )}
        </div>
        <div className="cab-acciones">
          <button type="button" className="btn-tema" title="Cambiar tema claro u oscuro" onClick={alternarTema}>
            {tema === "oscuro" ? "Modo claro" : "Modo oscuro"}
          </button>
          <button type="button" className="salir" onClick={onSalir}>Salir</button>
        </div>
      </header>
      {err && <p role="alert" className="banda">{err}</p>}
      <div className="cuerpo-layout">
        <nav aria-label="Secciones" className={sidebarAbierto ? "sidebar" : "sidebar colapsada"}>
          {[...(ES_SUPERADMIN(sesionInicial) ? [["edificios", "Edificios"], ["comercial", "Administración SaaS"], ...VISTAS] : VISTAS),
            ...(!sess.demo ? [["operaciones", "Gestión comunitaria"]] : [])].filter(([k]) => !SOLO_ADMIN.includes(k) || PUEDE_ADMIN(sess)).map(([k, t]) => (
            <button key={k} type="button" className={vista === k ? "tab on" : "tab"} aria-current={vista === k ? "page" : undefined} onClick={() => setVista(k)}>
              {t}{k === "porton" && <span className="pill-prox" aria-hidden="true">Próx.</span>}{k === "cobranza" && cob.morosos.length > 0 ? <sup>{cob.morosos.length}</sup> : null}
            </button>))}
        </nav>
        <main className={`vista ${u && vista === "fachada" ? "con-drawer" : ""}`}>
        {vista === "fachada" && (<>
          <section className="centro">
            <div className="resumen">
              {resumen.map(([k, t]) => (
                <button key={k} type="button" className={`chip ${filtro === k ? "on" : ""}`} aria-pressed={filtro === k} onClick={() => setFiltro(filtro === k ? null : k)}>
                  <i className={`ventana-mini ${k}`} />{t}</button>))}
            </div>
            <Fachada data={data} filtro={filtro} seleccionada={sel} onSelect={setSel} />
          </section>
          {u && <Drawer key={u.id} u={u} api={api} onClose={() => setSel(null)} onChange={cargar} esAdmin={PUEDE_ADMIN(sess)} unidades={data.unidades} onVerPortal={PUEDE_ADMIN(sess) ? (id) => { setSel(id); setVista("propietario"); } : undefined} />}
        </>)}
        {vista === "propietario" && PUEDE_ADMIN(sess) && <PortalPropietario data={data} api={api} sess={sess} deptoInicial={sel} onSalir={onSalir} />}
        {vista === "porton" && <Porton accesos={accesos} data={data} />}
        {vista === "visitas" && <Visitas key={edificioId} visitas={visitas} data={data} api={api} />}
        {vista === "cobranza" && PUEDE_ADMIN(sess) && <Cobranza key={edificioId} cob={cob} api={api} onChange={cargar} />}
        {vista === "reservas" && PUEDE_ADMIN(sess) && <Reservas key={edificioId} api={api} data={data} onChange={cargar} />}
        {vista === "finanzas" && PUEDE_ADMIN(sess) && <Finanzas key={edificioId} api={api} data={data} onChange={cargar} />}
        {vista === "comunidad" && <Comunidad key={edificioId} api={api} data={data} esAdmin={PUEDE_ADMIN(sess)} onChange={cargar} />}
        {vista === "admin" && PUEDE_ADMIN(sess) && <Administracion key={edificioId} api={api} data={data} onChange={cargar} />}
        {vista === "operaciones" && !sess.demo && <Operaciones key={edificioId} api={api} esAdmin={PUEDE_ADMIN(sess)} unidades={data.unidades} onChange={cargar} />}
        {vista === "comercial" && ES_SUPERADMIN(sesionInicial) && <Comercial sess={sesionInicial} edificios={edificios} onEdificiosChange={async () => setEdificios(await listarEdificios(sesionInicial))} />}
        {vista === "edificios" && ES_SUPERADMIN(sesionInicial) && <Edificios lista={edificios} activo={edificioId} onAbrir={abrirEdificio} error={errEdificios}
          onCrear={async (body) => { await crearEdificio(sesionInicial, body); setEdificios(await listarEdificios(sesionInicial)); }}
          onEditar={async (id, body) => { await editarEdificio(sesionInicial, id, body); setEdificios(await listarEdificios(sesionInicial)); }} />}
      </main>
      </div>
    </div>
  );
}

export default function Page() {
  const [sess, setSess] = useState(undefined);
  const [tema, setTema] = useState("claro");
  useEffect(() => {
    setSess(session.get());
    let saved = null;
    try { saved = typeof window !== "undefined" ? window.localStorage.getItem("fachada_tema") : null; } catch {}
    if (saved === "oscuro") setTema("oscuro");
  }, []);
  useEffect(() => {
    if (typeof document !== "undefined") {
      document.documentElement.setAttribute("data-theme", tema === "oscuro" ? "dark" : "light");
    }
  }, [tema]);
  const alternarTema = () => {
    setTema((t) => {
      const siguiente = t === "oscuro" ? "claro" : "oscuro";
      try { if (typeof window !== "undefined") window.localStorage.setItem("fachada_tema", siguiente); } catch {}
      return siguiente;
    });
  };
  const entrar = (s) => { session.set(s); setSess(s); };
  const salir = async () => { try { await cerrarSesion(sess); } catch { /* Sesión local siempre se cierra; el servidor puede estar desconectado. */ } finally { session.clear(); setSess(null); } };
  const apiResidente = useMemo(() => (sess && !sess.demo && sess.rol === "residente" ? client(sess) : null), [sess]);
  if (sess === undefined) return null;
  if (apiResidente) return <MiDepto api={apiResidente} nombre={sess.nombre} onSalir={salir} tema={tema} alternarTema={alternarTema} />;
  return sess ? <Panel sess={sess} onSalir={salir} tema={tema} alternarTema={alternarTema} /> : <Login onOk={entrar} />;
}

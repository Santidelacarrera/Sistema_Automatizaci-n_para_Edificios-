const fs = require("fs");
const { test, expect } = require("@playwright/test");
const API = process.env.E2E_API;
const PASS = process.env.E2E_PASSWORD;
const ED = process.env.E2E_EDIFICIO;
test.skip(!PASS || !API, "Ejecutar con scripts/e2e_local.py");

async function entrar(page, email = "admin@e2e.cl") {
  await page.goto("/");
  await page.getByLabel("Edificio", { exact: true }).fill(ED);
  await page.getByLabel("Correo", { exact: true }).fill(email);
  await page.getByLabel("Contraseña", { exact: true }).fill(PASS);
  await page.getByRole("button", { name: "Entrar", exact: true }).click();
}

test("residente reporta, administrador resuelve y residente lee la notificación", async ({ page, browser }) => {
  await entrar(page, "residente@e2e.cl");
  await page.getByLabel("Título de incidencia").fill("Fuga E2E de agua");
  await page.getByLabel("Descripción", { exact: true }).fill("Se detecta agua bajo la puerta de entrada.");
  await page.getByRole("button", { name: "Enviar incidencia" }).click();
  await expect(page.getByRole("button", { name: "Fuga E2E de agua", exact: true })).toBeVisible();
  const adminContext = await browser.newContext(); const admin = await adminContext.newPage();
  try {
    await entrar(admin);
    await admin.getByRole("button", { name: "Gestión comunitaria", exact: true }).click();
    await admin.getByRole("button", { name: "Incidencias", exact: true }).click();
    await admin.getByRole("button", { name: "Fuga E2E de agua", exact: true }).click();
    await admin.getByLabel("Estado", { exact: true }).selectOption("resuelta");
    await admin.getByRole("button", { name: "Guardar seguimiento" }).click();
    await expect(admin.getByRole("status")).toContainText("Cambios guardados");
    await page.getByRole("button", { name: "Notificaciones", exact: true }).click();
    await expect(page.getByText("Fuga E2E de agua: resuelta")).toBeVisible();
    await page.getByRole("button", { name: "Marcar como leída" }).last().click();
    await expect(page.getByText("Notificación marcada como leída.")).toBeVisible();
  } finally { await adminContext.close(); }
});

test("conserjería carga el panel sin solicitar cobranza", async ({ page }) => {
  const solicitudes = [];
  page.on("request", (r) => solicitudes.push(r.url()));
  await entrar(page, "conserje@e2e.cl");
  await expect(page.getByRole("grid")).toBeVisible();
  await expect(page.getByRole("button", { name: "Cobranza", exact: true })).toHaveCount(0);
  expect(solicitudes.some((url) => url.endsWith("/cobranza"))).toBe(false);
  await page.getByRole("button", { name: "Conserjería", exact: true }).click();
  await expect(page.getByRole("heading", { name: /Encomiendas|Conserjería/ }).first()).toBeVisible();
});

test("asamblea: padrón, asistencia, voto y acta con backend real", async ({ page, request, browser }) => {
  const login = await request.post(API + "/auth/login", { data: { edificio_id: ED, email: "admin@e2e.cl", password: PASS } });
  const headers = { Authorization: `Bearer ${(await login.json()).access_token}` };
  const residentes = await (await request.get(`${API}/edificios/${ED}/residentes`, { headers })).json();
  const residente = residentes.find((r) => r.email === "residente@e2e.cl");
  await entrar(page);
  await page.getByRole("button", { name: "Gestión comunitaria", exact: true }).click();
  await page.getByRole("button", { name: "Asambleas", exact: true }).click();
  await page.getByLabel("Título de asamblea").fill("Asamblea de prueba E2E");
  await page.getByLabel("Agenda", { exact: true }).fill("Resolver la propuesta de presupuesto.");
  await page.getByLabel("Fecha de asamblea").fill("2027-04-10T18:00");
  await page.getByRole("button", { name: "Crear borrador de asamblea" }).click();
  await page.getByRole("button", { name: "Asamblea de prueba E2E", exact: true }).click();
  await page.getByLabel("Representante autorizado").selectOption(String(residente.id));
  await page.getByRole("button", { name: "Agregar al padrón" }).click();
  await page.getByRole("button", { name: "Abrir votación y fijar padrón" }).click();
  const c = await browser.newContext(); const rp = await c.newPage();
  try {
    await entrar(rp, "residente@e2e.cl");
    await rp.getByRole("button", { name: "Asambleas", exact: true }).click();
    await rp.getByRole("button", { name: "Asamblea de prueba E2E", exact: true }).click();
    await rp.getByRole("button", { name: "Confirmar mi asistencia" }).click();
    await rp.getByLabel("A favor", { exact: true }).check();
    await rp.getByRole("button", { name: "Confirmar voto", exact: true }).click();
    await expect(rp.getByText("Recibo de su voto:")).toBeVisible();
    await page.getByLabel("Acta y acuerdos").fill("La propuesta queda aprobada en la consulta comunitaria.");
    await page.getByRole("button", { name: "Cerrar votación y guardar acta" }).click();
    await expect(page.getByRole("heading", { name: "Resultados", exact: true })).toBeVisible();
    await expect(page.getByRole("row").filter({ hasText: "A favor" })).toContainText("1");

    const [dlActa] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("button", { name: "Descargar acta PDF" }).click(),
    ]);
    expect(fs.readFileSync(await dlActa.path()).subarray(0, 5).toString("ascii")).toBe("%PDF-");

    const [dlComite] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("button", { name: "Descargar informe para comité PDF" }).click(),
    ]);
    expect(fs.readFileSync(await dlComite.path()).subarray(0, 5).toString("ascii")).toBe("%PDF-");
  } finally { await c.close(); }
});

test("gestión responsive y accesibilidad básica con datos reales", async ({ page }) => {
  await entrar(page);
  await page.getByRole("button", { name: "Gestión comunitaria", exact: true }).click();
  await expect(page.getByText("Residentes activos", { exact: true })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("button", { name: "Incidencias", exact: true }).click();
  await expect(page.getByLabel("Título de incidencia")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true);
  const AxeBuilder = require("@axe-core/playwright").default;
  const resultado = await new AxeBuilder({ page }).include(".gestion-comunidad").analyze();
  expect(resultado.violations.filter((v) => ["serious", "critical"].includes(v.impact))).toEqual([]);
  await page.screenshot({ path: "../.artifacts/e2e/gestion-movil.png", fullPage: true });
});

test("contabilidad, personal y asistente IA con backend real", async ({ page }) => {
  await entrar(page);
  await page.getByRole("button", { name: "Gestión comunitaria", exact: true }).click();
  await page.getByRole("button", { name: "Contabilidad", exact: true }).click();
  await expect(page.getByText("Caja disponible")).toBeVisible();
  await page.getByLabel("Concepto").fill("Mantención eléctrica E2E");
  await page.getByLabel("Monto (CLP)").fill("45000");
  await page.getByRole("button", { name: "Registrar en libro contable" }).click();
  await expect(page.getByRole("status")).toContainText("Cambios guardados");

  await page.getByRole("button", { name: "Personal y comunidad", exact: true }).click();
  await page.getByLabel("Nombre completo").fill("Luis Conserje E2E");
  await page.getByLabel("RUT", { exact: true }).fill("12.345.678-5");
  await page.getByRole("button", { name: "Registrar trabajador" }).click();
  const itemTrab = page.locator("li", { hasText: "Luis Conserje E2E" });
  await expect(itemTrab).toBeVisible();
  await itemTrab.getByRole("button", { name: "Desactivar" }).click();
  await expect(itemTrab).toContainText("Inactivo");
  await itemTrab.getByRole("button", { name: "Reactivar" }).click();
  await expect(itemTrab).toContainText("Activo");

  await page.getByRole("button", { name: "Asistente IA", exact: true }).click();
  await expect(page.getByText("Proyección de caja a 30 días:")).toBeVisible();
  await page.getByLabel("Consulta administrativa o solicitud de borrador").fill("Genera un borrador de circular");
  await page.getByRole("button", { name: "Consultar asistente" }).click();
  await expect(page.getByText("Informativo operativo y financiero")).toBeVisible();

  await page.getByRole("button", { name: "Indexar conocimiento" }).click();
  await expect(page.getByText(/Base indexada:/)).toBeVisible();
  await page.getByLabel("Consulta administrativa o solicitud de borrador").fill("¿Cuántas unidades tiene el edificio?");
  await page.getByRole("button", { name: "Preguntar con memoria" }).click();
  await expect(page.getByText(/Modo:/)).toBeVisible();
});

test("libro de portería, encuestas y mi perfil contra backend real", async ({ page, browser }) => {
  // 1. Conserje registra ingreso de delivery y marca salida
  await entrar(page, "conserje@e2e.cl");
  await page.getByRole("button", { name: "Conserjería", exact: true }).click();
  await expect(page.getByRole("heading", { name: /Libro de portería/ })).toBeVisible();
  await page.getByLabel("Nombre completo").fill("Repartidor E2E");
  await page.getByLabel("Empresa / reparto").fill("Chilexpress");
  await page.getByRole("button", { name: "Registrar ingreso" }).click();
  await expect(page.getByText("Repartidor E2E")).toBeVisible();
  await page.getByRole("button", { name: "Marcar salida" }).first().click();
  await expect(page.getByText("Salida registrada.")).toBeVisible();

  // 2. Admin crea encuesta; residente responde y actualiza su perfil
  const adminCtx = await browser.newContext();
  const resCtx = await browser.newContext();
  const adminPage = await adminCtx.newPage();
  const resPage = await resCtx.newPage();
  try {
    await entrar(adminPage);
    await adminPage.getByRole("button", { name: "Gestión comunitaria", exact: true }).click();
    await adminPage.getByRole("button", { name: "Encuestas", exact: true }).click();
    await adminPage.getByLabel("Título de encuesta").fill("Encuesta limpieza E2E");
    await adminPage.getByLabel("Pregunta a la comunidad").fill("¿Cómo evalúa la limpieza de los pasillos?");
    await adminPage.getByRole("button", { name: "Publicar encuesta" }).click();
    await expect(adminPage.getByText("Encuesta limpieza E2E")).toBeVisible();

    await entrar(resPage, "residente@e2e.cl");
    await resPage.getByRole("button", { name: "Encuestas", exact: true }).click();
    await expect(resPage.getByText("Encuesta limpieza E2E")).toBeVisible();
    await resPage.getByRole("button", { name: "Enviar respuesta" }).click();
    await expect(resPage.getByText("1 respuesta(s)")).toBeVisible();

    const itemEnc = adminPage.locator("li", { hasText: "Encuesta limpieza E2E" });
    await itemEnc.getByRole("button", { name: "Cerrar encuesta" }).click();
    await expect(itemEnc).toContainText("Cerrada");
    await itemEnc.getByRole("button", { name: "Reabrir encuesta" }).click();
    await expect(itemEnc).toContainText("Abierta");

    await resPage.getByLabel("Teléfono de contacto").fill("+56 9 7777 6666");
    await resPage.getByRole("button", { name: "Guardar datos de perfil" }).click();
    await expect(resPage.getByText("Datos de contacto actualizados.")).toBeVisible();
  } finally {
    await adminCtx.close();
    await resCtx.close();
  }
});

test("diagnóstico de sistema, privacidad y visitas recurrentes contra backend real", async ({ page, browser }) => {
  await entrar(page);
  await page.getByRole("button", { name: "Administración", exact: true }).click();
  await page.getByRole("button", { name: "Sistema", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Diagnóstico operativo del edificio" })).toBeVisible();
  await expect(page.getByText(/Base de datos:/)).toBeVisible();

  await page.getByRole("button", { name: "Residentes", exact: true }).click();
  await expect(page.getByRole("button", { name: "Exportar datos" }).first()).toBeVisible();

  const resCtx = await browser.newContext();
  const resPage = await resCtx.newPage();
  try {
    await entrar(resPage, "residente@e2e.cl");
    await expect(resPage.getByRole("heading", { name: "Visitas recurrentes" })).toBeVisible();
    await resPage.getByLabel("Nombre persona recurrente").fill("Kinesiólogo E2E");
    await resPage.getByLabel("Patente (opcional)").fill("GGHH12");
    await resPage.getByRole("button", { name: "Autorizar visita recurrente" }).click();
    await expect(resPage.getByText("Kinesiólogo E2E")).toBeVisible();
    await resPage.getByRole("button", { name: "Revocar" }).first().click();
    await expect(resPage.getByText("Autorización recurrente revocada.")).toBeVisible();
  } finally {
    await resCtx.close();
  }
});

test("multas, fondo de reserva y control de reseteo MFA contra backend real", async ({ page }) => {
  await entrar(page);
  await page.getByRole("button", { name: "Finanzas", exact: true }).click();
  await page.getByRole("tab", { name: "Multas y Fondo" }).click();

  await page.getByLabel("Departamento multado").selectOption({ label: "101" });
  await page.getByLabel("Monto multa (CLP)").fill("15000");
  await page.getByLabel("Motivo de multa").fill("Ruidos molestos E2E");
  await page.getByRole("button", { name: "Aplicar multa" }).click();
  await expect(page.getByText(/Multa aplicada/)).toBeVisible();

  await page.getByLabel("Monto fondo (CLP)").fill("50000");
  await page.getByLabel("Concepto fondo").fill("Aporte extraordinario E2E");
  await page.getByRole("button", { name: "Registrar en fondo" }).click();
  await expect(page.getByText("Movimiento del fondo de reserva registrado.")).toBeVisible();

  await page.getByRole("button", { name: "Administración", exact: true }).click();
  await expect(page.getByRole("button", { name: "Resetear MFA" }).first()).toBeVisible();
});

test("conserjería (filtro portería y bloqueos de espacio) y controles de reservas contra backend real", async ({ page }) => {
  await entrar(page);
  await page.getByRole("button", { name: "Conserjería", exact: true }).click();
  await expect(page.getByRole("heading", { name: /Libro de portería/ })).toBeVisible();
  await page.getByLabel("Filtrar ingresos por tipo").selectOption("delivery");

  await page.getByRole("button", { name: "Bloqueos" }).first().click();
  await page.getByLabel("Inicio bloqueo").fill("2031-04-01T10:00");
  await page.getByLabel("Fin bloqueo").fill("2031-04-01T12:00");
  await page.getByLabel("Motivo bloqueo").fill("Mantención E2E");
  await page.getByRole("button", { name: "Bloquear horario" }).click();
  await expect(page.getByText("Bloqueo por mantención registrado.")).toBeVisible();
  await page.getByRole("button", { name: "Eliminar bloqueo" }).first().click();
  await expect(page.getByText("Bloqueo eliminado.")).toBeVisible();

  await page.getByRole("button", { name: "Reservas", exact: true }).click();
  await expect(page.getByRole("button", { name: "Garantía" }).first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Penalizar" }).first()).toBeVisible();
  await page.getByRole("button", { name: "Garantía" }).first().click();
  await expect(page.getByRole("button", { name: "Retener" })).toBeVisible();
});

test("libro contable, convenios, compromisos de asamblea, auditoría y comparador de medidores contra backend real", async ({ page }) => {
  await entrar(page);
  await page.getByRole("button", { name: "Gestión comunitaria", exact: true }).click();

  // 1. Contabilidad: egreso pendiente -> Aprobar -> Marcar pagado + Convenio de pago
  await page.getByRole("button", { name: "Contabilidad", exact: true }).click();
  await page.getByLabel("Concepto", { exact: true }).fill("Reparación bomba E2E");
  await page.getByLabel("Monto (CLP)", { exact: true }).fill("85000");
  await page.getByRole("combobox", { name: "Estado", exact: true }).selectOption("pendiente");
  await page.getByRole("button", { name: "Registrar en libro contable" }).click();
  await expect(page.getByText(/Reparación bomba E2E/)).toBeVisible();

  await page.getByRole("button", { name: "Aprobar" }).first().click();
  await expect(page.getByText("Movimiento aprobado.")).toBeVisible();
  await page.getByRole("button", { name: "Marcar pagado" }).first().click();
  await expect(page.getByText("Movimiento marcado como pagado.")).toBeVisible();

  await page.getByRole("combobox", { name: "Departamento", exact: true }).selectOption({ index: 1 });
  await page.getByLabel("Monto total (CLP)", { exact: true }).fill("120000");
  await page.getByRole("button", { name: "Registrar convenio" }).click();
  await expect(page.getByText("Cambios guardados.")).toBeVisible();
  const itemConv = page.locator("li", { hasText: "$120.000" }).first();
  await expect(itemConv).toContainText("0/6 cuota(s)");
  await itemConv.getByRole("button", { name: "Registrar cuota" }).click();
  await expect(page.getByRole("status")).toContainText("Cuota registrada en el convenio.");
  await expect(itemConv).toContainText("1/6 cuota(s)");

  // 2. Asambleas: crear borrador -> abrir detalle -> agregar compromiso -> marcar cumplido
  await page.getByRole("button", { name: "Asambleas", exact: true }).click();
  await page.getByLabel("Título de asamblea").fill("Asamblea E2E Compromisos");
  await page.getByLabel("Agenda").fill("Revisión de acuerdos vecinales");
  await page.getByLabel("Fecha de asamblea").fill("2031-05-15T19:00");
  await page.getByRole("button", { name: "Crear borrador de asamblea" }).click();
  await expect(page.getByRole("button", { name: "Asamblea E2E Compromisos", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Asamblea E2E Compromisos", exact: true }).click();
  await page.getByLabel("Nuevo compromiso").fill("Cotizar portón norte E2E");
  await page.getByRole("button", { name: "Agregar compromiso" }).click();
  await expect(page.getByText("Cotizar portón norte E2E")).toBeVisible();
  await page.getByRole("button", { name: "Marcar cumplido" }).first().click();
  await expect(page.getByText("Compromiso marcado como cumplido.")).toBeVisible();

  // 3. Resumen: seguridad y auditoría bajo demanda
  await page.getByRole("button", { name: "Resumen", exact: true }).click();
  await page.getByRole("button", { name: "Revisar anomalías de acceso" }).click();
  await expect(page.getByText("Anomalías revisadas.")).toBeVisible();
  await page.getByRole("button", { name: "Ver auditoría reciente" }).click();
  await expect(page.getByText("Auditoría cargada.")).toBeVisible();

  // 4. Finanzas -> Medidores -> Comparador de consumos
  await page.getByRole("button", { name: "Finanzas", exact: true }).click();
  await page.getByRole("tab", { name: "Medidores" }).click();
  await page.getByRole("button", { name: "Comparar", exact: true }).click();
  await expect(page.getByText(/Sin lecturas registradas|Variación/)).toBeVisible();
});

test("RBAC conserje, persistencia tema oscuro y cancelación TBK_TOKEN en retorno pasarela", async ({ page }) => {
  await entrar(page, "conserje@e2e.cl");
  await expect(page.getByRole("grid")).toBeVisible();
  await expect(page.getByRole("button", { name: /con deuda vencida/i })).toHaveCount(0);

  await page.getByRole("gridcell").first().click();
  await expect(page.getByRole("button", { name: /Ver Portal como este Propietario/i })).toHaveCount(0);

  await page.getByRole("button", { name: /Modo oscuro/i }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");

  await page.goto("/mi-depto?TBK_TOKEN=cancelado");
  await expect(page.getByText(/El pago fue cancelado o expiró en Webpay/i)).toBeVisible();
});

test("c4 conserje oculta datos financieros/ordenes y admin registra tag EPC-96", async ({ page }) => {
  await entrar(page, "conserje@e2e.cl");
  await page.getByRole("gridcell").first().click();
  await expect(page.getByText(/Código de pago/i)).toHaveCount(0);
  await expect(page.getByText(/^Al día$/)).toHaveCount(0);

  await page.getByRole("button", { name: /Modo oscuro/i }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.getByRole("button", { name: "Gestión comunitaria", exact: true }).click();
  await expect(page.getByRole("button", { name: "Resumen", exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Incidencias", exact: true })).toBeVisible();
  await page.getByLabel("Título de incidencia").fill("Revisión E2E C4");
  await page.getByLabel("Descripción", { exact: true }).fill("Verificación de permisos de conserjería.");
  await page.getByRole("button", { name: "Enviar incidencia" }).click();
  await page.getByRole("button", { name: "Revisión E2E C4", exact: true }).click();
  await expect(page.getByRole("button", { name: "Guardar seguimiento" })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Orden de trabajo" })).toHaveCount(0);

  await page.getByRole("button", { name: "Salir", exact: true }).click();
  await entrar(page, "admin@e2e.cl");
  await page.getByRole("button", { name: "Administración", exact: true }).click();
  await page.getByRole("button", { name: "Tags RFID", exact: true }).click();
  await page.getByLabel("Departamento", { exact: true }).selectOption({ index: 1 });
  await page.getByLabel("UID del tag", { exact: true }).fill("E2801170000000000000C401");
  await page.getByRole("button", { name: "Registrar tag", exact: true }).click();
  await expect(page.getByText("Tag registrado.")).toBeVisible();
});

test("proveedores, mantenimiento preventivo, orden de trabajo completa y automatizaciones contra backend real", async ({ page }) => {
  await entrar(page);
  await page.getByRole("button", { name: "Gestión comunitaria", exact: true }).click();

  // 1. Proveedor y plan de mantenimiento preventivo
  await page.getByRole("button", { name: "Proveedores y mantenimiento", exact: true }).click();
  await page.getByLabel("Nombre del proveedor").fill("Mantenciones Norte E2E");
  await page.getByLabel("RUT del proveedor").fill("76.543.210-3");
  await page.getByLabel("Contacto").fill("contacto@norte.cl");
  await page.getByLabel("Servicios").fill("Bombas y calderas");
  await page.getByRole("button", { name: "Registrar proveedor" }).click();
  await expect(page.locator("li", { hasText: "Mantenciones Norte E2E" })).toBeVisible();

  await page.getByLabel("Tarea de mantenimiento").fill("Revisión bomba agua E2E");
  await page.getByLabel("Responsable del mantenimiento").selectOption({ index: 1 });
  await page.getByLabel("Intervalo en días").fill("30");
  await page.getByLabel("Próxima revisión").fill("2031-06-15");
  await page.getByRole("button", { name: "Programar mantenimiento" }).click();
  const itemPlan = page.locator("li", { hasText: "Revisión bomba agua E2E" });
  await expect(itemPlan).toBeVisible();
  await itemPlan.getByRole("button", { name: "Pausar" }).click();
  await expect(itemPlan).toContainText("Pausado");
  await itemPlan.getByRole("button", { name: "Activar" }).click();
  await expect(itemPlan).toContainText("Activo");

  // 2. Incidencia -> Orden de trabajo -> Aprobada -> En progreso -> Terminada con evaluación
  await page.getByRole("button", { name: "Incidencias", exact: true }).click();
  await page.getByLabel("Título de incidencia").fill("Bomba con ruido E2E");
  await page.getByLabel("Descripción", { exact: true }).fill("Vibración en sala de bombas.");
  await page.getByLabel("Prioridad").selectOption("alta");
  await page.getByRole("button", { name: "Enviar incidencia" }).click();
  await page.getByRole("button", { name: "Bomba con ruido E2E", exact: true }).click();

  await page.getByRole("combobox", { name: "Proveedor", exact: true }).selectOption({ label: "Mantenciones Norte E2E" });
  await page.getByLabel("Trabajo a realizar").fill("Cambio de rodamientos E2E");
  await page.getByLabel("Presupuesto (CLP)").fill("120000");
  await page.getByRole("button", { name: "Crear orden de trabajo" }).click();
  await expect(page.getByRole("heading", { name: /Orden #\d+ · pendiente/ })).toBeVisible();

  await page.getByLabel("Acción sobre el trabajo").selectOption("aprobada");
  await page.getByRole("button", { name: "Confirmar cambio de orden" }).click();
  await expect(page.getByRole("heading", { name: /Orden #\d+ · aprobada/ })).toBeVisible();

  await page.getByLabel("Acción sobre el trabajo").selectOption("en_progreso");
  await page.getByRole("button", { name: "Confirmar cambio de orden" }).click();
  await expect(page.getByRole("heading", { name: /Orden #\d+ · en_progreso/ })).toBeVisible();

  await page.getByLabel("Evaluación (1 a 5)").fill("5");
  await page.getByRole("button", { name: "Confirmar cambio de orden" }).click();
  await expect(page.getByRole("heading", { name: /Orden #\d+ · terminada/ })).toBeVisible();

  await page.getByRole("button", { name: "Proveedores y mantenimiento", exact: true }).click();
  const itemProv = page.locator("li", { hasText: "Mantenciones Norte E2E" });
  await expect(itemProv).toContainText("1/1 órdenes terminadas");
  await expect(itemProv).toContainText("Eval: 5/5");

  // 3. Automatizaciones
  await page.getByRole("button", { name: "Automatizaciones", exact: true }).click();
  await page.getByRole("button", { name: "Guardar automatizaciones" }).click();
  await expect(page.getByRole("status")).toContainText("Cambios guardados");
  await page.getByRole("button", { name: "Ejecutar revisión ahora" }).click();
  await expect(page.getByRole("status")).toContainText("Reglas revisadas");
});

test("exportación CSV, presupuesto por rubro y registros de comunidad contra backend real", async ({ page }) => {
  await entrar(page);
  await page.getByRole("button", { name: "Gestión comunitaria", exact: true }).click();

  const [dlCsv] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Exportar movimientos CSV" }).click(),
  ]);
  const csvTxt = fs.readFileSync(await dlCsv.path(), "utf8");
  expect(csvTxt).toContain("tipo,id,unidad_id,fecha_periodo");

  await page.getByRole("button", { name: "Contabilidad", exact: true }).click();
  await page.getByLabel("Período (AAAA-MM)").fill("2031-07");
  await page.getByLabel("Rubro").fill("aseo");
  await page.getByLabel("Presupuesto (CLP)").fill("350000");
  await page.getByRole("button", { name: "Guardar presupuesto" }).click();
  await expect(page.locator("li", { hasText: "2031-07 · aseo" })).toBeVisible();

  await page.getByRole("button", { name: "Personal y comunidad", exact: true }).click();
  await page.getByLabel("Categoría").selectOption("comite");
  await page.getByLabel("Nombre o descripción").fill("Presidencia Comité E2E");
  await page.getByLabel("RUT (opcional)").fill("12.345.678-5");
  await page.getByLabel("Contacto / Detalle").fill("Depto 101");
  await page.getByRole("button", { name: "Guardar registro" }).click();
  await expect(page.getByText("Presidencia Comité E2E")).toBeVisible();
});

test("reglamentos, calendario, asistencia, padrón, cotizaciones, adjuntos, memoria IA y forense contra backend real", async ({ page }) => {
  await entrar(page);
  await page.getByRole("button", { name: "Gestión comunitaria", exact: true }).click();

  // 1. Reglamentos y calendario
  await page.getByRole("button", { name: "Reglamentos", exact: true }).click();
  await page.getByLabel("Título del reglamento").fill("Reglamento Convivencia E2E");
  await page.getByLabel("Versión", { exact: true }).fill("1.2");
  await page.getByLabel("Contenido normativo").fill("Horario de silencio desde las 22:00 horas.");
  await page.getByRole("button", { name: "Publicar reglamento" }).click();
  await expect(page.getByText("Reglamento Convivencia E2E")).toBeVisible();
  await page.getByRole("button", { name: "Marcar derogado" }).first().click();
  await expect(page.getByText("Derogado").first()).toBeVisible();

  await page.getByRole("button", { name: "Calendario", exact: true }).click();
  await expect(page.getByRole("heading", { name: /Calendario comunitario/ })).toBeVisible();

  // 2. Incidencia + adjunto PNG
  await page.getByRole("button", { name: "Incidencias", exact: true }).click();
  await page.getByLabel("Título de incidencia").fill("Portón secundario E2E");
  await page.getByLabel("Descripción", { exact: true }).fill("Sensor requiere inspección y evidencia.");
  await page.getByRole("button", { name: "Enviar incidencia" }).click();
  await page.getByRole("button", { name: "Portón secundario E2E", exact: true }).click();
  const png1x1 = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII=", "base64");
  await page.getByLabel(/Subir archivo/).setInputFiles({ name: "evidencia.png", mimeType: "image/png", buffer: png1x1 });
  await page.getByRole("button", { name: "Subir adjunto" }).click();
  await expect(page.getByText(/evidencia\.png/)).toBeVisible();

  // 3. Cotizaciones en proveedores
  await page.getByRole("button", { name: "Proveedores y mantenimiento", exact: true }).click();
  await page.getByRole("combobox", { name: "Incidencia", exact: true }).selectOption({ index: 1 });
  await page.getByRole("combobox", { name: "Proveedor cotizante", exact: true }).selectOption({ index: 1 });
  await page.getByLabel("Monto cotizado (CLP)").fill("95000");
  await page.getByRole("button", { name: "Registrar cotización" }).click();
  await expect(page.getByText("$95.000")).toBeVisible();
  await page.getByRole("button", { name: "Seleccionar", exact: true }).first().click();
  await expect(page.getByText("seleccionada").first()).toBeVisible();

  // 4. Asistencia de personal y padrón formal
  await page.getByRole("button", { name: "Personal y comunidad", exact: true }).click();
  await page.getByLabel("Nombre completo", { exact: true }).fill("Trabajador E2E");
  await page.getByLabel("RUT", { exact: true }).fill("12.345.678-5");
  await page.getByRole("button", { name: "Registrar trabajador" }).click();
  await page.getByRole("combobox", { name: "Trabajador", exact: true }).selectOption({ index: 1 });
  await page.getByLabel("Entrada", { exact: true }).fill("08:00");
  await page.getByLabel("Salida", { exact: true }).fill("17:00");
  await page.getByRole("button", { name: "Registrar asistencia" }).click();
  await expect(page.getByText(/08:00-17:00/)).toBeVisible();
  await page.getByRole("button", { name: "Cargar padrón formal" }).click();
  await expect(page.getByText(/Copropietarios activos:/)).toBeVisible();

  // 5. Memoria y auditoría IA
  await page.getByRole("button", { name: "Asistente IA", exact: true }).click();
  await page.getByLabel("Tema clave").fill("criterio_e2e");
  await page.getByLabel("Resumen verificado").fill("Fondo de reserva acordado en 5 por ciento.");
  await page.getByRole("button", { name: "Guardar en memoria IA" }).click();
  await expect(page.getByText("criterio_e2e")).toBeVisible();
  await page.getByRole("button", { name: "Ver auditoría IA" }).click();
  await expect(page.getByRole("status")).toContainText("Auditoría IA cargada");

  // 6. Forense y resumen de eventos en Resumen
  await page.getByRole("button", { name: "Resumen", exact: true }).click();
  await page.getByRole("button", { name: "Consultar forense" }).click();
  await expect(page.getByRole("status")).toContainText("Historial forense cargado");
  await page.getByRole("button", { name: "Resumen de eventos" }).click();
  await expect(page.getByText(/Eventos recientes analizados:/)).toBeVisible();

  // 7. Estadísticas de espacios comunes en Conserjería
  await page.getByRole("button", { name: "Conserjería", exact: true }).click();
  await page.getByRole("button", { name: "Ver estadísticas de uso" }).click();
  await expect(page.getByText(/Recaudación est\.:/).first()).toBeVisible();
});

test("administración: descarga plantilla CSV, simula e importa nómina real", async ({ page }) => {
  await entrar(page);
  await page.getByRole("button", { name: "Administración", exact: true }).click();
  await page.getByRole("button", { name: "Importar CSV", exact: true }).click();

  const [dlPlantilla] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Descargar plantilla CSV" }).click(),
  ]);
  const plantillaTxt = fs.readFileSync(await dlPlantilla.path(), "utf-8");
  expect(plantillaTxt).toContain("numero;coeficiente");

  const csvNomina = Buffer.from(
    "numero;coeficiente;estacionamientos;codigo_cobro;nombre;rut;email;telefono;depto\n"
    + "101;;;;Lucía Campos;88.888.888-8;lucia.campos.e2e@ejemplo.cl;+56988888888;101\n",
    "utf-8",
  );
  await page.getByLabel("Archivo CSV de nómina").setInputFiles({
    name: "nomina_e2e.csv",
    mimeType: "text/csv",
    buffer: csvNomina,
  });

  await page.getByRole("button", { name: "Simular importación" }).click();
  await expect(page.getByText("Simulación completada (no se guardaron cambios).")).toBeVisible();
  await expect(page.getByText(/Residentes creados:\s*1/)).toBeVisible();

  await page.getByRole("button", { name: "Importar nómina" }).click();
  await expect(page.getByText("Nómina importada correctamente.")).toBeVisible();

  await page.getByRole("button", { name: "Residentes", exact: true }).click();
  await expect(page.getByRole("cell", { name: "Lucía Campos", exact: true })).toBeVisible();
});

test("hardware muestra Próximamente · Fase 2 y centro outbox funciona", async ({ page }) => {
  await entrar(page);

  await page.getByRole("button", { name: "Portón", exact: true }).click();
  await expect(page.getByText("Próximamente · Fase 2")).toBeVisible();

  await page.getByRole("button", { name: "Administración", exact: true }).click();
  await page.getByRole("button", { name: "Tags RFID", exact: true }).click();
  await expect(page.getByText("Próximamente · Fase 2")).toBeVisible();

  await page.getByRole("button", { name: "Gestión comunitaria", exact: true }).click();
  await page.getByRole("button", { name: "Automatizaciones", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Centro de comunicaciones y entregas (Outbox)" })).toBeVisible();

  await page.getByRole("button", { name: "Enviar correo de prueba" }).click();
  await expect(page.getByText(/Prueba de correo|Correo de prueba enviado/)).toBeVisible();

  await page.getByRole("button", { name: "Finanzas", exact: true }).click();
  await page.getByRole("tab", { name: "Circular", exact: true }).click();
  await expect(page.getByText(/residente\(s\) activos con correo registrado/)).toBeVisible();
  await page.getByLabel("Asunto", { exact: true }).fill("Aviso E2E de mantención");
  await page.getByLabel("Mensaje", { exact: true }).fill("Estimados vecinos, revisaremos el ascensor el viernes.");
  await expect(page.getByRole("complementary", { name: "Vista previa del correo" })).toContainText("Aviso E2E de mantención");
});


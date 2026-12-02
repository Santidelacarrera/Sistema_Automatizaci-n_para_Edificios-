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
  await expect(page.getByText("Luis Conserje E2E")).toBeVisible();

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
  await expect(page.getByText(/cuota\(s\)/).first()).toBeVisible();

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

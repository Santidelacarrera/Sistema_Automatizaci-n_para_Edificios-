const { test, expect } = require("@playwright/test");
test.skip(!process.env.E2E_PASSWORD, "Requiere scripts/e2e_local.py");

async function entrar(page, email) {
  await page.goto("/");
  await page.getByLabel("Edificio", { exact: true }).fill(process.env.E2E_EDIFICIO);
  await page.getByLabel("Correo", { exact: true }).fill(email);
  await page.getByLabel("Contraseña", { exact: true }).fill(process.env.E2E_PASSWORD);
  await page.getByRole("button", { name: "Entrar", exact: true }).click();
}

test("cliente, plan, contrato y soporte entre administrador y operador SaaS", async ({ page, browser }) => {
  await entrar(page, "saas@e2e.cl");
  await page.getByRole("button", { name: "Administración SaaS", exact: true }).click();
  await page.getByLabel("Nombre del cliente").fill("Comunidad contrato E2E");
  await page.getByLabel("RUT del cliente").fill("12345678-5");
  await page.getByLabel("Correo de contacto").fill("contacto@example.cl");
  await page.getByRole("button", { name: "Registrar cliente", exact: true }).click();
  await expect(page.getByRole("listitem").filter({ hasText: "Comunidad contrato E2E" })).toBeVisible();
  await page.getByLabel("Nombre del plan").fill("Plan E2E");
  await page.getByLabel("Precio mensual (CLP)").fill("25000");
  await page.getByLabel("Máximo de unidades").fill("6");
  await page.getByLabel("Máximo de residentes").fill("10");
  await page.getByLabel("Máximo de dispositivos").fill("2");
  await page.getByRole("button", { name: "Crear plan", exact: true }).click();
  await expect(page.getByRole("listitem").filter({ hasText: "Plan E2E" })).toBeVisible();
  await page.getByRole("button", { name: "Suscripciones", exact: true }).click();
  await page.getByLabel("Edificio del contrato").selectOption(process.env.E2E_EDIFICIO);
  await page.getByLabel("Cliente del contrato").selectOption({ label: "Comunidad contrato E2E" });
  await page.getByLabel("Plan contratado").selectOption({ label: "Plan E2E" });
  await page.getByLabel("Estado del contrato").selectOption("activa");
  const hasta = new Date(Date.now() + 45 * 86400000).toISOString().slice(0, 10);
  await page.getByLabel("Vigente hasta").fill(hasta);
  await page.getByLabel("Motivo del contrato").fill("Contrato autorizado para prueba de flujo");
  await page.getByRole("button", { name: "Guardar contrato" }).click();
  await expect(page.getByRole("listitem").filter({ hasText: process.env.E2E_EDIFICIO })).toContainText("Plan E2E");
  const ctx = await browser.newContext(); const admin = await ctx.newPage();
  try {
    await entrar(admin, "admin@e2e.cl");
    await admin.getByRole("button", { name: "Gestión comunitaria", exact: true }).click();
    await admin.getByRole("button", { name: "Mi suscripción", exact: true }).click();
    await expect(admin.getByText(/Plan E2E · activa/)).toBeVisible();
    await admin.getByRole("button", { name: "Soporte", exact: true }).click();
    await admin.getByLabel("Asunto de soporte").fill("Solicitud E2E de ampliación");
    await admin.getByLabel("Descripción de la solicitud").fill("Necesitamos ampliar las unidades del plan.");
    await admin.getByRole("button", { name: "Enviar solicitud", exact: true }).click();
    await expect(admin.getByRole("button", { name: "Solicitud E2E de ampliación", exact: true })).toBeVisible();
    // Recargar datos del operador para recibir el ticket creado en la otra sesión.
    await page.reload();
    await page.getByRole("button", { name: "Administración SaaS", exact: true }).click();
    await page.getByRole("button", { name: "Soporte", exact: true }).click();
    await page.getByRole("button", { name: "Solicitud E2E de ampliación", exact: true }).click();
    await page.getByLabel("Respuesta de soporte").fill("Solicitud recibida, revisaremos la ampliación.");
    await page.getByLabel("Estado de atención").selectOption("en_progreso");
    await page.getByRole("button", { name: "Enviar respuesta", exact: true }).click();
    await expect(page.getByRole("listitem").filter({ hasText: "Solicitud recibida" })).toBeVisible();
    await admin.getByRole("button", { name: "Solicitud E2E de ampliación", exact: true }).click();
    await expect(admin.getByText("Solicitud recibida, revisaremos la ampliación.")).toBeVisible();
  } finally { await ctx.close(); }
});

test("organizaciones, onboarding atómico y cobros SaaS contra backend real", async ({ page }) => {
  await entrar(page, "saas@e2e.cl");
  await page.getByRole("button", { name: "Administración SaaS", exact: true }).click();
  await expect(page.getByRole("button", { name: "Organizaciones", exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Organizaciones", exact: true }).click();
  await page.getByLabel("Nombre", { exact: true }).fill("Administradora Centro E2E");
  await page.getByLabel("Slug", { exact: true }).fill("admin-centro-e2e");
  await page.getByRole("button", { name: "Crear organización", exact: true }).click();
  await expect(page.getByText("admin-centro-e2e")).toBeVisible();

  await page.getByRole("combobox", { name: "Organización", exact: true }).selectOption({ label: "Administradora Centro E2E" });
  await page.getByLabel("Correo", { exact: true }).fill("admin@e2e.cl");
  await page.getByRole("button", { name: "Agregar miembro", exact: true }).click();
  await expect(page.getByText(/1 miembro\(s\)/)).toBeVisible();

  await page.getByRole("button", { name: "Onboarding", exact: true }).click();
  await page.getByLabel("Identificador de edificio", { exact: true }).fill("torre_e2e");
  await page.getByLabel("Nombre del edificio", { exact: true }).fill("Torre Norte E2E");
  await page.getByLabel("RUT administrador (opcional)", { exact: true }).fill("11.111.111-1");
  await page.getByLabel("Correo administrador", { exact: true }).fill("admin.torre@e2e.cl");
  await page.getByLabel("Unidades iniciales (separadas por coma)", { exact: true }).fill("101, 102");
  await page.getByRole("button", { name: "Crear edificio y administrador", exact: true }).click();
  await expect(page.getByText(/Edificio torre_e2e creado \(2 unidades\)/)).toBeVisible();

  await page.getByRole("button", { name: "Cobros SaaS", exact: true }).click();
  const hoy = new Date();
  const periodo = `${hoy.getFullYear()}-${String(hoy.getMonth() + 1).padStart(2, "0")}`;
  const venc = new Date(Date.now() + 15 * 86400000).toISOString().slice(0, 10);
  await page.getByRole("combobox", { name: "Edificio a cobrar", exact: true }).selectOption(process.env.E2E_EDIFICIO);
  await page.getByLabel("Período del cobro", { exact: true }).fill(periodo);
  await page.getByLabel("Vencimiento del cobro", { exact: true }).fill(venc);
  await page.getByRole("button", { name: "Emitir cuota interna", exact: true }).click();
  await expect(page.getByText(new RegExp(`${process.env.E2E_EDIFICIO} · ${periodo}`))).toBeVisible();

  await page.getByText("Registrar pago o anulación").first().click();
  await page.getByLabel("Referencia de verificación").first().fill("TRANSF-SAAS-001");
  await page.getByLabel("Motivo de resolución").first().fill("Pago verificado en cartola SaaS E2E");
  await page.getByRole("button", { name: "Confirmar resolución" }).first().click();
  await expect(page.getByText(/pagado · TRANSF-SAAS-001/)).toBeVisible();
});

test("superadmin gestiona edificios (alta, suspensión, reactivación) y consulta errores SaaS", async ({ page }) => {
  await entrar(page, "saas@e2e.cl");
  await page.getByRole("button", { name: "Edificios", exact: true }).click();
  await page.getByLabel("Identificador", { exact: true }).fill("edificio_e2e_c");
  await page.getByLabel("Nombre del edificio", { exact: true }).fill("Edificio C E2E");
  await page.getByLabel("Cupos de visitas", { exact: true }).fill("8");
  await page.getByRole("button", { name: "Crear edificio", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("Edificio creado");

  const fila = page.getByRole("row", { name: /Edificio C E2E/ });
  await expect(fila).toContainText("Activo");
  await fila.getByRole("button", { name: "Suspender" }).click();
  await page.getByRole("button", { name: "Confirmar suspensión" }).click();
  await expect(fila).toContainText("Suspendido");
  await fila.getByRole("button", { name: "Activar" }).click();
  await expect(fila).toContainText("Activo");

  await page.getByRole("button", { name: "Administración SaaS", exact: true }).click();
  await page.getByRole("button", { name: "Errores", exact: true }).click();
  await page.getByRole("button", { name: "Actualizar", exact: true }).click();
  await expect(page.getByText(/Sin errores registrados\.|GET|POST/)).toBeVisible();
});

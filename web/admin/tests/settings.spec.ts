import { expect, test, type Page } from "@playwright/test";

async function openSettings(page: Page, role = "owner") {
  const writes: unknown[] = [];
  const settings = {
    enabled: true,
    version: 1,
    auto_training: true,
    threshold: 100,
    interval_days: 7,
    telegram_enabled: true,
    mini_enabled: true,
    max_enabled: false,
    telegram_available: true,
    max_available: false,
  };
  await page.route(
    (url) => url.pathname.startsWith("/api/"),
    async (route) => {
      const request = route.request();
      const path = new URL(request.url()).pathname;
      const user = {
        id: "settings-admin",
        name: "@demo",
        csrf_token: "settings-token",
        auth_method: "telegram",
        role,
      };
      if (path === "/api/auth/me") return route.fulfill({ json: { user } });
      if (path === "/api/auth/config") return route.fulfill({ json: { access_key_enabled: true } });
      if (path === "/api/dashboard")
        return route.fulfill({
          json: {
            stats: { groups: 0, lessons: 0, users: 0, subscriptions: 0, universities: 2, success_rate: 100 },
            operations: { status: "healthy", database: true, sources_total: 0, sources_healthy: 0 },
            sources: [],
            recent_logs: [],
            trend: [],
          },
        });
      if (path === "/api/universities")
        return route.fulfill({
          json: {
            items: [
              { id: "a", name: "ИГЭУ", full_name: "Энергетический университет" },
              { id: "b", name: "ИВГПУ", full_name: "Политехнический университет" },
            ],
          },
        });
      if (path === "/api/ai/overview")
        return route.fulfill({
          json: {
            configured: true,
            loaded_version: "a".repeat(64),
            rights: { stats: true, dictionary: true, examples: true },
            settings: [settings],
            runs: [],
            examples: [],
            dictionary: [],
            admins: role === "owner" ? [] : undefined,
          },
        });
      if (path === "/api/ai/manage") {
        expect(role).toBe("owner");
        expect(request.method()).toBe("POST");
        expect(request.headers()["x-csrf-token"]).toBe("settings-token");
        const body = request.postDataJSON();
        expect(body.version).toBe(settings.version);
        writes.push(body);
        if (body.action === "toggle") {
          if (body.surface === "all") settings.enabled = body.enabled;
          else if (body.surface === "mini") settings.mini_enabled = body.enabled;
          else if (body.surface === "auto_training") settings.auto_training = body.enabled;
        } else if (body.action === "settings") {
          settings.interval_days = body.interval_days;
          settings.threshold = body.threshold;
        }
        settings.version++;
        return route.fulfill({ json: { ok: true } });
      }
      if (path === "/api/messengers") {
        expect(role).toBe("owner");
        return route.fulfill({
          json: {
            items: ["telegram", "max"].map((channel) => ({
              channel,
              enabled: channel === "telegram",
              all_universities: true,
              university_ids: [],
              version: 1,
            })),
            max_configured: true,
            webhook_url: "https://admin.example.test/api/max/webhook",
          },
        });
      }
      if (path.startsWith("/api/messengers/")) {
        expect(request.headers()["x-csrf-token"]).toBe("settings-token");
        const payload = request.postDataJSON();
        expect(request.method()).toBe("PUT");
        expect(path).toBe("/api/messengers/" + payload.channel);
        writes.push(payload);
        return route.fulfill({ json: { ...payload, version: 2 } });
      }
      return route.fulfill({ json: { items: [] } });
    },
  );
  await page.goto("/#/settings");
  return writes;
}

test("independent bot and university selection", async ({ page }) => {
  const writes = await openSettings(page);
  await page.getByRole("button", { name: /^MAX/ }).click();
  await page.getByRole("checkbox", { name: /Бот в MAX/ }).check();
  await page.getByRole("button", { name: "Выбрать вручную" }).click();
  const save = page.getByRole("button", { name: "Сохранить", exact: true });
  await expect(save).toBeDisabled();
  await page.getByRole("checkbox", { name: /ИВГПУ/ }).check();
  await page.getByRole("button", { name: /^Telegram/ }).click();
  await expect(page.getByRole("checkbox", { name: /ИГЭУ/ })).toBeChecked();
  await page.getByRole("button", { name: /^MAX/ }).click();
  await save.click();
  await expect(page.getByText("Настройки MAX сохранены")).toBeVisible();
  expect(writes).toEqual([
    { channel: "max", enabled: true, all_universities: false, university_ids: ["b"], version: 1 },
  ]);
});

test("combined navigation, RGB and visible modules persist for the current operator", async ({ page }) => {
  await openSettings(page, "operator");
  await expect(page.getByRole("button", { name: "Боты", exact: true })).toHaveCount(0);
  await page.getByRole("checkbox", { name: /Боковая панель/ }).check();
  await page.getByRole("checkbox", { name: "Логи", exact: true }).uncheck();
  await page.getByRole("spinbutton", { name: "R", exact: true }).fill("45");
  await page.reload();
  await expect(page.getByRole("spinbutton", { name: "R", exact: true })).toHaveValue("45");
  const top = page.getByRole("navigation", { name: "Верхняя навигация" });
  const rail = page.getByRole("navigation", { name: "Основная навигация" });
  await expect(rail.getByRole("button", { name: "Логи" })).toHaveCount(0);
  await expect(top.locator("[aria-current]")).toHaveText("Настройки");
  await rail.getByRole("button", { name: "Аудит" }).click();
  await expect(top.locator("[aria-current]")).toHaveText("Аудит");
  await expect(rail.locator("[aria-current]")).toHaveAttribute("aria-label", "Аудит");
  await page.setViewportSize({ width: 320, height: 680 });
  await expect(top.locator("[aria-current]")).toBeInViewport();
  await top.getByRole("button", { name: "Ещё" }).click();
  await top.getByRole("button", { name: "Настройки" }).click();
  await expect(top.locator("[aria-current]")).toHaveText("Настройки");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
});

test("compact sidebar follows section order, permissions and hidden modules", async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: 900 });
  await openSettings(page);
  await page.getByRole("button", { name: "Оформление", exact: true }).click();
  await page.getByRole("checkbox", { name: /Боковая панель/ }).check();
  const rail = page.getByRole("navigation", { name: "Основная навигация" });
  const sections = rail.getByRole("group");
  const names = async () =>
    sections.evaluateAll((groups) =>
      groups.map((group) => [
        group.getAttribute("aria-label"),
        ...Array.from(group.querySelectorAll("button"), (button) => button.getAttribute("aria-label")),
      ]),
    );
  await expect.poll(names).toEqual([
    ["Рабочая область", "Обзор", "Расписание", "Редактор"],
    ["Аудитория", "Пользователи", "Обращения", "Рассылки"],
    ["Система", "Источники", "Интеграции", "Логи", "Аудит", "Настройки"],
  ]);
  await page.setViewportSize({ width: 1100, height: 500 });
  await expect(rail.getByRole("button", { name: "Настройки" })).toBeInViewport({ ratio: 0.95 });
  for (const name of ["Пользователи", "Обращения", "Рассылки"]) {
    await page.getByRole("checkbox", { name, exact: true }).uncheck();
  }
  await expect(sections).toHaveCount(2);
  await expect(rail.getByRole("group", { name: "Аудитория" })).toHaveCount(0);
  await page
    .getByRole("navigation", { name: "Верхняя навигация" })
    .getByRole("button", { name: "Обзор" })
    .click();
  await expect(rail.locator("[aria-current]")).toHaveAttribute("aria-label", "Обзор");
  await expect(rail.locator("[aria-current]")).toBeInViewport({ ratio: 0.95 });
});

test("AI switches persist without saving the training draft", async ({ page }) => {
  const writes = await openSettings(page);
  await page.getByRole("button", { name: "Scheduler AI", exact: true }).click();
  const interval = page.getByRole("spinbutton", { name: "Интервал в днях" });
  await interval.fill("14");
  await page.getByRole("button", { name: "Выключить AI" }).click();
  await expect(page.getByRole("button", { name: "Включить AI" })).toBeVisible();
  expect(writes).toEqual([{ action: "toggle", surface: "all", enabled: false, version: 1 }]);
  await expect(interval).toHaveValue("14");
  const mini = page.getByRole("switch", { name: "AI в миниаппе" });
  await mini.click();
  await expect(mini).not.toBeChecked();
  const auto = page.getByRole("switch", { name: "Автообучение" });
  await auto.click();
  await expect(page.getByRole("status")).toContainText("Автообучение приостановлено");
  await expect(auto).not.toBeChecked();
  await expect(interval).toHaveValue("14");
  expect(writes[2]).toEqual({ action: "toggle", surface: "auto_training", enabled: false, version: 3 });
  await page.getByRole("button", { name: "Сохранить", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("Параметры обучения сохранены");
  expect(writes[3]).toEqual({
    action: "settings",
    interval_days: 14,
    threshold: 100,
    version: 4,
  });
  await page.reload();
  await page.getByRole("button", { name: "Включить AI" }).click();
  await expect(page.getByRole("button", { name: "Выключить AI" })).toBeVisible();
  await expect(interval).toHaveValue("14");
  await expect(mini).not.toBeChecked();
  await expect(auto).not.toBeChecked();
  await expect(page.getByRole("button", { name: "Запустить вручную" })).toBeEnabled();
  await auto.click();
  await expect(auto).toBeChecked();
  await expect(page.getByRole("button", { name: "Сохранить", exact: true })).toBeDisabled();
  await page.setViewportSize({ width: 320, height: 680 });
  const tabs = page.getByRole("navigation", { name: "Настройки Scheduler AI" });
  for (const name of ["Управление", "Версии", "Примеры", "Словари", "Доступ"]) {
    await tabs.getByRole("button", { name }).click();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
  }
});

test("viewing AI statistics does not grant management access", async ({ page }) => {
  await openSettings(page, "read_only");
  await page.getByRole("button", { name: "Scheduler AI", exact: true }).click();
  await expect(page.getByRole("switch", { name: "AI в Telegram" })).toBeDisabled();
  await expect(page.getByRole("switch", { name: "Автообучение" })).toBeDisabled();
  await expect(page.getByRole("button", { name: "Выключить AI" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Запустить вручную" })).toHaveCount(0);
});

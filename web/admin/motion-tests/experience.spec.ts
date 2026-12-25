import { expect, test, type Page } from "@playwright/test";
import { expectReadableTheme } from "../tests/theme-contrast";

async function mockSite(page: Page) {
  await page.route("**/api/public-info", (route) => route.fulfill({ json: {
    universities: 3, users: 1240, groups: 522, lessons: 18400, subscriptions: 1600,
    university_names: ["ИГХТУ", "ИГЭУ", "ИВГПУ"],
    sources: ["ИГХТУ", "ИГЭУ", "ИВГПУ"].map((name) => ({
      university_name: name, state: "current", secure: true,
      last_success_at: "2026-10-18T07:00:00Z", schedule_url: "https://example.test/schedule",
    })),
    project_url: "https://example.test/project", bot_url: "https://t.me/schedule_free_bot",
    updated_at: "2026-10-18T07:00:00Z",
  } }));
}

async function mockAdmin(page: Page) {
  await page.route("**/api/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    if (!path.startsWith("/api/")) return route.continue();
    if (path === "/api/auth/config") return route.fulfill({ json: { access_key_enabled: false } });
    if (path === "/api/auth/me") return route.fulfill({ json: { user: {
      id: "42", name: "@scheduler", role: "owner", auth_method: "telegram", csrf_token: "test",
    } } });
    if (path === "/api/dashboard") return route.fulfill({ json: {
      stats: { universities: 3, groups: 522, lessons: 18400, users: 1240, subscriptions: 1600, success_rate: 99 },
      sources: [], recent_logs: [], universities: [],
      trend: [800, 1200, 1600, 400, 1100, 1400, 900].map((records, index) => ({ date: `2026-10-${12 + index}`, records, failed: index === 3 })),
      operations: { status: "healthy", database: true, sources_total: 3, sources_healthy: 3 },
    } });
    if (path === "/api/broadcasts") return route.fulfill({ json: [] });
    return route.fulfill({ json: { items: [] } });
  });
}

for (const width of [320, 390, 768, 1440]) {
  test(`site motion keeps navigation and role preview usable at ${width}px`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 1000 });
    await mockSite(page);
    await page.goto("http://127.0.0.1:15174");
    const example = page.locator("[class*=\"_public-hero-product_\"]");
    await expect(example).toBeVisible();
    await expect.poll(() => page.evaluate(() => document.getAnimations().length)).toBe(0);
    const height = (await example.boundingBox())!.height;
    await page.screenshot({ path: info.outputPath("site-hero.png"), animations: "disabled" });
    await page.getByRole("button", { name: "Преподаватель", exact: true }).click();
    await expect(page.getByText("Павлова Елена Андреевна")).toBeVisible();
    await expect(page.getByRole("button", { name: "Преподаватель", exact: true })).toHaveAttribute("aria-pressed", "true");
    await expect.poll(async () => Math.abs((await example.boundingBox())!.height - height)).toBeLessThan(2);
    await page.getByRole("button", { name: "Студент", exact: true }).click();
    await expect(page.getByText("Группа ИВТ-21")).toBeVisible();
    if (width <= 760) {
      await expect(page.getByRole("navigation")).toBeHidden();
      await page.getByRole("button", { name: "Открыть меню" }).click();
      await expect(page.getByRole("navigation")).toBeVisible();
      await page.keyboard.press("Escape");
      await expect(page.getByRole("button", { name: "Открыть меню" })).toBeFocused();
      await expect(page.getByRole("navigation")).toBeHidden();
      await page.getByRole("button", { name: "Открыть меню" }).click();
    }
    await page.getByRole("navigation").getByRole("link", { name: "Вузы", exact: true }).click();
    await expect(page.locator("#universities [data-reveal]")).toHaveAttribute("data-revealed", "true");
    await expect(page.getByText("ИГХТУ", { exact: true }).first()).toBeVisible();
    await expect.poll(() => page.evaluate(() => document.getAnimations().length)).toBe(0);
    await page.locator("#technologies summary").click();
    await expect(page.locator("[class*=\"_public-tech-grid_\"]")).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await page.screenshot({ path: info.outputPath("site.png"), fullPage: true, animations: "disabled" });
  });

  test(`admin navigation remains stable at ${width}px`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 1000 });
    await mockAdmin(page);
    await page.goto("/#/overview");
    await expect(page.locator("[class*=\"_metric-strip_\"]")).toBeVisible();
    await expect.poll(() => page.evaluate(() => document.getAnimations().length)).toBe(0);
    await page.screenshot({ path: info.outputPath("admin.png"), fullPage: true, animations: "disabled" });
    if (width > 1100) {
      await page.locator("[class*=\"_desktop-nav_\"]").getByRole("button", { name: "Рассылки", exact: true }).click();
      const active = page.locator("[class*=\"_desktop-nav_\"] [aria-current=\"page\"]");
      await expect(active).toHaveText("Рассылки");
      await expect.poll(async () => {
        const selected = await active.boundingBox();
        const indicator = await page.locator("[class*=\"_nav-indicator_\"]").boundingBox();
        return Math.abs(selected!.y - indicator!.y);
      }).toBeLessThan(1);
    } else {
      await page.getByLabel("Раздел", { exact: true }).selectOption("broadcasts");
    }
    await expect(page.getByRole("heading", { name: "Сообщения пользователям" })).toBeVisible();
    await page.getByRole("switch", { name: "Тёмная тема" }).click();
    await expectReadableTheme(page);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  });
}

test("the site, admin and mini app load the Scheduler mark and favicon", async ({ page }) => {
  await mockSite(page);
  await mockAdmin(page);
  await page.route("**/telegram-web-app.js", (route) => route.fulfill({ contentType: "text/javascript", body: "" }));
  await page.route("**/api/personal/me", (route) => route.fulfill({ json: { is_admin: true, targets: [] } }));
  for (const url of ["http://127.0.0.1:15174/", "/#/overview", "/app"]) {
    await page.emulateMedia({ reducedMotion: "no-preference" });
    await page.goto(url);
    const favicon = await page.locator('link[rel="icon"]').evaluate((link: HTMLLinkElement) => link.href);
    const icon = await page.request.get(favicon);
    expect(icon.headers()["content-type"]).toContain("image/svg+xml");
    const ribbons = page.locator('svg:visible:has(use[href$="#upper"])').first().locator("use");
    await expect(ribbons).toHaveCount(3);
    await expect.poll(() => ribbons.evaluateAll((nodes) =>
      nodes.every((node) => (node as SVGUseElement).getBBox().width > 0),
    )).toBe(true);
    await expect(ribbons.first()).not.toHaveCSS("animation-name", "none");
    await page.emulateMedia({ reducedMotion: "reduce" });
    await expect(ribbons.first()).toHaveCSS("animation-name", "none");
  }
});

test("reduced motion applies immediately and preserves all content", async ({ page }) => {
  await mockSite(page);
  await page.goto("http://127.0.0.1:15174");
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.locator("#connectors").scrollIntoViewIfNeeded();
  await expect.poll(() => page.evaluate(() => document.getAnimations().length)).toBe(0);
  await expect(page.locator("[data-reveal]:not([data-revealed='true'])")).toHaveCount(0);
  await page.getByRole("button", { name: "Преподаватель", exact: true }).click();
  await expect(page.getByText("Павлова Елена Андреевна")).toBeVisible();
  await expect.poll(() => page.evaluate(() => document.getAnimations().length)).toBe(0);
  await mockAdmin(page);
  await page.goto("http://127.0.0.1:15173/#/overview");
  await expect(page.locator("[class*=\"_metric-strip_\"]")).toBeVisible();
  await expect.poll(() => page.evaluate(() => document.getAnimations().length)).toBe(0);
  await page.getByRole("switch", { name: "Тёмная тема" }).click();
  await expect.poll(() => page.evaluate(() => document.getAnimations().length)).toBe(0);
});

test("site content remains accessible without intersection observers", async ({ page }) => {
  await page.addInitScript(() => { delete (window as unknown as { IntersectionObserver?: unknown }).IntersectionObserver; });
  await mockSite(page);
  await page.goto("http://127.0.0.1:15174");
  await expect(page.getByRole("heading", { name: "Ваш вуз. Ваше расписание." })).toBeVisible();
  await expect(page.locator("[data-reveal]:not([data-revealed='true'])")).toHaveCount(0);
});

test("pointer motion leaves the full hero background static", async ({ page }) => {
  await page.setViewportSize({ width: 2296, height: 1080 });
  await mockSite(page);
  await page.goto("http://127.0.0.1:15174");
  const waves = page.locator("#about [aria-hidden=true] > svg").first();
  await expect(waves).toBeVisible();
  await expect.poll(() => page.evaluate(() => document.getAnimations().length)).toBe(0);
  const position = () => waves.evaluate((svg) => getComputedStyle(svg).transform);
  const initial = await position();
  await page.mouse.move(260, 300);
  await page.mouse.move(1900, 460, { steps: 10 });
  await expect(waves).not.toHaveAttribute("style");
  expect(await position()).toBe(initial);
  expect(await waves.evaluate((svg) => svg.getAnimations().length)).toBe(0);
});

test("surface lighting follows the pointer and stops when motion is disabled", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await mockSite(page);
  await page.goto("http://127.0.0.1:15174");
  const product = page.locator("[class*=\"_public-hero-product_\"]");
  await product.hover({ position: { x: 70, y: 60 } });
  await expect(product).toHaveAttribute("data-light-active", "true");
  await expect.poll(() => product.evaluate((element) => Math.abs(Number.parseFloat((element as HTMLElement).style.getPropertyValue("--light-x")) - 70))).toBeLessThan(2);
  await page.mouse.move(2, 500);
  await expect(product).not.toHaveAttribute("data-light-active");
  await product.dispatchEvent("pointermove", { pointerType: "touch", clientX: 80, clientY: 80 });
  await expect(product).not.toHaveAttribute("data-light-active");
  await product.hover();
  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect(product).not.toHaveAttribute("data-light-active");
  await expect.poll(() => page.evaluate(() => document.getAnimations().length)).toBe(0);
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await mockAdmin(page);
  await page.goto("http://127.0.0.1:15173/#/overview");
  const metric = page.locator("[class*=\"_metric-strip_\"] article").first();
  await metric.hover();
  await expect(metric).toHaveAttribute("data-light-active", "true");
  await expectReadableTheme(page);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect(metric).not.toHaveAttribute("data-light-active");
  await expect.poll(() => page.evaluate(() => document.getAnimations().length)).toBe(0);
});

test("personal schedule preview and final action remain usable on a narrow phone", async ({ page }, info) => {
  await page.setViewportSize({ width: 320, height: 740 });
  await mockSite(page);
  await page.goto("http://127.0.0.1:15174");
  await page.locator("[class*=\"_public-personal-feature_\"]").scrollIntoViewIfNeeded();
  await expect(page.getByLabel("Пример личной правки")).toBeVisible();
  await expect(page.getByText("Изменено только для вас")).toBeVisible();
  await page.locator("[class*=\"_public-final-cta_\"]").scrollIntoViewIfNeeded();
  const launch = page.getByRole("link", { name: "Запустить Scheduler" });
  await expect(launch).toHaveAttribute("href", "https://t.me/schedule_free_bot");
  await launch.focus();
  await expect(launch).toBeFocused();
  expect((await launch.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320);
  await page.screenshot({ path: info.outputPath("site-final-phone.png"), animations: "disabled" });
});

test("desktop sidebar remains reachable in a short window", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 600 });
  await mockAdmin(page);
  await page.goto("/#/overview");
  const sidebar = page.locator("[class*=\"_sidebar_\"]");
  const logout = sidebar.getByRole("button", { name: "Выйти", exact: true });
  await logout.scrollIntoViewIfNeeded();
  await expect(logout).toBeInViewport();
  const box = (await sidebar.boundingBox())!;
  expect(box.y).toBeGreaterThanOrEqual(0);
  expect(box.y + box.height).toBeLessThanOrEqual(600);
  await sidebar.getByRole("button", { name: "Обзор", exact: true }).focus();
  await expect(sidebar.getByRole("button", { name: "Обзор", exact: true })).toBeInViewport();
});


test("schedule demo, onboarding and developer options stay interactive on mobile", async ({ page }) => {
  await page.setViewportSize({width: 390, height: 900});
  await mockSite(page);
  await page.goto("http://127.0.0.1:15174");
  await page.getByRole("button", {name: "Следующий день"}).click();
  await expect(page.getByText("Вторник", {exact: true})).toBeVisible();
  const daily = page.getByRole("switch", {name: /Каждый день/});
  await daily.click();
  await expect(daily).not.toBeChecked();
  const chat = page.locator("#how-it-works");
  for (const option of ["Преподаватель", "ИГХТУ", "Павлова Елена Андреевна", "07:00"]) {
    await chat.getByRole("button", {name: "Выбрать вариант " + option}).click();
  }
  await expect(chat.getByText(/Готово! Буду отправлять/)).toBeVisible();
  await chat.getByRole("button", {name: "Изменить ответ ИГХТУ"}).click();
  await expect(chat.getByText("Выберите ваш вуз")).toBeVisible();
  await chat.getByRole("button", {name: "Начать пример заново"}).click();
  await expect(chat.getByText(/Вы учитесь/)).toBeVisible();
  await page.getByRole("button", {name:"Отмена", exact:true}).click();
  await expect(page.getByText("Отменено", {exact:true})).toBeVisible();
  await page.getByRole("button", {name: "Свой сервер"}).click();
  await expect(page.getByRole("link", {name:"Python SDK"})).toHaveAttribute("href", /sdk\/python$/);
});

test("quick navigation supports the keyboard and respects access", async ({ page }) => {
  await mockAdmin(page);
  await page.goto("/#/overview");
  await expect(page.getByRole("button", {name:"Быстрый переход"})).toBeVisible();
  await page.keyboard.press("Control+k");
  const search = page.getByRole("combobox", {name: "Поиск раздела"});
  await expect(search).toBeFocused();
  await page.keyboard.press("Escape");
  await page.getByRole("button", {name: "Быстрый переход"}).click();
  await search.fill("рассылки");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/#\/broadcasts$/);
  await expect(search).toBeHidden();
  await page.route("**/api/auth/me", route => route.fulfill({ json: { user: {
    id:"123", name:"observer", role:"read_only", auth_method:"telegram", csrf_token:"test",
  }}}));
  await page.goto("/#/overview");
  await page.reload();
  await page.getByRole("button", {name: "Быстрый переход"}).click();
  await expect(page.getByRole("option", {name: /Пользователи/})).toHaveCount(0);
  await expect(page.getByRole("option", {name: /Рассылки/})).toHaveCount(0);
  await page.keyboard.press("ArrowDown");
  await expect(page.getByRole("option", {selected:true})).toContainText("Расписание");
  await page.keyboard.press("Escape");
  await expect(search).toBeHidden();
});


for (const width of [360, 1366]) {
  test(`editable schedule preview is local and reversible at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 840 });
    if (width === 360) await page.emulateMedia({ reducedMotion: "reduce" });
    await mockSite(page);
    await page.goto("http://127.0.0.1:15174");
    const trigger = page.getByRole("button", { name: "Изменить занятие «Высшая математика»" });
    const dialog = page.getByRole("dialog");
    await trigger.click();
    await expect(dialog).toBeVisible();
    if (width === 360) expect(await dialog.evaluate(el => el.getAnimations({subtree:true}).length)).toBe(0);
    await dialog.getByLabel("Аудитория").fill("Т-222");
    await dialog.getByRole("button", { name: "Применить" }).click();
    await expect(dialog).toBeHidden();
    await expect(trigger).toBeFocused();
    const example = page.locator("#about");
    await expect(example).toContainText("Т-222");
    await example.getByRole("button", { name: "Преподаватель" }).click();
    await expect(example).not.toContainText("Т-222");
    await example.getByRole("button", { name: "Студент" }).click();
    await trigger.click();
    await expect(dialog.getByLabel("Аудитория")).toHaveValue("Т-222");
    await dialog.getByRole("switch").click();
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();
    await expect(example).not.toContainText("Отменено для вас");
    await trigger.click();
    await dialog.getByRole("button", { name: "Сбросить" }).click();
    await expect(dialog).toBeHidden();
    await expect(example).not.toContainText("Т-222");
  });
}

test("compact sidebar and chart switch remain usable", async ({page}) => {
  await page.setViewportSize({ width: 1440, height: 960 });
  await mockAdmin(page);
  await page.goto("/#/overview");
  await page.getByRole("button", {name: "Свернуть меню"}).click();
  const nav = page.getByRole("navigation", { name: "Основная навигация" });
  await expect.poll(async () => (await nav.boundingBox())!.width).toBeLessThan(80);
  const chart = page.getByRole("group", { name: "Вид графика" });
  await chart.getByRole("button", {name: "Линия"}).click();
  await expect(chart.getByRole("button", {name: "Линия"})).toHaveAttribute("aria-pressed", "true");
  await nav.getByRole("button", { name: "Рассылки" }).click();
  await expect(page).toHaveURL(/#\/broadcasts$/);
  await page.getByRole("button", {name: "Развернуть меню"}).click();
  await expect.poll(async () => (await nav.boundingBox())!.width).toBeGreaterThan(150);
});

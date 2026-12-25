import { expect, test } from "@playwright/test";

for (const status of ["pending", "approved", "rejected"]) {
  test(`deleting support requests requires confirmation (${status})`, async ({ page }) => {
    await page.setViewportSize({ width: status === "pending" ? 320 : 1280, height: 850 });
    const item = {
      id: "feedback-4b629b0f-5773-4714-bbb4-9f4b51ce9394",
      user_id: "11",
      username: "test_student",
      request_type: "feedback",
      details: "Пожелание от студента университета",
      status,
      review_note: "",
      created_at: "2026-09-07T12:00:00Z",
    };
    let deleted = false;
    let attempts = 0;
    await page.route("**/api/auth/config", (route) =>
      route.fulfill({ json: { access_key_enabled: true } }),
    );
    await page.route("**/api/auth/me", (route) =>
      route.fulfill({ json: { user: {
        id: "42", name: "@moderator", auth_method: "telegram", csrf_token: "test-token", role: "support",
      } } }),
    );
    await page.route("**/api/support-requests?*", (route) => {
      const filter = new URL(route.request().url()).searchParams.get("status");
      const items = deleted || (filter && filter !== status) ? [] : [item];
      return route.fulfill({ json: { items } });
    });
    await page.route(`**/api/support-requests/${item.id}?*`, (route) => {
      const req = route.request();
      expect(req.method()).toBe("DELETE");
      expect(req.headers()["x-csrf-token"]).toBe("test-token");
      expect(new URL(req.url()).searchParams.get("status")).toBe(status);
      attempts++;
      if (attempts === 1) {
        return route.fulfill({ status: 409, json: { error: "Статус обращения изменился" } });
      }
      deleted = true;
      return route.fulfill({ json: { deleted: true } });
    });
    await page.goto("/#/support");
    if (status !== "pending") await page.getByRole("button", { name: "Все", exact: true }).click();
    const remove = page.getByRole("button", { name: `Удалить обращение ${item.id}` });
    await expect(remove).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    page.once("dialog", (dialog) => dialog.dismiss());
    await remove.click();
    expect(attempts).toBe(0);
    page.once("dialog", (dialog) => dialog.accept());
    await remove.click();
    await expect(page.getByText("Статус обращения изменился")).toBeVisible();
    await expect(page.getByText(item.details)).toBeVisible();
    page.once("dialog", (dialog) => dialog.accept());
    await remove.click();
    await expect(page.getByText("Обращений нет")).toBeVisible();
    await expect(remove).toHaveCount(0);
    expect(attempts).toBe(2);
  });
}

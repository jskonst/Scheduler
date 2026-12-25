import { expect,test } from "@playwright/test";
import { setup } from "./personal-fixture";

for (const width of [360,1280]) {
  test("Scheduler AI preserves drafts and confirms changes at "+width, async ({page})=>{
    await page.setViewportSize({width,height:820});
    await setup(page);
    const ids=new Set<string>();
    await page.route("**/api/personal/chat",async route=>{
      const packet=route.request().postDataJSON();
      expect(ids.has(packet.id)).toBeFalsy();
      ids.add(packet.id);
      expect(route.request().headers()["x-csrf-token"]).toBe("personal-csrf");
      expect(packet).toMatchObject({lesson:"stable",target:"group",date:"2026-10-05"});
      if(ids.size===1){
        expect(packet.text).toBe("Поставь здесь 305-ю");
        return route.fulfill({json:{text:"Аудитория Б-204 → 305",choices:["Подтвердить","Отмена"],ticket:"one"}});
      }
      expect(packet.ticket).toBe("one");
      return route.fulfill({json:{text:"Готово",changed:["schedule","notes"]}});
    });
    await page.goto("/app");
    await page.getByRole("button",{name:"Обсудить с AI"}).first().click();
    const chat=page.getByRole("dialog",{name:"Scheduler AI"});
    await chat.getByRole("textbox").fill("Поставь здесь 305-ю");
    await chat.getByLabel("Свернуть чат").click();
    await page.getByRole("button",{name:"Scheduler AI"}).click();
    await expect(chat.getByRole("textbox")).toHaveValue("Поставь здесь 305-ю");
    await chat.getByLabel("Отправить").click();
    await chat.getByRole("button",{name:"Подтвердить"}).click();
    await expect(chat.getByText("Готово")).toBeVisible();
    expect(ids.size).toBe(2);
    expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  });
}

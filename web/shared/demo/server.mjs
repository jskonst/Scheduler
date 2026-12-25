import { manageAssistant, miniEnabled } from "./assistant.mjs";
import { dataFor } from "./data.mjs";

export function demoApi() {
  return {
    name: "scheduler-demo",
    apply: "serve",
    transformIndexHtml(html) {
      return html
        .replace('<script src="https://telegram.org/js/telegram-web-app.js"></script>', "")
        .replace("<title>", "<title>Демо · ");
    },
    configureServer(server) {
      server.middlewares.use("/api", async (request, response) => {
        const { pathname, searchParams } = new URL(request.url, "http://localhost");
        if (request.method === "POST" && pathname === "/ai/manage") {
          response.setHeader("Content-Type", "application/json; charset=utf-8");
          try {
            if (!request.headers["content-type"]?.startsWith("application/json")) throw new Error();
            let body = "";
            request.setEncoding("utf8");
            for await (const chunk of request) {
              body += chunk;
              if (body.length > 16384) throw new Error();
            }
            const result = manageAssistant(JSON.parse(body));
            if (!result) response.statusCode = 409;
            response.end(JSON.stringify(result || { error: "Обновите данные" }));
          } catch {
            response.statusCode = 400;
            response.end(JSON.stringify({ error: "Проверьте параметры" }));
          }
          return;
        }
        if (request.method === "POST" && pathname === "/personal/chat") {
          response.setHeader("Content-Type", "application/json; charset=utf-8");
          response.end(
            JSON.stringify({
              text: !miniEnabled()
                ? "Scheduler AI сейчас выключен."
                : "Демонстрация интерфейса. В этом режиме сообщения не передаются модели, а расписание не меняется.",
            }),
          );
          return;
        }
        const read = request.method === "GET";
        const data = read && dataFor(pathname.slice(1), searchParams);
        response.setHeader("Content-Type", "application/json; charset=utf-8");
        response.statusCode = !read ? 405 : data === undefined ? 404 : 200;
        response.end(
          JSON.stringify(data || { error: "В деморежиме доступны только тестовые данные для просмотра" }),
        );
      });
    },
  };
}

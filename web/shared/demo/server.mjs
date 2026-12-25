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
      server.middlewares.use("/api", (request, response) => {
        const { pathname, searchParams } = new URL(request.url, "http://localhost");
        if (request.method === "POST" && pathname === "/personal/chat") {
          response.setHeader("Content-Type", "application/json; charset=utf-8");
          response.end(JSON.stringify({
            text: "Демонстрация интерфейса. В этом режиме сообщения не передаются модели, а расписание не меняется.",
          }));
          return;
        }
        const read = request.method === "GET";
        const data = read && dataFor(pathname.slice(1), searchParams);
        response.setHeader("Content-Type", "application/json; charset=utf-8");
        response.statusCode = !read ? 405 : data === undefined ? 404 : 200;
        response.end(
          JSON.stringify(
            data || { error: "В деморежиме доступны только тестовые данные для просмотра" },
          ),
        );
      });
    },
  };
}

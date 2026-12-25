import { fileURLToPath } from "node:url";

const icon = fileURLToPath(new URL("./scheduler.svg", import.meta.url)).replaceAll("\\", "/");

export const schedulerIcon = {
  name: "scheduler-icon",
  transformIndexHtml: {
    order: "pre",
    handler(_, { server }) {
      const href = server ? `/@fs/${icon}` : "../shared/brand/scheduler.svg?no-inline";
      return [{ tag: "link", attrs: { rel: "icon", type: "image/svg+xml", href } }];
    },
  },
};

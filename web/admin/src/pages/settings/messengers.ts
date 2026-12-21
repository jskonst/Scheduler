import { request } from "../../shared/api/client";
export type Channel = "telegram" | "max";
export interface BotConfig {
  channel: Channel;
  enabled: boolean;
  all_universities: boolean;
  university_ids: string[];
  version: number;
}
export interface BotList {
  items: BotConfig[];
  max_configured: boolean;
  webhook_url: string;
}
export const demo = import.meta.env.MODE === "demo";
const storageKey = "scheduler:demo:bots";
export async function getBots(): Promise<BotList> {
  if (!demo) return request<BotList>("/api/messengers");
  const saved = localStorage.getItem(storageKey);
  return {
    max_configured: true,
    webhook_url: "",
    items: saved
      ? JSON.parse(saved)
      : ["telegram", "max"].map((channel) => ({
          channel,
          enabled: channel === "telegram",
          all_universities: true,
          university_ids: [],
          version: 1,
        })),
  };
}
export async function saveBot(bot: BotConfig): Promise<BotConfig> {
  if (!demo)
    return request<BotConfig>("/api/messengers/" + bot.channel, {
      method: "PUT",
      body: JSON.stringify(bot),
    });
  const saved = { ...bot, version: bot.version + 1 };
  const { items } = await getBots();
  localStorage.setItem(
    storageKey,
    JSON.stringify(items.map((item) => (item.channel === bot.channel ? saved : item))),
  );
  return saved;
}
export function registerWebhook() {
  return request("/api/messengers/max/webhook", { method: "POST" });
}

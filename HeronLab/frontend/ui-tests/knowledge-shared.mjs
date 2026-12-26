// Helpers for the knowledge map tests, which are split over two files so they run in parallel.
import { after, afterEach, before } from "node:test";
import { startApp } from "./harness.mjs";

export let app;
export let page;

export function useApp() {
  before(async () => {
    app = await startApp();
  });
  after(() => app?.stop());
  afterEach(() => page?.context().close());
}

export async function openPage(options) {
  page = await app.openTab("knowledge", options);
}

export const node = (title) => page.locator(`[data-kg-node="${title}"]`);
export const name = (title) => node(title).locator(".kg-node-name");
export const reader = (title) => page.getByRole("region", { name: title });
export const heading = (title) => page.getByRole("heading", { name: title, exact: true });
export const canvas = () => page.locator(".kg-canvas");
export const row = (title) => page.locator(`[data-outline-card="${title}"]`);
export const branchRow = (title) => page.locator(`[data-outline-branch="${title}"]`);
export const showAll = async () => {
  const btn = page.getByRole("button", { name: "全部", exact: true });
  if (await btn.isVisible({ timeout: 500 }).catch(() => false)) {
    await btn.click();
  }
};
export const showCurrent = async () => {
  const btn = page.getByRole("button", { name: "当前卡片", exact: true });
  if (await btn.isVisible({ timeout: 500 }).catch(() => false)) {
    await btn.click();
  }
};
export const unfold = (title) =>
  row(title).getByRole("button", { name: `展开「${title}」`, exact: true }).click();
export const openRowMenu = async (title) => {
  await row(title).hover();
  await row(title).getByRole("button", { name: /^管理/ }).click();
};
export const enter = (title) => canvas().getByRole("button", { name: `进入「${title}」`, exact: true });
export const box = (title) => node(title).boundingBox();
export const settle = () => page.waitForTimeout(450);

export async function shot(label) {
  if (process.env.HERON_UI_SHOTS) {
    await settle();
    await page.screenshot({ path: `${process.env.HERON_UI_SHOTS}/${label}.png` });
  }
}

export async function openAt(title, options) {
  await app.post("/api/knowledge/sample");
  await openPage(options);
  await goTo(title);
  await settle();
}

export async function goTo(title) {
  const search = page.getByLabel("搜索名称或别名");
  await search.fill(title);
  await row(title).locator(".side-row-main").first().click();
  await heading(title).waitFor();
  await search.fill("");
}

export async function cardBody(title) {
  const { cards } = await app.get("/api/knowledge/graph");
  const { id } = cards.find((c) => c.title === title);
  return (await app.get(`/api/knowledge/cards/${id}/body`)).body;
}

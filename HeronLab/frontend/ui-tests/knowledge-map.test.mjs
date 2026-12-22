import assert from "node:assert/strict";
import { after, afterEach, before, test } from "node:test";
import { startApp } from "./harness.mjs";

let app;
let page;

before(async () => {
  app = await startApp();
});
after(() => app?.stop());
afterEach(() => page?.context().close());

const node = (title) => page.locator(`[data-kg-node="${title}"]`);
const name = (title) => node(title).locator(".kg-node-name");
const reader = (title) => page.getByRole("region", { name: title });
const heading = (title) => page.getByRole("heading", { name: title, exact: true });
const canvas = () => page.locator(".kg-canvas");
const row = (title) => page.locator(`[data-outline-card="${title}"]`);
const branchRow = (title) => page.locator(`[data-outline-branch="${title}"]`);
// The button shows only while the row is hovered.
const showAll = () => page.getByRole("button", { name: "全部", exact: true }).click();
const showCurrent = () => page.getByRole("button", { name: "当前卡片", exact: true }).click();
const unfold = (title) =>
  row(title).getByRole("button", { name: `展开「${title}」`, exact: true }).click();
const openRowMenu = async (title) => {
  await row(title).hover();
  await row(title).getByRole("button", { name: /^管理/ }).click();
};
const enter = (title) => canvas().getByRole("button", { name: `进入「${title}」`, exact: true });
const box = (title) => node(title).boundingBox();
const settle = () => page.waitForTimeout(450);

async function shot(label) {
  if (process.env.HERON_UI_SHOTS) {
    await settle();
    await page.screenshot({ path: `${process.env.HERON_UI_SHOTS}/${label}.png` });
  }
}

async function openAt(title, options) {
  await app.post("/api/knowledge/sample");
  page = await app.openTab("knowledge", options);
  await goTo(title);
  await settle();
}

async function goTo(title) {
  const search = page.getByLabel("搜索名称或别名");
  await search.fill(title);
  await row(title).locator(".side-row-main").first().click();
  await heading(title).waitFor();
  await search.fill("");
}

async function cardBody(title) {
  const { cards } = await app.get("/api/knowledge/graph");
  const { id } = cards.find((c) => c.title === title);
  return (await app.get(`/api/knowledge/cards/${id}/body`)).body;
}

test("an empty graph offers the sample, which can be removed again", async () => {
  page = await app.openTab("knowledge");
  await page.getByRole("button", { name: "载入示例卡片" }).click();
  await heading("主族元素").waitFor();

  await page.getByRole("button", { name: "更多操作" }).click();
  await page.getByRole("menuitem", { name: "移除示例卡片" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "移除" }).click();
  await page.getByText("还没有卡片。").waitFor();
});

test("one shared card leads from phosphorus to chlorine and back", async () => {
  await openAt("氮族");
  await shot("1-group");
  await name("元素").click();
  await shot("2-elements");
  await enter("磷").click();
  await heading("磷").waitFor();
  await name("经典化合物").click();
  await name("PCl₃").click();
  await reader("PCl₃").locator(".katex-display").waitFor();
  await heading("磷").waitFor();
  await shot("3-reader");

  await reader("PCl₃").getByRole("button", { name: "进入" }).click();
  await heading("PCl₃").waitFor();
  await settle();
  const card = await box("PCl₃");
  for (const parent of ["磷", "氯"]) {
    const above = await box(parent);
    assert.ok(above.y + above.height < card.y, `${parent} is above the shared card`);
  }
  await canvas().getByRole("button", { name: "展开「磷」的上级" }).click();
  await settle();
  assert.ok((await box("氮族")).y < (await box("磷")).y);
  await shot("4-shared");
  await enter("氯").click();
  await heading("氯").waitFor();

  await page.getByRole("button", { name: "返回「PCl₃」" }).click();
  await node("磷").waitFor();
  await page.getByRole("button", { name: "返回「磷」" }).click();
  await node("PCl₃").waitFor();
  await page.getByRole("button", { name: "返回「氮族」" }).click();
  await node("铋").waitFor();
  await page.getByRole("button", { name: "返回「主族元素」" }).click();
  await heading("主族元素").waitFor();
  assert.equal(await page.locator(".page-header-back").count(), 0);
});

test("parents and branches surround the card without overlapping", async () => {
  await openAt("氮族");
  for (const title of ["特性", "元素", "氢化物", "适用规律"]) {
    await name(title).click();
    await page.getByRole("button", { name: "看全图" }).click();
    await settle();
  }
  await page.getByRole("button", { name: "看全图" }).click();
  await settle();
  const center = await box("氮族");
  assert.ok((await box("主族元素")).y < center.y);
  assert.ok((await box("特性")).x > center.x + center.width);
  assert.ok((await box("元素")).x < center.x);
  assert.ok((await box("氢化物")).y > center.y + center.height);
  const boxes = await Promise.all(
    (await page.locator("[data-kg-node]").all()).map((n) => n.boundingBox())
  );
  assert.equal(boxes.length, 19);
  boxes.forEach((p, i) =>
    boxes.slice(i + 1).forEach((q) => {
      const apart =
        p.x + p.width <= q.x || q.x + q.width <= p.x || p.y + p.height <= q.y || q.y + q.height <= p.y;
      assert.ok(apart, `${JSON.stringify(p)} overlaps ${JSON.stringify(q)}`);
    })
  );
  await shot("9-four-sides");

  await goTo("极限");
  assert.equal(await page.locator(".kg-node--parent").count(), 1, "only 微积分 is above 极限");
  await name("关联自").click();
  await node("导数").waitFor();
});

test("cards are added, moved, taken out and deleted in the map", async () => {
  await openAt("卤素");
  const menu = async (title, item) => {
    await canvas().getByRole("button", { name: `管理「${title}」`, exact: true }).click();
    await shot("11-menu");
    await page.getByRole("menuitem", { name: item }).click();
  };
  const dialog = page.getByRole("dialog");
  const submit = (label) => dialog.getByRole("button", { name: label, exact: true }).click();

  await menu("元素", "添加卡片…");
  await dialog.getByLabel("卡片名称").fill("砹");
  await dialog.getByText("会新建「砹」").waitFor();
  await submit("添加");
  await node("砹").waitFor();

  // A known name is reused, and a new branch is made for it.
  await menu("砹", "添加卡片…");
  await dialog.getByLabel("卡片名称").fill("三氯化磷");
  await dialog.getByText("已有「PCl₃」").waitFor();
  await dialog.getByLabel("分支名称").fill("对比");
  await shot("12-add");
  await submit("添加");
  await node("PCl₃").waitFor();

  await menu("PCl₃", "添加卡片…");
  await dialog.getByLabel("卡片名称").fill("卤素");
  await dialog.getByText("已经是「PCl₃」的上级").waitFor();
  assert.ok(await dialog.getByRole("button", { name: "添加", exact: true }).isDisabled());
  await page.keyboard.press("Escape");

  await menu("PCl₃", "移动到…");
  await dialog.getByLabel("移到哪张卡片下").fill("溴");
  await submit("移动");
  await node("PCl₃").waitFor({ state: "detached" });

  await menu("碘", "从「元素」移出");
  await node("碘").waitFor({ state: "detached" });
  await page.getByText("两张卡片都还在").waitFor();
  await showAll();
  await row("碘").waitFor();

  await menu("砹", "删除卡片");
  await dialog.getByText("它现在还出现在「卤素」").waitFor();
  await submit("删除");
  await node("砹").waitFor({ state: "detached" });
  const { cards } = await app.get("/api/knowledge/graph");
  const find = (title) => cards.find((c) => c.title === title);
  assert.ok(find("碘") && !find("砹"));
  assert.deepEqual(find("溴").branches.map((b) => [b.title, b.card_ids]), [["对比", [find("PCl₃").id]]]);
});

test("the outline shows the card in the centre with its branches", async () => {
  await openAt("氮族");
  const list = page.locator(".kg-outline");
  assert.deepEqual(
    await list.locator(".side-group-title").allInnerTexts(),
    ["上级", "特性", "元素", "氢化物", "适用规律"]
  );
  await list.getByText("关联", { exact: true }).waitFor();
  await shot("18-outline-current");
  await row("磷").locator(".side-row-main").click();
  await heading("磷").waitFor();

  // Every card above has its own row, with the way there.
  await row("PCl₃").locator(".side-row-main").click();
  await heading("PCl₃").waitFor();
  assert.match(await row("氯").innerText(), /主族元素 › 卤素/);
  await row("磷").waitFor();
  await openRowMenu("氯");
  await page.getByRole("menuitem", { name: "从这里移出「PCl₃」" }).waitFor();
  await page.keyboard.press("Escape");

  await row("氯").locator(".side-row-main").click();
  await branchRow("特性").getByRole("button", { name: "添加到「特性」" }).click();
  await page.getByRole("dialog").getByLabel("卡片名称").fill("氯水");
  await page.getByRole("dialog").getByRole("button", { name: "添加", exact: true }).click();
  await row("氯水").waitFor();
});

test("the outline of all cards follows the map and tells places of a shared card apart", async () => {
  await openAt("磷");
  await showAll();
  const current = page.locator(".kg-outline .is-selected");
  assert.match(await current.innerText(), /^磷/);
  await row("PCl₃").locator(".side-row-main").click();
  await heading("PCl₃").waitFor();
  assert.match(await current.innerText(), /PCl₃[\s\S]*经典化合物 · 也在：氯/);

  // The row under chlorine is another place of the same card.
  await unfold("卤素");
  await unfold("氯");
  assert.equal(await row("PCl₃").count(), 2);
  assert.equal(await page.locator(".kg-outline .is-same").count(), 1);
  await row("PCl₃").last().locator(".side-row-main").click();
  assert.match(await current.innerText(), /也在：磷/);
  await shot("19-outline-all");

  // What the user opened, and the view, are kept.
  await page.reload();
  await page.locator('[data-rail-tab-id="knowledge"]').click();
  await row("氯气的性质").waitFor();

  // Folded groups open when the map moves there.
  await row("氮族").getByRole("button", { name: "收起「氮族」" }).click();
  await row("磷").waitFor({ state: "detached" });
  await goTo("磷");
  await row("磷").waitFor();

  await page.getByRole("button", { name: "主题", exact: true }).click();
  await page.getByRole("option", { name: "微积分" }).click();
  assert.equal(await row("主族元素").count(), 0);
  await row("微积分").waitFor();

  // It folds and unfolds like the sidebar of every other module.
  const sidebar = page.locator(".dir-sidebar");
  await sidebar.getByRole("button", { name: "折叠目录栏" }).click();
  await page.mouse.move(900, 880);
  await settle();
  assert.equal((await sidebar.boundingBox()).width, 48);
  await sidebar.hover();
  await settle();
  await sidebar.getByRole("button", { name: "展开目录栏" }).click();
  await page.mouse.move(900, 880);
  await settle();
  assert.equal((await sidebar.boundingBox()).width, 300);
});

test("hundreds of cards stay a short list", async () => {
  page = await app.openTab("knowledge");
  const place = (body) => app.post("/api/knowledge/placements", body);
  const { card_id: top } = await app.post("/api/knowledge/cards", { title: "大主题" });
  const idOf = ({ cards }, title) => cards.find((c) => c.title === title).id;
  for (let i = 0; i < 10; i++) {
    const folder = idOf(await place({ owner_id: top, title: `大类${i}`, branch_title: "分类" }), `大类${i}`);
    for (let j = 0; j < 6; j++) {
      const title = `小类${i}-${j}`;
      const group = idOf(await place({ owner_id: folder, title, branch_title: "成员" }), title);
      for (let k = 0; k < 4; k++) {
        await place({ owner_id: group, title: `条目${i}-${j}-${k}`, branch_title: "内容" });
      }
    }
  }
  await page.reload();
  await page.locator('[data-rail-tab-id="knowledge"]').click();
  await goTo("条目5-3-2");
  await showAll();
  await row("条目5-3-2").waitFor();
  const lines = page.locator(".kg-outline .side-row, .kg-outline .side-group-header");
  assert.ok((await lines.count()) < 40, `${await lines.count()} lines`);
  assert.match(await row("大主题").innerText(), /310/);
  await shot("20-outline-hundreds");
});

test("cards are filed by dragging them in the outline", async () => {
  await openAt("微积分");
  await page.getByRole("button", { name: "新建卡片" }).click();
  await page.getByRole("dialog").getByLabel("卡片名称").fill("不定积分");
  await page.getByRole("dialog").getByRole("button", { name: "保存" }).click();
  await heading("不定积分").waitFor();
  const drag = async (from, to) => {
    await from.scrollIntoViewIfNeeded();
    const a = await from.locator(".side-row-main, .side-group-toggle").boundingBox();
    const b = await to.locator(".side-row-main, .side-group-toggle").boundingBox();
    await page.mouse.move(a.x + 20, a.y + a.height / 2);
    await page.mouse.down();
    await page.mouse.move(b.x + 20, b.y + b.height / 2, { steps: 6 });
    await shot("21-filing");
    await page.mouse.up();
  };
  const placed = () => page.waitForResponse("**/api/knowledge/placements");
  const places = async (title) => {
    const { cards } = await app.get("/api/knowledge/graph");
    const { id } = cards.find((c) => c.title === title);
    return cards.flatMap((c) =>
      c.branches.filter((b) => b.card_ids.includes(id)).map((b) => `${c.title}/${b.title}`)
    );
  };

  // A loose card has no branch to go by, so the dialog asks which one.
  await showAll();
  await drag(row("不定积分"), row("微积分"));
  const dialog = page.getByRole("dialog");
  assert.equal(await dialog.getByLabel("放到哪张卡片下").inputValue(), "微积分");
  await dialog.getByRole("button", { name: "添加", exact: true }).click();
  await dialog.waitFor({ state: "detached" });
  assert.deepEqual(await places("不定积分"), ["微积分/核心概念"]);

  // In the view of one card a branch takes it directly.
  await goTo("微积分");
  await showCurrent();
  let done = placed();
  await drag(row("不定积分"), branchRow("关键定理"));
  await page.getByRole("menuitem", { name: "移到这里" }).click();
  await done;
  await settle();
  assert.deepEqual(await places("不定积分"), ["微积分/关键定理"]);

  // It can be listed in a second place without touching the first.
  await drag(row("不定积分"), row("极限"));
  await page.getByRole("menuitem", { name: /同时放在这里/ }).click();
  await dialog.getByLabel("分支名称").fill("应用");
  await dialog.getByRole("button", { name: "添加", exact: true }).click();
  await dialog.waitFor({ state: "detached" });
  assert.deepEqual((await places("不定积分")).sort(), ["微积分/关键定理", "极限/应用"].sort());

  // A card cannot go below itself.
  await showAll();
  await goTo("磷");
  await drag(row("氮族"), row("磷"));
  assert.equal(await page.getByRole("menu").count(), 0);
  assert.deepEqual(await places("氮族"), ["主族元素/族"]);
});

test("likely duplicates are listed and can be merged or renamed", async () => {
  await openAt("卤素");
  await page.getByRole("button", { name: "新建卡片" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("卡片名称").fill("卤素的互化物");
  await dialog.getByRole("button", { name: "保存" }).click();
  await heading("卤素的互化物").waitFor();
  await showAll();
  await page.getByRole("button", { name: "卡片范围" }).click();
  await page.getByRole("option", { name: "待整理" }).click();
  await row("卤素的互化物").getByText("可能与「卤素互化物」重复").waitFor();
  await shot("22-to-sort");
  // It has nothing above it either, so it stands in both groups.
  assert.equal(await row("卤素的互化物").count(), 2);
  await openRowMenu("卤素互化物");
  await page.getByRole("menuitem", { name: "合并到…" }).click();
  await dialog.getByLabel("合并到哪张卡片").fill("互化");
  await dialog.getByRole("button", { name: "卤素的互化物" }).click();
  await shot("14-merge");
  await dialog.getByRole("button", { name: "合并", exact: true }).click();
  await dialog.waitFor({ state: "detached" });

  await page.getByLabel("搜索名称或别名").fill("素互化");
  await openRowMenu("卤素的互化物");
  await page.getByRole("menuitem", { name: "名称与别名…" }).click();
  await dialog.getByLabel("卡片名称").fill("PCl3");
  await dialog.getByText("「PCl₃」已经用了这个名称").waitFor();
  await dialog.getByLabel("卡片名称").fill("卤素间化合物");
  await dialog.getByRole("button", { name: "保存" }).click();
  await row("卤素间化合物").locator(".side-row-main").click();
  await heading("卤素间化合物").waitFor();
  await node("卤素").waitFor();
});

test("several texts stay open together until the whole map is shown", async () => {
  await openAt("氮族");
  await name("特性").click();
  await name("适用规律").click();
  await name("氮族的氧化态").click();
  await reader("氮族的氧化态").waitFor();
  await settle();
  await name("惰性电子对效应").evaluate((el) => el.click());
  await reader("惰性电子对效应").waitFor();
  assert.equal(await page.locator(".kg-reader").count(), 2);

  // Changing something else leaves them open, with the text being written.
  const frame = reader("氮族的氧化态");
  await frame.getByRole("tab", { name: "编辑" }).evaluate((el) => el.click());
  await frame.getByRole("textbox").fill("还在写");
  await showAll();
  await openRowMenu("氮族");
  await page.getByRole("menuitem", { name: "名称与别名…" }).click();
  await page.getByRole("dialog").getByLabel("别名（每行一个）").fill("VA 族");
  await page.getByRole("dialog").getByRole("button", { name: "保存" }).click();
  await page.getByRole("dialog").waitFor({ state: "detached" });
  assert.equal(await frame.getByRole("textbox").inputValue(), "还在写");
  await settle();
  await shot("20-two-readers");

  await page.getByRole("button", { name: "看全图" }).click();
  await settle();
  assert.equal(await page.locator(".kg-reader").count(), 0);
  assert.equal(await cardBody("氮族的氧化态"), "还在写");
});

test("a card is dragged by its menu button and stays there", async () => {
  await openAt("氮族");
  await name("元素").click();
  await page.getByRole("button", { name: "看全图" }).click();
  await settle();
  const handle = (title) => canvas().getByRole("button", { name: `管理「${title}」`, exact: true });
  const grab = async (title) => {
    const at = await handle(title).boundingBox();
    const x = at.x + at.width / 2;
    const y = at.y + at.height / 2;
    await page.mouse.move(x, y);
    await page.mouse.down();
    return { x, y };
  };
  const near = (a, b) => Math.abs(a.x - b.x) < 2 && Math.abs(a.y - b.y) < 2;

  const [before, sibling] = [await box("磷"), await box("氮")];
  let at = await grab("磷");
  // Held still, it becomes a drag and no menu.
  await page.locator(".kg-trash").waitFor();
  await page.mouse.move(at.x + 60, at.y + 210, { steps: 6 });
  await shot("15-drag");
  await page.mouse.up();
  await page.locator(".kg-trash").waitFor({ state: "detached" });
  assert.equal(await page.getByRole("menu").count(), 0);
  const target = { x: before.x + 60, y: before.y + 210 };
  assert.ok(near(await box("磷"), target), "the card is where it was dropped");
  assert.ok(near(await box("氮"), sibling), "its siblings did not move");

  // A branch takes its cards along, and on the other side they grow the other way.
  at = await grab("元素");
  const center = await box("氮族");
  await page.mouse.move(center.x + center.width + 330, center.y - 160, { steps: 6 });
  await page.mouse.up();
  await settle();
  assert.ok((await box("砷")).x > (await box("元素")).x);
  const offset = async () => {
    const [a, b] = [await box("元素"), await box("氮族")];
    return { x: (a.x - b.x) / b.width, y: (a.y - b.y) / b.height };
  };
  const placed = await offset();
  await page.reload();
  await page.locator('[data-rail-tab-id="knowledge"]').click();
  await node("元素").waitFor();
  await settle();
  const again = await offset();
  assert.ok(Math.abs(placed.x - again.x) < 0.02 && Math.abs(placed.y - again.y) < 0.05);

  await page.getByRole("button", { name: "恢复自动排布" }).click();
  await settle();
  assert.ok((await box("元素")).x < (await box("氮族")).x);
  assert.equal(await page.getByRole("button", { name: "恢复自动排布" }).count(), 0);
  // A short press still opens the menu.
  await handle("元素").click();
  await page.getByRole("menu").waitFor();
});

test("the bin asks before it removes a shared card", async () => {
  await openAt("氯");
  await name("经典化合物").click();
  await settle();
  const drop = async (title) => {
    const at = await canvas().getByRole("button", { name: `管理「${title}」`, exact: true }).boundingBox();
    await page.mouse.move(at.x + 5, at.y + at.height / 2);
    await page.mouse.down();
    await page.locator(".kg-trash").waitFor();
    const bin = await page.locator(".kg-trash").boundingBox();
    await page.mouse.move(bin.x + 40, bin.y + 40, { steps: 6 });
    await shot("16-trash");
    await page.mouse.up();
  };
  const dialog = page.getByRole("dialog");
  const before = await box("PCl₅");
  await drop("PCl₅");
  await dialog.getByText("它现在还出现在").waitFor();
  await shot("17-trash-dialog");
  await dialog.getByRole("button", { name: "取消" }).click();
  await settle();
  assert.ok(Math.abs((await box("PCl₅")).x - before.x) < 2, "cancelling puts it back");

  await drop("PCl₅");
  await dialog.getByRole("button", { name: "只从这里移出" }).click();
  await node("PCl₅").waitFor({ state: "detached" });
  const { cards } = await app.get("/api/knowledge/graph");
  const id = cards.find((c) => c.title === "PCl₅").id;
  assert.ok(cards.find((c) => c.title === "磷").branches.some((b) => b.card_ids.includes(id)));

  await drop("经典化合物");
  await dialog.getByText("删除分支「经典化合物」").waitFor();
  await page.keyboard.press("Escape");
});

test("a card above can be taken out without deleting either card", async () => {
  await openAt("氮族");
  const linked = async () => {
    const { cards } = await app.get("/api/knowledge/graph");
    const id = cards.find((c) => c.title === "氮族").id;
    const upper = cards.find((c) => c.title === "主族元素");
    return upper.branches.some((b) => b.card_ids.includes(id));
  };
  const menu = () => canvas().getByRole("button", { name: "管理「主族元素」", exact: true });
  const at = await menu().boundingBox();
  await page.mouse.move(at.x + 5, at.y + at.height / 2);
  await page.mouse.down();
  await page.locator(".kg-trash").waitFor();
  const bin = await page.locator(".kg-trash").boundingBox();
  await page.mouse.move(bin.x + 40, bin.y + 40, { steps: 6 });
  await page.mouse.up();
  const dialog = page.getByRole("dialog");
  await dialog.getByText("「氮族」不再放在「主族元素」的「族」里").waitFor();
  await shot("20-trash-upper");
  assert.equal(await linked(), true);
  await dialog.getByRole("button", { name: "取消" }).click();

  await menu().click();
  await page.getByRole("menuitem", { name: "从这里移出「氮族」" }).click();
  await node("主族元素").waitFor({ state: "detached" });
  assert.equal(await linked(), false);
  await heading("氮族").waitFor();
  await showAll();
  await row("主族元素").waitFor();
});

test("with auto zoom off nothing changes the zoom, also after a restart", async () => {
  await openAt("氮族");
  const toggle = page.getByRole("switch", { name: /自动缩放/ });
  assert.equal(await toggle.getAttribute("aria-checked"), "true");
  await toggle.click();
  await name("特性").click();
  await settle();
  const before = await box("氮族的氧化态");
  const root = await box("氮族");
  await name("氮族的氧化态").click();
  await reader("氮族的氧化态").waitFor();
  await settle();
  assert.ok(Math.abs((await box("氮族")).width - root.width) < 1, "opening text kept the zoom");
  const frame = await reader("氮族的氧化态").boundingBox();
  const area = await canvas().boundingBox();
  assert.ok(frame.x >= area.x && frame.x + frame.width <= area.x + area.width);
  await shot("10-no-zoom-reader");
  await page.keyboard.press("Escape");
  await settle();
  const closed = await box("氮族的氧化态");
  assert.ok(Math.abs(closed.x - before.x) < 2 && Math.abs(closed.y - before.y) < 2);

  await page.reload();
  await page.locator('[data-rail-tab-id="knowledge"]').click();
  await heading("氮族").waitFor();
  assert.equal(await toggle.getAttribute("aria-checked"), "false");
});

test("closing text brings back the view from before it was opened", async () => {
  await openAt("氮族");
  await name("特性").click();
  await settle();
  const before = await box("氮族");
  await name("氮族的氧化态").click();
  await reader("氮族的氧化态").waitFor();
  await settle();
  await page.keyboard.press("Escape");
  await settle();
  const after = await box("氮族");
  assert.ok(Math.abs(after.x - before.x) < 2 && Math.abs(after.width - before.width) < 1);
});

test("the arrow expands a card in place and the clicked node does not jump", async () => {
  await openAt("氮族");
  await name("元素").click();
  await settle();
  const before = await node("磷").boundingBox();
  await canvas().getByRole("button", { name: "展开「磷」" }).click();
  await settle();
  const after = await node("磷").boundingBox();
  await heading("氮族").waitFor();
  assert.equal(await node("经典化合物").count(), 1);
  // A card without text of its own does the same when its name is clicked.
  await name("氮").click();
  await node("经典化合物").nth(1).waitFor();
  await heading("氮族").waitFor();
  await name("氮").click();
  await node("经典化合物").nth(1).waitFor({ state: "detached" });
  await settle();
  assert.ok(Math.abs(before.y - after.y) < 3, `moved from ${before.y} to ${after.y}`);
  const area = await canvas().boundingBox();
  const branch = await node("经典化合物").boundingBox();
  assert.ok(branch.x >= area.x && branch.x + branch.width <= area.x + area.width, "new nodes are visible");
  await shot("5-inline");

  await canvas().getByRole("button", { name: "收起「磷」" }).click();
  await node("经典化合物").waitFor({ state: "detached" });
});

test("dragging pans without clicking, and the wheel zooms", async () => {
  await openAt("氮族");
  const start = await node("元素").boundingBox();
  const x = start.x + start.width / 2;
  const y = start.y + start.height / 2;
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + 90, y + 60, { steps: 5 });
  await page.mouse.up();
  await settle();
  const moved = await node("元素").boundingBox();
  assert.ok(Math.abs(moved.x - start.x - 90) < 2 && Math.abs(moved.y - start.y - 60) < 2);
  assert.equal(await node("磷").count(), 0, "the drag did not expand the branch");

  await page.mouse.wheel(0, -100);
  await settle();
  assert.ok((await node("元素").boundingBox()).width > moved.width * 1.1);
});

test("text is edited inside the map and saved without a button", async () => {
  await openAt("磷");
  await name("特性").click();
  await name("磷的同素异形体").click();
  const frame = reader("磷的同素异形体");
  await frame.getByRole("tab", { name: "编辑" }).click();
  await shot("6-editor");
  await frame.getByRole("textbox").fill("第一次修改");
  await frame.getByRole("tab", { name: "阅读" }).click();
  await frame.getByText("第一次修改").waitFor();

  // Closing right after typing keeps the text too.
  await frame.getByRole("tab", { name: "编辑" }).click();
  await frame.getByRole("textbox").fill("**第二次修改**");
  await page.keyboard.press("Escape");
  await frame.waitFor({ state: "detached" });
  await name("磷的同素异形体").click();
  await frame.locator("strong", { hasText: "第二次修改" }).waitFor();
  assert.equal(await cardBody("磷的同素异形体"), "**第二次修改**");
});

test("text that could not be saved is still there when the card is reopened", async () => {
  await openAt("氯");
  await name("特性").click();
  await name("氯气的性质").click();
  const frame = reader("氯气的性质");
  await frame.getByRole("tab", { name: "编辑" }).click();
  const isSave = (route) => route.request().method() === "PUT";
  await page.route("**/api/knowledge/cards/*/body", (route) =>
    isSave(route) ? route.abort() : route.continue()
  );
  await frame.getByRole("textbox").fill("没存上的文字");
  await page.keyboard.press("Escape");
  await page.locator(".status-inline--error").waitFor();
  await page.unroute("**/api/knowledge/cards/*/body");

  await name("氯气的性质").click();
  await frame.getByText("没存上的文字").waitFor();
  await page.waitForTimeout(1200);
  assert.equal(await cardBody("氯气的性质"), "没存上的文字");
});

test("the same cards work for calculus, at night and in a narrow window", async () => {
  await openAt("微积分", { settings: { theme: "night" }, viewport: { width: 820, height: 640 } });
  await name("核心概念").click();
  await canvas().getByRole("button", { name: "展开「导数」" }).click();
  await page.locator('[data-kg-node="联系"]').waitFor();
  await shot("7-calculus");
  await enter("导数").click();
  await heading("导数").waitFor();
  await name("导数").click();
  await reader("导数").locator(".katex-display").waitFor();
  await shot("8-night-reader");
});

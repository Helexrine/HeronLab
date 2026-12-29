import assert from "node:assert/strict";
import { test } from "node:test";
import {
  app,
  page,
  openPage,
  node,
  name,
  reader,
  heading,
  canvas,
  row,
  branchRow,
  showAll,
  showCurrent,
  unfold,
  openRowMenu,
  enter,
  box,
  settle,
  shot,
  openAt,
  goTo,
  cardBody,
  useApp,
} from "./knowledge-shared.mjs";

useApp();

test("an empty graph offers the sample, which can be removed again", async () => {
  await openPage();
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
  for (const title of ["特性", "元素", "氢化物"]) {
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
  for (const title of ["主族的价电子构型", "同族金属性递变", "惰性电子对效应"]) {
    await node(title).waitFor();
  }
  const boxes = await Promise.all(
    (await page.locator("[data-kg-node]").all()).map((n) => n.boundingBox())
  );
  assert.equal(boxes.length, 18);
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

  // Undo puts the card back where it was.
  await page.getByText("已删除 1 张卡片").waitFor();
  await page.getByRole("button", { name: "撤销" }).click();
  await node("砹").waitFor();
  const after = (await app.get("/api/knowledge/graph")).cards;
  const halogens = after.find((c) => c.title === "卤素");
  const restored = after.find((c) => c.title === "砹");
  assert.ok(halogens.branches.some((b) => b.card_ids.includes(restored.id)));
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
  // Real hierarchy: unfold 磷's branch 经典化合物 to reach PCl₃
  await page.locator('.kg-outline [data-outline-branch="经典化合物"]').first().click();
  await row("PCl₃").locator(".side-row-main").click();
  await heading("PCl₃").waitFor();
  const selectedText = await current.innerText();
  assert.match(selectedText, /PCl₃[\s\S]*(磷、氯|氯、磷)/);
  assert.doesNotMatch(selectedText, /也在/);

  // The row under chlorine is another place of the same card in the real hierarchy.
  await unfold("卤素");
  await page.locator('.kg-outline [data-outline-branch="元素"]').last().click();
  await unfold("氯");
  await page.locator('.kg-outline [data-outline-branch="经典化合物"]').last().click();
  assert.equal(await row("PCl₃").count(), 2);
  assert.equal(await page.locator(".kg-outline .is-same").count(), 1);
  await row("PCl₃").last().locator(".side-row-main").click();
  const secondText = await current.innerText();
  assert.match(secondText, /磷、氯|氯、磷/);
  assert.doesNotMatch(secondText, /也在/);
  await shot("19-outline-all");

  // What the user opened, and the view, are kept.
  await page.reload();
  await page.locator('[data-rail-tab-id="knowledge"]').click();
  await page.locator('.kg-outline [data-outline-branch="特性"]').last().click();
  await row("氯气的性质").waitFor();

  // Folded groups open when the map moves there.
  await row("氮族").getByRole("button", { name: "收起「氮族」" }).click();
  await row("磷").waitFor({ state: "detached" });
  await goTo("磷");
  await row("磷").waitFor();

  // Empty branches appear inside their owning card in the real hierarchy.
  const { cards } = await app.get("/api/knowledge/graph");
  const pId = cards.find((c) => c.title === "磷").id;
  await app.post(`/api/knowledge/cards/${pId}/branches`, { title: "待补实验", kind: "child" });
  await page.reload();
  await page.locator('[data-rail-tab-id="knowledge"]').click();
  await page.locator('.kg-outline [data-outline-branch="待补实验"]').waitFor();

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
  await openPage();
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

test("manual merge shows notice for dedup or rename and stays silent otherwise", async () => {
  // 1. Setup cards with same parent (child vs related) and same-title different-kind branch
  const mkCard = async (title) => (await app.post("/api/knowledge/cards", { title })).card_id;
  const mkBranch = async (cid, title, kind) =>
    (await app.post(`/api/knowledge/cards/${cid}/branches`, { title, kind })).branch_id;
  const place = (body) => app.post("/api/knowledge/placements", body);

  const parentId = await mkCard("合并测试父卡");
  const srcId = await mkCard("合并源卡");
  const dstId = await mkCard("合并目标卡");
  const subId = await mkCard("合并子卡甲");

  const pChildBr = await mkBranch(parentId, "父下级", "child");
  const pRelBr = await mkBranch(parentId, "父关联", "related");
  await place({ owner_id: parentId, branch_id: pChildBr, card_id: srcId });
  await place({ owner_id: parentId, branch_id: pRelBr, card_id: dstId });

  const sBr = await mkBranch(srcId, "混合分支", "child");
  await mkBranch(dstId, "混合分支", "related");
  await place({ owner_id: srcId, branch_id: sBr, card_id: subId });

  // Clean pair with no dedup or rename
  const cleanSrcId = await mkCard("干净源卡");
  await mkCard("干净目标卡");
  assert.ok(cleanSrcId);

  await openAt("合并源卡");
  await showAll();

  await openRowMenu("合并源卡");
  await page.getByRole("menuitem", { name: "合并到…" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("合并到哪张卡片").fill("合并目标卡");
  await dialog.getByRole("button", { name: "合并", exact: true }).click();
  await dialog.waitFor({ state: "detached" });

  const notice = page.locator(".status-inline");
  await notice.waitFor();
  const text = await notice.textContent();
  assert.ok(text.includes("已合并："), `expected merge notice, got: ${text}`);
  assert.ok(text.includes("合并测试父卡") && text.includes("父关联"), `missing dedup parent info: ${text}`);
  assert.ok(text.includes("混合分支（合并源卡）"), `missing renamed branch info: ${text}`);

  // Clean merge with no dedup/rename stays silent
  await openRowMenu("干净源卡");
  await page.getByRole("menuitem", { name: "合并到…" }).click();
  await dialog.getByLabel("合并到哪张卡片").fill("干净目标卡");
  await dialog.getByRole("button", { name: "合并", exact: true }).click();
  await dialog.waitFor({ state: "detached" });
  await settle();
  assert.equal(await page.locator(".status-inline").count(), 0);
});


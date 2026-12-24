// What is confirmed without the user: seen in the review, taken back there and on a point, and switched off.
import assert from "node:assert/strict";
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { startApp, startFakeModel } from "./harness.mjs";
import { createSyllabus } from "./syllabus-seed.mjs";

const SHOTS = process.env.HERON_UI_SHOTS;
const SIZE = SHOTS ? { viewport: { width: 1180, height: 820 }, deviceScaleFactor: 2 } : {};
const KPS = [
  ["KP-1", "First principles", "The derivative is the limit of the gradient of a chord.", [211]],
  ["KP-2", "Derivatives of sin x and cos x", "d/dx sin x = cos x and d/dx cos x = −sin x, in radians.", [215]],
  ["KP-3", "Derivative of an exponential", "d/dx aˣ = aˣ ln a.", [218]],
  ["KP-4", "Derivative of ln x", "d/dx ln x = 1/x.", [219]],
];
const ITEMS = [
  "Ammonia is trigonal pyramidal.",
  "Ammonia boils at 240 K, well above phosphlne.",
  "The rate of inversion of NH3 is of the order of 109 s-1.",
  "Ammonia is a pyramidal molecule.",
];
const ANSWERS = [];

let app;
let model;
let page;
let syllabus;

async function addBook(title, text, points) {
  const book = await app.post("/api/modules/textbook/workspaces", { title, subject: "Science" });
  const source = path.join(app.dataRoot, `${book.slug}.md`);
  await writeFile(source, text, "utf-8");
  await app.post(`/api/modules/textbook/workspaces/${book.id}/book/import-local`, { file_path: source });
  if (!points) return book;
  const parsed = path.join(app.dataRoot, "data", "workspaces", "textbook", book.slug, "parsed");
  await mkdir(path.join(parsed, "kp"), { recursive: true });
  const chapters = [{ chapter_no: "9", title: "Differentiation", start_page: 209, end_page: 245, sections: [] }];
  await writeFile(path.join(parsed, "toc.json"), JSON.stringify({ chapters }), "utf-8");
  const knowledge_points = points.map(([id, name, core_statement, pages]) => ({ id, title: name, core_statement, pages }));
  await writeFile(path.join(parsed, "kp", "ch09.json"), JSON.stringify({ chapter_no: "9", knowledge_points }), "utf-8");
  return book;
}

async function finished(job) {
  for (let i = 0; i < 200; i += 1) {
    const now = await app.get(`/api/jobs/${job.id}`);
    if (now.finished_at) return now;
    await new Promise((resolve) => setTimeout(resolve, 50));
  }
  throw new Error("the job did not end");
}

before(async () => {
  model = await startFakeModel(ANSWERS);
  app = await startApp();
  const profile = await app.post("/api/global/llm-profiles", model.profile);
  await app.put("/api/modules/syllabus/settings", { mapping_profile_id: profile.id });
  const maths = await addBook("Pure Mathematics Year 2", '<a id="p0211"></a>\n\n## 9.1 First principles\n\nA chord.\n', KPS);
  const d = ["Pure", "7", "Differentiation"];
  syllabus = await createSyllabus(app, "Edexcel A Level Mathematics", [["Pure", "Pure Mathematics"]], [
    [...d, "7.1", "First principles"],
    [...d, "7.2", "Standard derivatives"],
  ]);
  const match = (kp_id, code, confident, note) => ({
    kp_id, point_id: syllabus.pointIds.get(code), role: "primary", confident, note,
  });
  ANSWERS.push(
    ["refined Knowledge Points", {
      alignments: [
        match("KP-1", "7.1", true, "定义一致"),
        match("KP-2", "7.2", true, "考纲列出的函数"),
        match("KP-3", "7.2", false, "考纲只要求 eᵏˣ"),
        match("KP-4", "7.2", true, "考纲列出的函数"),
      ],
      unassigned: [],
    }],
    ["list of self-contained items", {
      items: ITEMS.map((text) => ({ kind: "fact", text, page: 513 })),
      suspects: [
        { from: "phosphlne", to: "phosphine", page: 513, confident: true, reason: "i 读成了 l" },
        { from: "109 s-1", to: "10^9 s-1", page: 513, confident: true, reason: "丢了上标" },
      ],
    }],
    ["plan knowledge cards", { cards: [{ title: "Ammonia", items: [1, 2, 3, 4], covers: "NH3" }], reply: "" }],
    ["Assign every item", {
      assignments: [1, 2, 3, 4].map((item) => ({ item, cards: ["k1"], confident: true })),
      unassigned: [],
      duplicates: [{ items: [1, 4], type: "same", confident: true, note: "都说分子是三角锥形" }],
    }]
  );
  const units = [{ module: "textbook", kind: "chapter_point", workspace_id: maths.id, key: "9" }];
  const job = await finished(await app.post(`/api/modules/syllabus/${syllabus.id}/mappings/run`, { units }));
  assert.equal(job.message, "自动确认 3 条，待审 1 条");
});

after(async () => {
  await page?.context().close();
  await app?.stop();
  model?.close();
});

const button = (name, scope = page) => scope.getByRole("button", { name, exact: true });
const badges = (text) => page.locator(".badge", { hasText: new RegExp(`^${text}$`) });

async function shot(label, target = page) {
  if (!SHOTS) return;
  await page.mouse.move(5, 5);
  await page.waitForTimeout(500);
  await target.screenshot({ path: `${SHOTS}/${label}.png` });
}

test("the review tells automatic ones apart and takes several back", async () => {
  page = await app.openTab("syllabus", SIZE);
  await button("审核已有映射").click();
  await page.getByRole("button", { name: /7\.2 Standard derivatives/ }).click();
  await badges("自动确认").nth(1).waitFor();
  assert.equal(await badges("自动确认").count(), 2);
  await shot("4-审核页-自动确认");

  await page.getByLabel("只看自动确认的（2）").check();
  assert.equal(await page.getByText("Derivative of an exponential").count(), 0);
  await page.getByRole("checkbox", { name: /^全选/ }).check();
  await button("确认所选（2）").waitFor();
  await shot("5-只看自动确认-批量恢复");
  await button("恢复待审（2）").click();
  // With none left, everything is shown again.
  await page.getByText("Derivative of an exponential").waitFor();
  await badges("自动确认").first().waitFor({ state: "detached" });
  assert.equal(await page.getByLabel(/^只看自动确认的/).count(), 0);
  // What was taken back is not offered to the rule again.
  assert.equal(await page.getByRole("button", { name: /^按规则处理已有的/ }).count(), 0);
});

test("a point offers to confirm or take back an automatic one", async () => {
  await button("返回考纲").click();
  await page.locator(".kg-canvas").getByRole("button", { name: "进入「7 Differentiation」", exact: true }).click();
  await page.locator('[data-kg-node="7.1 First principles"] .kg-node-name').click();
  const panel = page.getByRole("region", { name: "7.1 First principles" });
  const actions = () => panel.locator(".syl-evidence-actions button").allTextContents();
  await panel.getByText("自动确认", { exact: true }).waitFor();
  assert.deepEqual((await actions()).slice(0, 2), ["确认", "恢复待审"]);
  await shot("6-考点-自动确认的按钮");
  await button("确认", panel).click();
  await panel.getByText("已确认", { exact: true }).waitFor();
  assert.deepEqual((await actions()).slice(0, 1), ["恢复待审"]);
});

test("cards: certain text, homes and repeats need nobody, the rest waits", async () => {
  await page.context().close();
  const book = await addBook("Housecroft", `<a id="p0513"></a>\n\n## 15.5 Hydrides\n\n${ITEMS.join("\n")}\n`);
  const [unit] = await app.get(`/api/materials/textbook/text_item/containers/${book.id}/units`);
  const ref = { module: "textbook", kind: "text_item", workspace_id: book.id, key: unit.key };
  await finished(
    await app.post(`/api/materials/textbook/text_item/containers/${book.id}/prepare`, { keys: [unit.key] })
  );
  const { run_id, job } = await app.post("/api/knowledge/mapping/runs", { sections: [ref] });
  await finished(job);

  page = await app.openTab("knowledge", SIZE);
  await button("从材料映射").click();
  await button("继续").first().click();
  await button("确认清单：新建 1 张，并入 0 张").click();
  // The power of ten cannot be checked against this book, so its item waits.
  await page.getByText("自动确认 3 条，待审 1 条；重复：自动确认 1 组，待审 0 组").waitFor();
  await page.getByRole("button", { name: /^Ammonia/ }).click();
  assert.equal(await badges("自动确认").count(), 3);
  await button("先核对文字").click();
  const doubt = page.locator("[data-doubt]", { hasText: "109 s-1" });
  await doubt.getByText(/改到了数字/).waitFor();
  await shot("7-知识卡片-数字改动仍待核对");
  await button("采用", doubt).click();
  await button("按规则处理已有的（1）").waitFor();
  await button("按规则处理已有的（1）").scrollIntoViewIfNeeded();
  await shot("8-按规则处理已有的");
  await button("按规则处理已有的（1）").click();
  await badges("自动确认").nth(3).waitFor();
  await button("收起").click();

  await button("看改动").first().click();
  await page.locator("[data-doubt]", { hasText: "phosphlne" }).getByText("自动确认", { exact: true }).waitFor();
  await button("收起").click();

  await button("重复 1").click();
  await badges("自动确认").first().waitFor();
  await page.locator(".map-box").getByRole("checkbox").check();
  await button("恢复待审（1）").click();
  await badges("自动确认").first().waitFor({ state: "detached" });
  const run = await app.get(`/api/knowledge/mapping/runs/${run_id}`);
  assert.deepEqual([run.duplicates[0].status, run.by_rule], ["", 0]);
});

test("the switch is on from the start and is kept", async () => {
  await button("⚙ 映射设置").click();
  await page.getByRole("dialog").getByRole("button", { name: /^3 / }).click();
  const box = page.getByLabel("有把握的自动确认");
  const dupBox = page.getByLabel("重复条目拿不准时也要我看");
  assert.equal(await box.isChecked(), true);
  assert.equal(await dupBox.isChecked(), false);
  await shot("9-映射设置-开关", page.getByRole("dialog"));
  await box.uncheck();
  await dupBox.check();
  await button("✓").click();
  await box.waitFor({ state: "detached" });
  const settings = (await app.get("/api/knowledge/mapping/settings")).settings;
  assert.equal(settings.auto_confirm, "off");
  assert.equal(settings.review_unsure_duplicates, true);
});

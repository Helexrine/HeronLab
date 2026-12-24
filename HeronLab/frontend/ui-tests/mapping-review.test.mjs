// Checking the text of an item inside the mapping review, beside the original page.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { findPython, startApp, startFakeModel } from "./harness.mjs";

const BOOK = `<a id="p0513"></a>

## 15.5 Hydrides

Ammonia is trigonal pyramidal, with an H-N-H angle of 107 degrees.
The rate of inversion of NH3 is of the order of 109 s-1.
Ammonia boils at 240 K, we11 above phosphine at 185 K.
Hydrazine is a weaker base than ammonia. Bismuthane decornposes at room temperature.
`;

const PDF_LINES = [
  "Ammonia is trigonal pyramidal, with an H-N-H angle of 107 degrees.",
  "The rate of inversion of NH3 is of the order of 10^9 s-1.",
  "Ammonia boils at 240 K, we11 above phosphine at 185 K.",
  "Hydrazine is a weaker base than ammonia. Bismuthane decornposes at room temperature.",
];

const MAKE_PDF = `
import json, sys, pymupdf
doc = pymupdf.open()
page = doc.new_page(width=420, height=360)
page.insert_text((36, 60), "15.5  Hydrides", fontsize=17, fontname="hebo")
y = 95
for line in json.loads(sys.argv[2]):
    page.insert_textbox((36, y, 390, y + 45), line, fontsize=12, fontname="tiro")
    y += 46
page.insert_text((200, 340), "513", fontsize=10, fontname="tiro")
doc.save(sys.argv[1])
`;

const ITEMS = [
  "Ammonia is trigonal pyramidal, with an H-N-H angle of 107 degrees.",
  "The rate of inversion of NH3 is of the order of 109 s-1.",
  "Ammonia boils at 240 K, we11 above phosphine at 185 K.",
  "Bismuthane decornposes at room temperature.",
];

const ANSWERS = [
  [
    "list of self-contained items",
    {
      items: ITEMS.map((text) => ({ kind: "fact", text, page: 513 })),
      suspects: [
        { from: "109 s-1", to: "10^9 s-1", page: 513, confident: true, reason: "丢了上标" },
        { from: "we11", to: "well", page: 513, confident: false, reason: "字母 l 可能读成了数字 1" },
        { from: "decornposes", to: "decomposes", page: 513, confident: false, reason: "m 可能读成了 rn" },
      ],
    },
  ],
  ["plan knowledge cards", { cards: [{ title: "Ammonia", items: [1, 2, 3], covers: "NH3" }], reply: "" }],
  [
    "Assign every item",
    {
      assignments: [1, 2, 3].map((item) => ({ item, cards: ["k1"], confident: true })),
      unassigned: [{ item: 4, reason: "不是氨" }],
    },
  ],
];

let app;
let model;
let page;

before(async () => {
  model = await startFakeModel(ANSWERS);
  app = await startApp();
  await app.post("/api/global/llm-profiles", model.profile);
  // Everything goes through the user here; auto-confirm.test.mjs has it the other way.
  await app.put("/api/knowledge/mapping/settings", { auto_confirm: "off" });
  const source = path.join(app.dataRoot, "book.md");
  const pdf = path.join(app.dataRoot, "book.pdf");
  await writeFile(source, BOOK, "utf-8");
  execFileSync(findPython(), ["-c", MAKE_PDF, pdf, JSON.stringify(PDF_LINES)]);
  const book = await app.post("/api/modules/textbook/workspaces", { title: "Housecroft", subject: "Chemistry" });
  await app.post(`/api/modules/textbook/workspaces/${book.id}/book/import-local`, { file_path: source });
  // Stands for a book that was recognized from its PDF.
  const stateFile = path.join(app.dataRoot, "data", "workspaces", "textbook", book.slug, "state.json");
  const state = JSON.parse(await readFile(stateFile, "utf-8"));
  state.book.source_file = pdf;
  state.page_offset = -512;
  await writeFile(stateFile, JSON.stringify(state), "utf-8");
});

after(async () => {
  await page?.context().close();
  await app?.stop();
  model?.close();
});

const button = (name, scope = page) => scope.getByRole("button", { name, exact: true });
const row = (text) => page.locator("tr", { has: page.getByRole("checkbox", { name: text }) });
const doubt = (text) => page.locator("[data-doubt]", { has: page.locator(".doubt-word, .doubt-hint", { hasText: text }) });

async function shot(label) {
  if (process.env.HERON_UI_SHOTS) {
    await page.waitForTimeout(400);
    await page.screenshot({ path: `${process.env.HERON_UI_SHOTS}/${label}.png` });
  }
}

test("an unsure text is checked in the review before its item can be approved", async () => {
  page = await app.openTab("textbook");
  await button("维护").first().click().catch(() => undefined);
  await page.getByLabel("15.5 Hydrides").check();
  await button("提取所选小节（1）").click();
  await page.getByText("已提取 4 条").waitFor();
  await button("映射到知识图谱").scrollIntoViewIfNeeded();
  await shot("map-to-button");
  await button("映射到知识图谱").click();
  await page.getByLabel("Housecroft 15.5 Hydrides").waitFor();
  await shot("picker");
  await button("让 AI 列卡片清单").click();
  await button("确认清单：新建 1 张，并入 0 张").click();

  // Step 3 opens on the concentrated single-page review with sidebar counts.
  await page.getByRole("button", { name: /要你看的（所有卡片合在一起）/ }).waitFor();
  await page.getByRole("button", { name: /^Ammonia/ }).getByText(/要看 \d+/).waitFor();
  await page.getByText(/文字要核对（2）/).waitFor();
  await page.locator(".map-attn-thumb .map-thumb-btn").click();
  await page.getByRole("dialog").locator(".page-image-box").first().waitFor();
  await page.keyboard.press("Escape");
  await button("下一处 ›").click();
  await page.getByText(/^2 \/ /).waitFor();

  // Clicking the card in the sidebar opens the per-card review view.
  await page.getByRole("button", { name: /^Ammonia/ }).click();
  // Sure items start out ticked; a certain correction is made and can be looked at, an unsure one waits.
  await button("批准所选（2）").waitFor();
  const boils = row(/^Ammonia boils/);
  assert.equal(await boils.getByRole("checkbox").isChecked(), false);
  await button("看改动", row(/^The rate/)).waitFor();
  assert.equal(await button("看改动", row(/^Ammonia is/)).count(), 0);

  // Ticking it all the same skips it, and says so.
  await boils.getByRole("checkbox").check();
  await button("批准所选（2）").click();
  await page.getByText("跳过了 1 条").waitFor();
  await page.getByText("已批准", { exact: true }).nth(1).waitFor();
  assert.equal(await page.getByText("已批准", { exact: true }).count(), 2);

  await button("先核对文字", boils).click();
  await doubt("we11").waitFor();
  await page.locator(".page-image-box").first().waitFor();
  await shot("checking");
  await button("采用", doubt("we11")).click();

  // Everything follows without a reload.
  const checked = row(/^Ammonia boils at 240 K, well above/);
  await checked.waitFor();
  assert.equal(await checked.getByRole("checkbox").isChecked(), true);
  await doubt("we11").getByText("已采用").waitFor();
  await button("批准所选（1）").waitFor();
  await shot("checked");

  // Taking the decision back holds the item again.
  await button("撤回", doubt("we11")).click();
  await row(/^Ammonia boils at 240 K, we11 above/).waitFor();
  assert.equal(await boils.getByRole("checkbox").isChecked(), false);
  await button("采用", doubt("we11")).click();
  await button("批准所选（1）").click();
  await page.getByText("已批准", { exact: true }).nth(2).waitFor();
  await button("收起").click();

  // An item without a home can be checked just as well.
  await button("先核对文字").click();
  const loose = page.locator("tr", { hasText: "Bismuthane" }).first();
  await page.getByLabel("选择“decornposes”").check();
  await button("采用所选的建议（1）").click();
  await loose.getByText("Bismuthane decomposes at room temperature.").waitFor();
  await button("撤回所选（1）").click();
  await loose.getByText("Bismuthane decornposes at room temperature.").waitFor();
  await button("所选保留原样（1）").click();
  await doubt("decornposes").getByText("已保留").waitFor();
  await button("收起").click();
  await button("看改动").last().waitFor();
  assert.equal(await button("先核对文字").count(), 0);

  // The textbook page shows the same decisions: they are kept with the book.
  const { containers } = await app.get("/api/materials/textbook/text_item/containers");
  const units = await app.get(`/api/materials/textbook/text_item/containers/${containers[0].id}/units`);
  assert.equal(units.find((u) => u.item_count === 4).pending, 0); // the certain one never waited
});

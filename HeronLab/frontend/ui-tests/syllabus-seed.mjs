// Made-up syllabuses with textbooks and mappings in every state, for the map tests.
import { execFileSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { findPython } from "./harness.mjs";

const REPO_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");

const SEED_MAPPINGS = `
import json, sys
from backend.core.db import get_db
from backend.core import mapping_store
syllabus_id, rows = sys.argv[1], json.loads(sys.argv[2])
mapping_store.upsert_mappings(get_db(), [
    {"source_type": "textbook_toc", "source_workspace_id": book, "source_id": f"{book}-{n}",
     "source_chapter_no": chapter, "target_type": "syllabus_point", "target_scope_id": syllabus_id,
     "target_id": point, "match_level": "coarse", "status": status,
     "evidence": {"section_label": label, "pages_str": pages}}
    for n, (book, point, status, chapter, label, pages) in enumerate(rows)
])
`;

export async function createSyllabus(app, title, parts, points) {
  const { id } = await app.post("/api/modules/syllabus", { title, subject: "Mathematics" });
  const saved = await app.put(`/api/modules/syllabus/${id}/parts`, {
    parts: parts.map(([part_code, partTitle], sort_order) => ({ part_code, title: partTitle, sort_order })),
  });
  const partIds = new Map(saved.parts.map((p) => [p.part_code, p.id]));
  const detail = await app.put(`/api/modules/syllabus/${id}`, {
    title,
    subject: "Mathematics",
    points: points.map(([partCode, topic_code, topic_title, code, pointTitle, extra = {}]) => ({
      part_id: partIds.get(partCode),
      topic_code,
      topic_title,
      code,
      title: pointTitle,
      ...extra,
    })),
  });
  const pointIds = new Map(detail.points.map((p) => [p.code, p.point_id]));
  return { id, partIds, pointIds };
}

/** `rows` are [book, point code, status, chapter, section, pages]. */
export function addMappings(app, syllabus, rows) {
  execFileSync(
    findPython(),
    ["-c", SEED_MAPPINGS, syllabus.id, JSON.stringify(rows.map(([b, code, ...rest]) => [b, syllabus.pointIds.get(code), ...rest]))],
    {
      cwd: REPO_DIR,
      env: {
        ...process.env,
        HERON_DATA_ROOT: path.join(app.dataRoot, "data"),
        HERON_POINTER_DIR: path.join(app.dataRoot, "pointer"),
        PYTHONDONTWRITEBYTECODE: "1",
      },
    }
  );
}

export function attachSyllabusPdf(app, syllabusId) {
  const script = `
import sys, pymupdf
from pathlib import Path
from backend.core.db import get_db
from backend.modules.syllabus import store
from backend.modules.syllabus.library import syllabus_dir
sid, root = sys.argv[1], Path(sys.argv[2])
pdf_path = root / f"{sid}.pdf"
doc = pymupdf.open()
for i in (1, 2):
    p = doc.new_page(width=400, height=600)
    p.insert_text((72, 100), f"Syllabus PDF Page {i}")
doc.save(str(pdf_path))
doc.close()
db = get_db()
store.update_syllabus(db, sid, source_file=str(pdf_path))
sdir = syllabus_dir(sid, db)
(sdir / "raw.md").write_text('<a id="p0001"></a>\\nExtracted text page 1\\n\\n<a id="p0002"></a>\\nExtracted text page 2\\n', encoding="utf-8")
`;
  execFileSync(findPython(), ["-c", script, syllabusId, path.join(app.dataRoot, "data")], {
    cwd: REPO_DIR,
    env: {
      ...process.env,
      HERON_DATA_ROOT: path.join(app.dataRoot, "data"),
      HERON_POINTER_DIR: path.join(app.dataRoot, "pointer"),
      PYTHONDONTWRITEBYTECODE: "1",
    },
  });
}

export async function seedSyllabus(app) {
  const books = [];
  for (const title of ["Pure Mathematics Year 2", "Advanced Calculus"]) {
    books.push((await app.post("/api/modules/textbook/workspaces", { title, subject: "Mathematics" })).id);
  }
  const [pure, calc] = books;
  const d = ["Pure", "7", "Differentiation"];
  const syllabus = await createSyllabus(
    app,
    "Edexcel A Level Mathematics",
    [
      ["Pure", "Pure Mathematics"],
      ["Stats", "Statistics"],
    ],
    [
      [...d, "7.1", "First principles", { description: "Differentiate from first principles for small positive integer powers of x.", pdf_pages: [21] }],
      [...d, "7.2", "Functions", { description: "Differentiate xⁿ, sin kx, cos kx, eᵏˣ and related sums and differences.", guidance: "Includes the use of d/dx(aᵏˣ).", pdf_pages: [21, 22] }],
      [...d, "7.3", "Tangents and normals", { description: "Apply differentiation to find gradients, tangents and normals." }],
      [...d, "7.4", "Rules", { description: "Product, quotient and chain rules." }],
      [...d, "7.4.1", "Chain rule", { parent_code: "7.4" }],
      [...d, "7.5", "Implicit functions", { description: "Differentiate simple functions defined implicitly." }],
      [...d, "7.6", "Forming differential equations", { description: "Construct simple differential equations." }],
      ["Pure", "8", "Integration", "8.2", "Definite integrals"],
      ["Pure", "8", "Integration", "8.10", "Numerical methods"],
      ["Stats", "1", "Sampling", "1.1", "Populations and samples"],
    ]
  );
  addMappings(app, syllabus, [
    [pure, "7.1", "confirmed", "9", "9.1 First principles", "pp. 210–214"],
    [calc, "7.1", "confirmed", "2", "2.1 Limits and derivatives", "pp. 31–40"],
    [pure, "7.2", "suggested", "9", "9.2 Differentiating sin x and cos x", "pp. 215–218"],
    [calc, "7.2", "stale", "2", "2.3 Standard derivatives", "pp. 44–47"],
    [pure, "7.3", "confirmed", "9", "9.6 Tangents and normals", "pp. 230–233"],
    [calc, "7.3", "suggested", "3", "3.1 Tangent lines", "pp. 60–62"],
    [pure, "7.4", "confirmed", "9", "9.3 The chain rule", "pp. 219–225"],
    [calc, "7.4", "confirmed", "2", "2.4 Rules of differentiation", "pp. 48–55"],
    [pure, "7.4.1", "suggested", "9", "9.3 The chain rule", "pp. 219–221"],
    [pure, "7.5", "suggested", "9", "9.8 Implicit differentiation", "pp. 240–244"],
    [calc, "7.5", "suggested", "3", "3.4 Implicit functions", "pp. 70–73"],
    [calc, "7.6", "rejected", "7", "7.1 Modelling with ODEs", "pp. 190–195"],
  ]);
  return syllabus;
}

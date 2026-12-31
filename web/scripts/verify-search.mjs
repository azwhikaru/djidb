import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import ts from "typescript";

const searchPath = path.resolve(import.meta.dirname, "../src/utils/search.ts");
const source = fs.readFileSync(searchPath, "utf-8");
const { outputText } = ts.transpileModule(source, {
  compilerOptions: {
    module: ts.ModuleKind.ESNext,
    target: ts.ScriptTarget.ES2022,
  },
});

const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "djidb-search-test-"));
const modPath = path.join(tmpDir, "search.mjs");
fs.writeFileSync(modPath, outputText, "utf-8");

try {
  const { matchesProduct } = await import(`file://${modPath.replace(/\\/g, "/")}`);
  const catalogPath = path.resolve(import.meta.dirname, "../public/data/catalog.json");
  const catalog = JSON.parse(fs.readFileSync(catalogPath, "utf-8"));

  const idsFor = (q) => catalog.products.filter((p) => matchesProduct(p, q)).map((p) => p.id);

  assert.deepEqual(idsFor("Mavic 4 Pro"), ["wa341"], "Mavic 4 Pro should match ONLY wa341");
  const mini4 = idsFor("Mini 4");
  assert.ok(mini4.includes("wa140") && mini4.includes("wa1617"), `Mini 4 missing expected: ${mini4}`);
  assert.ok(!mini4.includes("wm161"), `Mini 4 should not match wm161: ${mini4}`);
  assert.deepEqual(idsFor("wm240"), ["wm240"], "wm240 should match wm240");
  assert.deepEqual(idsFor("M3E"), ["wm265e"], "M3E should match wm265e");
  const goggles2 = idsFor("Goggles 2");
  assert.ok(goggles2.includes("zv900"), `Goggles 2 should include zv900: ${goggles2}`);
  assert.ok(!goggles2.includes("zv902"), `Goggles 2 should not include zv902: ${goggles2}`);

  console.log("SEARCH OK:", {
    "Mavic 4 Pro": idsFor("Mavic 4 Pro"),
    "Mini 4": mini4,
    wm240: idsFor("wm240"),
    M3E: idsFor("M3E"),
    "Goggles 2": goggles2,
  });
} finally {
  fs.rmSync(tmpDir, { recursive: true, force: true });
}

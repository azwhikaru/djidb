import fs from "node:fs";
import path from "node:path";
import os from "node:os";
import { execFileSync } from "node:child_process";
import ts from "typescript";

const tarPackerPath = path.resolve(import.meta.dirname, "../src/utils/tarPacker.ts");
const source = fs.readFileSync(tarPackerPath, "utf-8");
const { outputText } = ts.transpileModule(source, {
  compilerOptions: {
    module: ts.ModuleKind.ESNext,
    target: ts.ScriptTarget.ES2022,
  },
});

const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "djidb-tar-test-"));
const modPath = path.join(tmpDir, "tarPacker.mjs");
const tarPath = path.join(tmpDir, "sample.bin");
fs.writeFileSync(modPath, outputText, "utf-8");

try {
  const mod = await import(`file://${modPath.replace(/\\/g, "/")}`);
  const entries = [
    { name: "wa140_0000_v01.00.1000_20250513.pro.cfg.sig", data: Buffer.from("<?xml version=\"1.0\"?><dji/>") },
    { name: "wa140_1200_v01.26.00.12_20231027.pro.fw.sig", data: Buffer.alloc(1024, 0x42) },
    { name: "wa140_0802_v10.00.00.01_20250501.pro.fw.sig", data: Buffer.from("hello-firmware-bytes-12345") },
  ];

  const chunks = [];
  for (const e of entries) {
    chunks.push(mod.buildUstarHeader(e.name, e.data.length, 1747100000));
    chunks.push(e.data);
    const pad = mod.buildTarPadding(e.data.length);
    if (pad.length > 0) chunks.push(pad);
  }
  chunks.push(mod.buildTarTrailer());

  const totalLen = chunks.reduce((s, c) => s + c.length, 0);
  const out = Buffer.alloc(totalLen);
  let offset = 0;
  for (const c of chunks) {
    out.set(c, offset);
    offset += c.length;
  }
  fs.writeFileSync(tarPath, out);

  const pyCheck = `
import tarfile, sys
with tarfile.open(sys.argv[1], 'r:') as tf:
    members = tf.getmembers()
    assert len(members) == 3, f'expected 3 members, got {len(members)}'
    assert members[0].name == 'wa140_0000_v01.00.1000_20250513.pro.cfg.sig'
    assert tf.extractfile(members[0]).read() == b'<?xml version="1.0"?><dji/>'
    assert members[1].name == 'wa140_1200_v01.26.00.12_20231027.pro.fw.sig'
    assert tf.extractfile(members[1]).read() == b'\\x42' * 1024
    assert members[2].name == 'wa140_0802_v10.00.00.01_20250501.pro.fw.sig'
    assert tf.extractfile(members[2]).read() == b'hello-firmware-bytes-12345'
print('TAR OK:', [m.name for m in members])
`;
  const result = execFileSync("python", ["-c", pyCheck, tarPath], { encoding: "utf-8" });
  console.log(result.trim());
} finally {
  fs.rmSync(tmpDir, { recursive: true, force: true });
}

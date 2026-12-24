import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { decide } from "./api-image-guard.mjs";

const digest = `sha256:${"a".repeat(64)}`;
const script = fileURLToPath(new URL("./api-image-guard.mjs", import.meta.url));
const workflow = readFileSync(
  new URL("../.github/workflows/deploy-production.yml", import.meta.url),
  "utf8",
);

test("stock images are updated", () => {
  for (const image of [
    "ghcr.io/saleor/saleor:3.23.36",
    `ghcr.io/saleor/saleor@${digest}`,
    `ghcr.io/saleor/saleor:3.23@${digest}`,
    "ghcr.io/saleor/saleor",
    "ghcr.io/saleor/saleor:3.23.36\n",
  ]) {
    assert.equal(decide(image), "update", image);
  }
});

test("everything else is left alone", () => {
  for (const image of [
    "ghcr.io/example/custom-api:1.0",
    `ghcr.io/example/custom-api@${digest}`,
    "registry.example.com/saleor/saleor:3.23.36",
    "ghcr.io/saleor/saleor-dashboard:3.23.39",
    "ghcr.io/saleor/saleorx:1",
    "ghcr.io/saleor/saleor/custom:1",
    "ghcr.io/saleor/saleor:1\nghcr.io/example/custom-api:1",
    "",
    "   ",
    undefined,
  ]) {
    assert.equal(decide(image), "skip", String(image));
  }
});

test("the override applies the stock image regardless", () => {
  assert.equal(decide("ghcr.io/example/custom-api:1.0", { force: true }), "update");
  assert.equal(decide("", { force: true }), "update");
});

function run(image, force) {
  const dir = mkdtempSync(join(tmpdir(), "api-image-guard-"));
  try {
    const output = join(dir, "output");
    const summary = join(dir, "summary");
    const result = spawnSync(process.execPath, [script, "--stdin"], {
      input: image,
      encoding: "utf8",
      env: { GITHUB_OUTPUT: output, GITHUB_STEP_SUMMARY: summary, FORCE_STOCK_API_IMAGE: force },
    });
    assert.equal(result.status, 0, result.stderr);
    const read = (path) => {
      try {
        return readFileSync(path, "utf8");
      } catch {
        return "";
      }
    };
    return { stdout: result.stdout, output: read(output), summary: read(summary) };
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}

test("CLI reports a skip without printing the image", () => {
  const { stdout, output, summary } = run("ghcr.io/example/custom-api:1.0\n", "false");
  assert.equal(output, "action=skip\n");
  assert.match(stdout, /::warning::saleor-api runs a custom image; it was left unchanged/);
  assert.match(summary, /left unchanged/);
  assert.doesNotMatch(stdout + summary, /custom-api/);
});

test("CLI honours the override", () => {
  assert.equal(run("ghcr.io/example/custom-api:1.0", "true").output, "action=update\n");
});

test("the workflow gates the saleor-api update on the guard", () => {
  const steps = workflow.split(/^ {6}- name: /m);
  const names = steps.map((step) => step.split("\n")[0]);
  const check = names.indexOf("Check current saleor-api image");
  const update = names.indexOf("Update saleor-api image");
  assert.ok(check > 0 && check < update, "check step must run before the update");
  assert.match(steps[check], /set -euo pipefail/);
  assert.match(steps[check], /api-image-guard\.mjs --stdin/);
  assert.match(steps[update], /if: steps\.api_image\.outputs\.action == 'update'/);
  const apiUpdates = steps.filter((step) =>
    /az containerapp update \\\n\s+--name saleor-api /.test(step),
  );
  assert.equal(apiUpdates.length, 1, "saleor-api must be updated by the guarded step only");
});

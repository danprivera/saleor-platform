// Guards the production deploy against replacing a custom saleor-api image
// with the stock one. Reads the current image on stdin and writes
// action=update or action=skip. It never prints the image reference, because
// workflow logs of a public repository are public.
import { appendFileSync, readFileSync, realpathSync } from "node:fs";
import { fileURLToPath } from "node:url";

// Exactly the stock repository, with an optional tag and/or digest.
const STOCK_IMAGE =
  /^ghcr\.io\/saleor\/saleor(?::\w[\w.-]{0,127})?(?:@sha256:[0-9a-f]{64})?$/;

/** Anything that is not provably stock, including empty or unknown, is left alone. */
export function decide(currentImage, { force = false } = {}) {
  if (force) return "update";
  return STOCK_IMAGE.test(String(currentImage ?? "").trim()) ? "update" : "skip";
}

function main(argv, env) {
  if (!argv.includes("--stdin")) {
    console.error("usage: <image reference> | node scripts/api-image-guard.mjs --stdin");
    process.exit(2);
  }
  const force = env.FORCE_STOCK_API_IMAGE === "true";
  const action = decide(readFileSync(0, "utf8"), { force });
  console.log(`action=${action}`);
  if (env.GITHUB_OUTPUT) appendFileSync(env.GITHUB_OUTPUT, `action=${action}\n`);
  if (action === "skip") {
    const notice =
      "saleor-api runs a custom image; it was left unchanged. Update it through its own pipeline.";
    console.log(`::warning::${notice}`);
    if (env.GITHUB_STEP_SUMMARY) appendFileSync(env.GITHUB_STEP_SUMMARY, `${notice}\n`);
  }
}

if (process.argv[1] && realpathSync(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main(process.argv.slice(2), process.env);
}

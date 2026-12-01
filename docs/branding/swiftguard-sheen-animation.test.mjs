import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import recipe from "./swiftguard-sheen-animation.mjs";

// The fixture URL is fixed relative to this test module.
// eslint-disable-next-line security/detect-non-literal-fs-filename
const sourceSvg = readFileSync(
  new URL("./swiftguard-logo.svg", import.meta.url),
  "utf8",
);

test("renders the expected animated overlay", () => {
  const svg = recipe.renderFrame({ sourceSvg, timeSeconds: 1 });
  assert.match(svg, /width="540" height="540"/);
  assert.match(svg, /x1="0\.00000" y1="0" x2="150\.00000"/);
  assert.match(svg, /stop-opacity="0\.27500"/);
  assert.ok(svg.indexOf('fill="url(#motion-sheen)"') < svg.indexOf('d="M200 253 V232'));
});

test("rejects foreign SVG and nonnumeric frame times", () => {
  assert.throws(() => recipe.renderFrame({
    // eslint-disable-next-line xss/no-mixed-html -- Deliberately hostile test input, never rendered.
    sourceSvg: sourceSvg.replace("</svg>", "<script>unsafe</script></svg>"),
    timeSeconds: 1,
  }));
  for (const timeSeconds of [NaN, Infinity, "1", null, {}]) {
    assert.throws(() => recipe.renderFrame({ sourceSvg, timeSeconds }));
  }
});

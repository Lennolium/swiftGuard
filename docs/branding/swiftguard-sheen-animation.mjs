import { readFileSync } from "node:fs";

// The URL is fixed relative to this module, not supplied by the caller.
// eslint-disable-next-line security/detect-non-literal-fs-filename
const trustedSourceSvg = readFileSync(
  new URL("./swiftguard-logo.svg", import.meta.url),
  "utf8",
);

export default {
  schemaVersion: 1,
  source: "docs/branding/swiftguard-logo.svg",
  staticOutput: "docs/branding/swiftguard-sheen-static.png",
  animatedOutput: "docs/branding/swiftguard-sheen-animated.gif",
  width: 540,
  height: 540,
  fps: 24,
  frameCount: 96,
  gifMaxColors: 256,
  preserveTransparency: true,
  renderFrame({ sourceSvg, timeSeconds }) {
    if (sourceSvg !== trustedSourceSvg || !Number.isFinite(timeSeconds)) {
      throw new Error("Expected the local logo and a finite frame time");
    }
    // eslint-disable-next-line xss/no-mixed-html -- Fixed SVG geometry marker, not user HTML.
    const lock = '<path d="M200 253 V232';
    const dimensions = 'width="180" height="180"';
    if (!sourceSvg.includes(lock) || !sourceSvg.includes(dimensions)) {
      throw new Error("The expected icon geometry or dimensions are missing");
    }
    const phase = timeSeconds / 4;
    const x = -220 + 880 * phase;
    const opacity = 0.55 * Math.sin(Math.PI * phase) ** 2;
    const gradient = `<linearGradient id="motion-sheen" gradientUnits="userSpaceOnUse" x1="${x.toFixed(5)}" y1="0" x2="${(x + 150).toFixed(5)}" y2="0"><stop offset="0" stop-color="#ffffff" stop-opacity="0"/><stop offset="0.5" stop-color="#ffffff" stop-opacity="${opacity.toFixed(5)}"/><stop offset="1" stop-color="#ffffff" stop-opacity="0"/></linearGradient>`;
    // eslint-disable-next-line xss/no-mixed-html -- Fixed SVG overlay; no external markup.
    const sheen = '<rect x="89" y="154" width="298" height="209.28" rx="34" fill="url(#motion-sheen)"/>';
    // eslint-disable-next-line xss/no-mixed-html -- Trusted SVG with fixed markup and finite numeric coordinates.
    return sourceSvg
      .replace(dimensions, 'width="540" height="540"')
      // eslint-disable-next-line xss/no-mixed-html -- Insert a generated SVG gradient into the trusted logo.
      .replace("</defs>", `${gradient}</defs>`)
      // eslint-disable-next-line xss/no-mixed-html -- Insert the fixed overlay before the lock path.
      .replace(lock, `${sheen}\n    ${lock}`);
  },
};

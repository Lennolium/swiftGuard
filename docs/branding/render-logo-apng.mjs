import { execFileSync } from "node:child_process";
import {
  constants, copyFileSync, existsSync, mkdtempSync, readFileSync,
  rmdirSync, unlinkSync, writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const directory = dirname(fileURLToPath(import.meta.url));
const { default: recipe } = await import(
  pathToFileURL(join(directory, "swiftguard-sheen-animation.mjs"))
);
const sourceSvg = readFileSync(join(directory, "swiftguard-logo.svg"), "utf8");
const temporaryDirectory = mkdtempSync(join(tmpdir(), "swiftguard-logo-"));
const stagedOutput = join(temporaryDirectory, "animation.png");
try {
  for (let frameIndex = 0; frameIndex < recipe.frameCount; frameIndex++) {
    const svg = recipe.renderFrame({
      sourceSvg,
      frameIndex,
      timeSeconds: frameIndex / recipe.fps,
      width: recipe.width,
      height: recipe.height,
      fps: recipe.fps,
      frameCount: recipe.frameCount,
    });
    const frame = join(temporaryDirectory, String(frameIndex).padStart(3, "0"));
    writeFileSync(`${frame}.svg`, svg);
    execFileSync("rsvg-convert", ["-o", `${frame}.png`, `${frame}.svg`]);
  }
  execFileSync("ffmpeg", [
    "-v", "error", "-framerate", String(recipe.fps),
    "-i", join(temporaryDirectory, "%03d.png"),
    "-plays", "0", "-map_metadata", "-1", "-f", "apng", stagedOutput,
  ]);
  const png = readFileSync(stagedOutput);
  const chunks = [png.subarray(0, 8)];
  for (let offset = 8; offset < png.length;) {
    const end = offset + png.readUInt32BE(offset) + 12;
    if (end > png.length) throw new Error("Truncated PNG chunk");
    if (png.toString("ascii", offset + 4, offset + 8) !== "pHYs") {
      chunks.push(png.subarray(offset, end));
    }
    offset = end;
  }
  writeFileSync(stagedOutput, Buffer.concat(chunks));
  copyFileSync(
    stagedOutput,
    join(directory, "swiftguard-sheen-hd.png"),
    constants.COPYFILE_EXCL,
  );
} finally {
  for (let frameIndex = 0; frameIndex < recipe.frameCount; frameIndex++) {
    const frame = join(temporaryDirectory, String(frameIndex).padStart(3, "0"));
    for (const suffix of [".svg", ".png"]) {
      if (existsSync(frame + suffix)) unlinkSync(frame + suffix);
    }
  }
  if (existsSync(stagedOutput)) unlinkSync(stagedOutput);
  rmdirSync(temporaryDirectory);
}

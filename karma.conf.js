import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import karmaChromeLauncher from "karma-chrome-launcher";
import karmaCoverage from "karma-coverage";
import karmaQunit from "karma-qunit";
import karmaSourcemapLoader from "karma-sourcemap-loader";

const importMapPath = new URL("./staticfiles/esm/importmap.json", import.meta.url);
if (!fs.existsSync(importMapPath)) {
  throw new Error(
    "staticfiles/esm/importmap.json is missing. Run pnpm run build first.",
  );
}

const generated = JSON.parse(fs.readFileSync(importMapPath, "utf8"));
const importPrefix = "/base/staticfiles/esm/";
const imports = Object.fromEntries(
  Object.entries(generated.imports).map(([specifier, url]) => [
    specifier,
    url.startsWith("./") ? `${importPrefix}${url.slice(2)}` : url,
  ]),
);

const contextTemplate = fs.readFileSync(
  new URL("./tests/js/karma.context", import.meta.url),
  "utf8",
);
const contextFile = path.join(os.tmpdir(), `relay-karma-context-${process.pid}.html`);
fs.writeFileSync(
  contextFile,
  contextTemplate.replace("%IMPORTMAP%", JSON.stringify({ imports }, null, 2)),
);
process.once("exit", () => fs.rmSync(contextFile, { force: true }));

export default function (config) {
  config.set({
    frameworks: ["qunit"],
    plugins: [karmaChromeLauncher, karmaCoverage, karmaQunit, karmaSourcemapLoader],
    files: [
      {
        pattern: "tests/js/**/*.test.js",
        type: "module",
        included: true,
        served: true,
        watched: false,
      },
      {
        pattern: "staticfiles/esm/**/*.js",
        included: false,
        served: true,
        watched: false,
      },
      {
        pattern: "staticfiles/esm/node_modules/.pnpm/**/*.js",
        included: false,
        served: true,
        watched: false,
      },
      {
        pattern: "staticfiles/esm/**/*.map",
        included: false,
        served: true,
        watched: false,
      },
      {
        pattern: "staticfiles/esm/node_modules/.pnpm/**/*.map",
        included: false,
        served: true,
        watched: false,
      },
      {
        pattern: "tests/js/karma-loaded.js",
        included: false,
        served: true,
        watched: false,
      },
    ],
    customContextFile: contextFile,
    preprocessors: {
      // Cover first-party bundles, but not the generated node_modules bundles.
      "staticfiles/esm/!(node_modules)/**/*.js": ["sourcemap", "coverage"],
    },
    coverageReporter: {
      dir: "coverage-js",
      reporters: [
        { type: "text" },
        { type: "lcovonly", subdir: ".", file: "lcov.info" },
      ],
      instrumenterOptions: {
        istanbul: { esModules: true, noCompact: true },
      },
    },
    reporters: ["progress", "coverage"],
    browsers: [process.env.CI ? "ChromeHeadlessCI" : "ChromeHeadless"],
    customLaunchers: {
      ChromeHeadlessCI: {
        base: "ChromeHeadless",
        flags: ["--no-sandbox", "--disable-dev-shm-usage"],
      },
    },
    singleRun: true,
    autoWatch: false,
  });
}

import fs from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromeLauncher } from "@web/test-runner-chrome";

const rootDir = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(import.meta.url);

const importMapPath = path.join(rootDir, "staticfiles/esm/importmap.json");
if (!fs.existsSync(importMapPath)) {
  throw new Error(
    "staticfiles/esm/importmap.json is missing. Run pnpm run build first.",
  );
}

const generated = JSON.parse(fs.readFileSync(importMapPath, "utf8"));

function servedUrl(filePath) {
  return `/${path.relative(rootDir, filePath).split(path.sep).join("/")}`;
}

const imports = Object.fromEntries(
  Object.entries(generated.imports).map(([specifier, url]) => [
    specifier,
    url.startsWith("./")
      ? servedUrl(path.join(rootDir, "staticfiles/esm", url.slice(2)))
      : url,
  ]),
);

// Dependencies the tests and the framework load directly, which esimport leaves out.
const qunitRoot = path.dirname(path.dirname(require.resolve("qunit")));
imports.qunit = servedUrl(path.join(qunitRoot, "qunit/esm/qunit.module.js"));
imports["@web/test-runner-core/browser/session.js"] = servedUrl(
  require.resolve("@web/test-runner-core/browser/session.js"),
);

const importMap = `<script type="importmap">${JSON.stringify({ imports })}</script>`;

// The runner injects a module script at the start of head, so the map goes in front of it.
const importMapPlugin = {
  name: "relay-import-map",
  transform(context) {
    if (context.path === "/" && context.response.is("html")) {
      context.body = context.body.replace("<head>", `<head>${importMap}`);
    }
  },
};

export default {
  rootDir,
  files: ["tests/js/**/*.test.js"],
  plugins: [importMapPlugin],
  testFramework: { path: path.join(rootDir, "tests/js/qunit.js") },
  testRunnerHtml: (testFrameworkImport) => `<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8">
    <title>relay JavaScript tests</title>
  </head>
  <body>
    <div id="qunit"></div>
    <div id="qunit-fixture"></div>
    <script type="module" src="${testFrameworkImport}"></script>
  </body>
</html>`,
  browsers: [
    chromeLauncher({
      launchOptions: process.env.CI
        ? { args: ["--no-sandbox", "--disable-dev-shm-usage"] }
        : {},
    }),
  ],
  coverage: true,
  coverageConfig: {
    include: [
      "staticfiles/esm/root/**",
      "staticfiles/esm/abstract/**",
      "staticfiles/esm/services/**",
    ],
    exclude: ["staticfiles/esm/node_modules/**"],
    reportDir: "coverage-js",
    reporters: ["text", "lcovonly"],
  },
};

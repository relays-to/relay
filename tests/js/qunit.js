import {
  getConfig,
  sessionFinished,
  sessionStarted,
} from "@web/test-runner-core/browser/session.js";
import QUnit from "qunit";

const { testFile } = await getConfig();
const testResults = [];
const errors = [];

function toError(failure) {
  return {
    message: failure.message ?? "Test failed",
    name: failure.name,
    stack: failure.stack,
    expected: failure.expected === undefined ? undefined : String(failure.expected),
    actual: failure.actual === undefined ? undefined : String(failure.actual),
  };
}

QUnit.config.autostart = false;

QUnit.on("testEnd", (test) => {
  testResults.push({
    name: test.fullName.join(" > "),
    passed: test.status === "passed" || test.status === "todo",
    skipped: test.status === "skipped",
    duration: test.runtime,
    error: test.errors.length ? toError(test.errors[0]) : undefined,
  });
});

QUnit.on("error", (error) => {
  errors.push({
    message: error?.message ?? String(error),
    name: error?.name,
    stack: error?.stack,
  });
});

QUnit.on("runEnd", (run) => {
  sessionFinished({
    passed: run.status === "passed" && errors.length === 0,
    errors,
    testResults: { name: testFile, suites: [], tests: testResults },
  });
});

await sessionStarted();

try {
  await import(testFile);
} catch (error) {
  errors.push({
    message: error.message,
    name: error.name,
    stack: error.stack,
  });
}

QUnit.start();

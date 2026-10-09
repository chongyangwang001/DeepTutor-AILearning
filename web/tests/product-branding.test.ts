import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import test from "node:test";

const root = path.resolve(process.cwd(), "..");
const read = (file: string) => readFileSync(path.join(root, file), "utf8");

test("ailearning package names agree without changing engine imports", () => {
  const pkg = JSON.parse(read("web/package.json"));
  const lock = JSON.parse(read("web/package-lock.json"));
  assert.equal(pkg.name, "ailearning-web");
  assert.equal(lock.name, pkg.name);
  assert.equal(lock.packages[""].name, pkg.name);
  const project = read("pyproject.toml");
  assert.match(project, /name = "ailearning"/);
  assert.match(project, /ailearning = "deeptutor_cli.main:main"/);
  assert.doesNotMatch(project, /^\s*"deeptutor\[/m);
});

test("launcher and application share the new health-check branding", () => {
  const launcher = read("scripts/start-ailearning.ps1");
  assert.match(launcher, /Welcome to ailearning API/);
  assert.match(launcher, /-ExpectedText 'ailearning'/);
  assert.match(read("deeptutor/api/main.py"), /Welcome to ailearning API/);
  assert.match(read("web/app/layout.tsx"), /title: "ailearning"/);
  assert.match(read("web/app/campus/page.tsx"), /ailearning/);
  assert.match(read("启动ailearning.bat"), /start-ailearning\.ps1/);
});

test("prebuilt deployments require the operator's own image", () => {
  for (const file of ["compose.yaml", "docker-compose.ghcr.yml"]) {
    const config = read(file);
    assert.match(config, /image: \$\{AILEARNING_IMAGE:\?/);
    assert.doesNotMatch(config, /image: ghcr\.io\/hkuds\/deeptutor/);
  }
  const ignore = read(".dockerignore");
  for (const entry of ["data/", "config/commercial.ps1", "*.master.key"]) {
    assert.ok(ignore.split(/\r?\n/).includes(entry));
  }
});

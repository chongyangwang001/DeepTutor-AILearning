import assert from "node:assert/strict";
import net from "node:net";
import { once } from "node:events";
import { test } from "node:test";
import { parseDevArgs, probePort, resolvePort } from "./dev-port.mjs";

test("skips Windows reserved ports and occupied ports on the requested host", async () => {
  const tried = [];
  const result = await resolvePort(3782, "0.0.0.0", { probe: async (port, host) => {
    tried.push([port, host]);
    if (port < 3784) throw Object.assign(new Error(), { code: port === 3782 ? "EACCES" : "EADDRINUSE" });
    return port;
  } });
  assert.equal(result, 3784);
  assert.deepEqual(tried, [[3782, "0.0.0.0"], [3783, "0.0.0.0"], [3784, "0.0.0.0"]]);
});

test("does not silently change a URL already selected by the parent launcher", async () => {
  await assert.rejects(resolvePort(4007, "0.0.0.0", { strict: true, probe: async () => {
    throw Object.assign(new Error(), { code: "EADDRINUSE" });
  } }), /4007.*EADDRINUSE/);
});

test("bounds retries and preserves unrelated errors", async () => {
  await assert.rejects(resolvePort(65535, undefined, { probe: async () => {
    throw Object.assign(new Error(), { code: "EACCES" });
  } }), /65535.*EACCES/);
  const failure = Object.assign(new Error("invalid host"), { code: "EADDRNOTAVAIL" });
  await assert.rejects(resolvePort(3782, "invalid", { probe: async () => { throw failure; } }), error => error === failure);
});

test("normalizes Next port/hostname options without changing other flags", () => {
  assert.deepEqual(parseDevArgs(["--port=3782", "--hostname", "0.0.0.0", "--turbopack"]), {
    port: 3782, host: "0.0.0.0", forwarded: ["--turbopack"],
  });
  assert.equal(parseDevArgs(["-p", "4007", "-H=127.0.0.1"]).host, "127.0.0.1");
  assert.equal(parseDevArgs([], "4007").port, 4007);
  assert.throws(() => parseDevArgs(["--port"]), /缺少参数/);
  assert.throws(() => parseDevArgs(["--port=NaN"]), /整数/);
});

test("real bind probe detects an occupied socket and releases a successful probe", async () => {
  const held = net.createServer().listen(0, "127.0.0.1");
  await once(held, "listening");
  try {
    await assert.rejects(probePort(held.address().port, "127.0.0.1"), { code: "EADDRINUSE" });
    const available = await probePort(0, "127.0.0.1");
    assert.equal(await probePort(available, "127.0.0.1"), available);
  } finally {
    await new Promise(resolve => held.close(resolve));
  }
});

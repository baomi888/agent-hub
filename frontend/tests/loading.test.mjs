import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import ts from "typescript";

function load(filename, require = () => ({}), extras = {}) {
  const source = readFileSync(new URL(filename, import.meta.url), "utf8");
  const { outputText } = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  });
  const exports = {};
  const listeners = new Map();
  runInNewContext(outputText, { exports, require, ...extras, window: {
    addEventListener: (name, handler) => listeners.set(name, handler),
  } });
  return { ...exports, listeners };
}
const deferred = () => {
  let resolve;
  const promise = new Promise(r => { resolve = r; });
  return { promise, resolve };
};

test("catalog snapshots expire and never cross account boundaries", () => {
  let now = 1000;
  const cache = load("../src/lib/librarySnapshot.ts", undefined, { Date: { now: () => now } });
  const value = { mine: ["private-a"] };
  cache.writeLibrarySnapshot("plaza", "user-a", value);
  assert.equal(cache.readLibrarySnapshot("plaza", "user-a"), value);
  assert.equal(cache.readLibrarySnapshot("plaza", "user-b"), null);
  assert.equal(cache.readLibrarySnapshot("plaza", null), null);
  now += 5 * 60 * 1000 + 1;
  assert.equal(cache.readLibrarySnapshot("plaza", "user-a"), null);
});

function authHarness(api, cache) {
  return load("../src/lib/authStore.ts", name => {
    if (name === "@/lib/api") return { api, AUTHORIZED_EVENT: "auth", UNAUTHORIZED_EVENT: "unauth" };
    if (name === "@/lib/librarySnapshot") return cache;
    return { resetCampusLocal() {}, clearAllDrafts() {} };
  });
}

test("slow signup configuration does not block an authenticated page", async () => {
  const config = deferred();
  const cache = load("../src/lib/librarySnapshot.ts");
  const auth = authHarness({ authConfig: () => config.promise, me: async () => ({ user: { id: "a" } }) }, cache);
  await auth.refreshAuth();
  assert.equal(auth.getAuthSnapshot().loading, false);
  assert.equal(auth.getAuthSnapshot().me.user.id, "a");
  config.resolve({ allow_signup: false });
  await Promise.resolve();
  assert.equal(auth.getAuthSnapshot().allowSignup, false);
});

test("logout clears cached private lists and late auth responses cannot restore them", async () => {
  const slowMe = deferred();
  const cache = load("../src/lib/librarySnapshot.ts");
  let calls = 0;
  const auth = authHarness({
    authConfig: async () => ({ allow_signup: true }),
    me: () => calls++ === 0 ? Promise.resolve({ user: { id: "a" } }) : slowMe.promise,
    logout: async () => {},
  }, cache);
  await auth.refreshAuth();
  cache.writeLibrarySnapshot("plaza", "a", { mine: ["private-a"] });
  const pending = auth.refreshAuth();
  await auth.logout();
  slowMe.resolve({ user: { id: "a" } });
  await pending;
  assert.equal(auth.getAuthSnapshot().me, null);
  assert.equal(cache.readLibrarySnapshot("plaza", "a"), null);
});

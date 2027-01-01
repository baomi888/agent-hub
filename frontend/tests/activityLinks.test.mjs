import assert from "node:assert/strict";
import test from "node:test";
import {
  parseInvite,
  loginDestination,
  rememberActivity,
  takeActivity,
  scanId,
} from "../src/lib/activityLinks.ts";

const id = "a".repeat(32);
const path = "/activities/" + id;
const values = new Map();
const storage = {
  getItem: (key) => values.get(key),
  setItem: (key, value) => values.set(key, value),
  removeItem: (key) => values.delete(key),
};
Object.defineProperty(globalThis, "sessionStorage", { value: storage });

test("登录只带回活动编号和合法渠道，拒绝外站、路径穿越及表单字段", () => {
  assert.equal(loginDestination("?next=https://example.org"), "/");
  assert.equal(loginDestination("?activity=%2F%2Fexample.org"), "/");
  assert.equal(loginDestination("?activity=" + id + "%2F.."), "/");
  assert.equal(loginDestination("?activity=" + id + "&channel=%2Flogin"), path);
  assert.equal(loginDestination("?activity=" + id + "&channel=group&contact=demo"), path + "?channel=group");
  assert.equal(loginDestination("?activity=" + id + "&view=channels"), path + "/channels");
});

test("OAuth 回跳只能消费一次，过期或被改成站外链接时丢弃", () => {
  globalThis.location = { search: "?activity=" + id + "&channel=poster" };
  rememberActivity();
  assert.equal(takeActivity(), path + "?channel=poster");
  assert.equal(takeActivity(), null);
  values.set("recruit.oauth", "1:" + path);
  assert.equal(takeActivity(), null);
  values.set("recruit.oauth", Date.now() + "://example.org");
  assert.equal(takeActivity(), null);
});

test("同一浏览器按活动复用匿名事件编号，切换渠道或标签页也不重复", () => {
  const browser = new Map();
  globalThis.localStorage = {
    getItem: (key) => browser.get(key) ?? null,
    setItem: (key, value) => browser.set(key, value),
  };
  assert.equal(scanId(id, "poster", "first"), "first");
  assert.equal(scanId(id, "poster", "retry"), "first");
  values.clear();
  assert.equal(scanId(id, "group", "second"), "first");
  assert.equal(scanId("b".repeat(32), "group", "other"), "other");
});

test("邀请链接限定站内空间，授权返回后只读取一次", () => {
  const code = "a".repeat(32);
  const hash = "#air/" + code;
  assert.deepEqual(parseInvite(hash), { space: "air", code });
  assert.equal(parseInvite("#../" + code), null);
  assert.equal(parseInvite(hash + "?contact=x"), null);
  globalThis.location = { pathname: "/spaces/invite", hash, search: "" };
  rememberActivity();
  assert.equal(takeActivity(), "/spaces/invite" + hash);
  assert.equal(takeActivity(), null);
});

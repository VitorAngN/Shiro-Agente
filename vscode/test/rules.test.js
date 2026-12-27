"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");
const test = require("node:test");
const { tokenFile } = require("../lib/engine");
const { isInside, isSecret, moveNotes, smallestChange } = require("../lib/rules");

test("arquivos de senha e chave nunca saem", () => {
  for (const file of [".env", "a/.env.local", "C:\\x\\id_rsa", "k/server.PEM", "my-secrets.json", "local-client.token"]) {
    assert.ok(isSecret(file), file);
  }
  for (const file of ["src/env.py", "environment.ts", "a/key.py", "secret_santa.py"]) {
    assert.ok(!isSecret(file), file);
  }
});

test("só o que está dentro da pasta", () => {
  const root = path.resolve("/p/app");
  assert.ok(isInside(root, path.join(root, "a.py")));
  assert.ok(!isInside(root, path.resolve("/p/app2/a.py")));
  assert.ok(!isInside(root, path.resolve("/p/a.py")));
});

test("a menor mudança refaz o texto novo", () => {
  for (const [before, after] of [["abc", "aXc"], ["aa", "aaa"], ["aaa", "a"], ["", "x"], ["x\ny", "x\nz\ny"], ["abab", "ab"]]) {
    const c = smallestChange(before, after);
    assert.equal(before.slice(0, c.start) + c.text + before.slice(c.end), after);
  }
});

test("as marcas acompanham as linhas", () => {
  const notes = [{ line: 2, text: "a" }, { line: 5, text: "b" }];
  const at = (s, e, text) => ({ range: { start: { line: s }, end: { line: e } }, text });
  assert.deepEqual(moveNotes(notes, [at(2, 2, "x\ny\n")]).map((n) => n.line), [2, 7]);
  assert.deepEqual(moveNotes(notes, [at(1, 1, "x")]).map((n) => n.line), [5]);
  assert.deepEqual(moveNotes(notes, [at(2, 3, "")]).map((n) => n.line), [2, 4]);
});

test("a chave fica na pasta de dados do motor", () => {
  assert.equal(tokenFile({ SHIRO_DATA_DIR: "/d" }, "linux"), path.join("/d", "local-client.token"));
  assert.ok(tokenFile({ LOCALAPPDATA: "L" }, "win32").startsWith(path.join("L", "SHIRO")));
});

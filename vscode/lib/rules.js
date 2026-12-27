"use strict";
// O que pode sair do editor. A mesma lista de senhas e chaves vale no motor (domain/editor).

const path = require("node:path");

const MAX_FILE = 400_000;

const SECRET = new RegExp(
  "(?:^|[/\\\\])(?:\\.env(?:\\..*)?|id_(?:rsa|ed25519|ecdsa|dsa)|\\.npmrc|\\.pypirc|\\.netrc" +
    "|shiro\\.toml|.*credential.*|.*secret.*\\.(?:json|ya?ml|toml|txt|ini)" +
    "|.*\\.(?:pem|key|pfx|p12|kdbx|keystore|jks|token))$",
  "i",
);

const isSecret = (file) => SECRET.test(file);

function isInside(root, file) {
  const relative = path.relative(root, file);
  return relative !== "" && !relative.startsWith("..") && !path.isAbsolute(relative);
}

const plain = (text) => text.replace(/\r\n/g, "\n");

/** Só o miolo que mudou: o cursor e o resto do arquivo ficam onde estavam. */
function smallestChange(before, after) {
  const limit = Math.min(before.length, after.length);
  let start = 0;
  while (start < limit && before[start] === after[start]) start++;
  let end = 0;
  while (end < limit - start && before.at(-1 - end) === after.at(-1 - end)) end++;
  return { start, end: before.length - end, text: after.slice(start, after.length - end) };
}

/** As marcas acompanham o texto: descem com linhas novas e somem se a linha foi mexida. */
function moveNotes(notes, changes) {
  let kept = notes;
  for (const change of changes) {
    const first = change.range.start.line + 1;
    const last = change.range.end.line + 1;
    const delta = change.text.split("\n").length - 1 - (last - first);
    kept = kept
      .filter((n) => n.line < first || n.line > last)
      .map((n) => (n.line > last ? { ...n, line: n.line + delta } : n));
  }
  return kept;
}

module.exports = { MAX_FILE, isInside, isSecret, moveNotes, plain, smallestChange };

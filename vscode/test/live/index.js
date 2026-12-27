"use strict";
// Teste dentro de um VS Code de verdade, com um motor de mentira:
//   SHIRO_DATA_DIR=<pasta> code --user-data-dir <pasta> --extensionDevelopmentPath=vscode \
//     --extensionTestsPath=vscode/test/live <pasta do projeto>

const assert = require("node:assert/strict");
const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const vscode = require("vscode");

const wait = (ms) => new Promise((done) => setTimeout(done, ms));

async function until(check, what) {
  for (let i = 0; i < 100; i++) {
    const found = await check();
    if (found) return found;
    await wait(100);
  }
  throw new Error(`não aconteceu: ${what}`);
}

async function scenario() {
  const data = process.env.SHIRO_DATA_DIR;
  fs.writeFileSync(path.join(data, "local-client.token"), "chave-de-teste\n");
  const states = [];
  const answers = [];
  const queue = [];
  let left = 0;
  const server = http.createServer(async (req, res) => {
    assert.equal(req.headers.authorization, "Bearer chave-de-teste");
    let raw = "";
    for await (const part of req) raw += part;
    const body = raw ? JSON.parse(raw) : undefined;
    let reply = {};
    if (req.url.endsWith("/state")) states.push(body);
    else if (req.url.endsWith("/leave")) left++;
    else if (req.url.endsWith("/answer")) answers.push(`${body.id}:${body.result}`);
    else {
      for (let i = 0; i < 10 && !queue.length; i++) await wait(50);
      reply = { commands: queue.splice(0) };
    }
    res.end(JSON.stringify(reply));
  });
  await new Promise((done) => server.listen(0, "127.0.0.1", done));
  await vscode.workspace
    .getConfiguration("shiro")
    .update("port", server.address().port, vscode.ConfigurationTarget.Global);

  const root = vscode.workspace.workspaceFolders[0].uri.fsPath;
  const file = path.join(root, "conta.py");
  const code = "total = 0\r\nfor i in range(3):\r\n    total += i\r\n";
  fs.writeFileSync(file, code);
  fs.writeFileSync(path.join(root, ".env"), "SENHA=1\n");
  const { folders, notes } = await vscode.extensions.getExtension("vitorangn.shiro-vscode").activate();
  const editor = await vscode.window.showTextDocument(vscode.Uri.file(file));
  const { document } = editor;

  await wait(1200);
  assert.equal(states.length, 0, "não manda nada antes de liberar");
  await folders.toggle(root);
  editor.selection = new vscode.Selection(1, 0, 2, 4);
  const seen = await until(() => states.find((s) => s.selection), "estado com seleção");
  assert.equal(seen.relative, "conta.py");
  assert.equal(seen.line, 3);
  assert.deepEqual(seen.selection, [2, 3]);
  assert.ok(!seen.text.includes("\r"));

  const bugs = vscode.languages.createDiagnosticCollection("teste");
  bugs.set(document.uri, [new vscode.Diagnostic(new vscode.Range(2, 0, 2, 4), "ops", 0)]);
  await until(() => states.at(-1).problems.some((p) => p.line === 3 && p.error), "erro");

  const base = seen.text;
  const text = "total = sum(range(3))\n";
  const propose = (id) => queue.push({ type: "propose", id, path: file, base, text });
  const inDiff = () => vscode.window.tabGroups.activeTabGroup.activeTab?.input?.modified?.query;
  const told = (line) => until(() => answers.includes(line), line);
  propose("p1");
  await until(() => inDiff() === "p1", "comparação aberta");
  assert.equal(document.getText(), code, "nada muda antes de aceitar");
  await until(() => vscode.window.activeTextEditor?.document.getText() === text, "texto novo");
  queue.push({ type: "accept", id: "p1" });
  await told("p1:accepted");
  assert.equal(document.getText(), "total = sum(range(3))\r\n");
  assert.equal(inDiff(), undefined);
  queue.push({ type: "undo", id: "p1" });
  await told("p1:undone");
  assert.equal(document.getText(), code);

  propose("p2");
  await until(() => inDiff() === "p2", "segunda comparação");
  await vscode.commands.executeCommand("shiro.reject");
  await told("p2:rejected");
  propose("p3");
  await until(() => inDiff() === "p3", "terceira comparação");
  await vscode.commands.executeCommand("workbench.action.closeActiveEditor");
  await told("p3:rejected");

  propose("p4");
  await until(() => inDiff() === "p4", "quarta comparação");
  const typed = new vscode.WorkspaceEdit();
  typed.insert(document.uri, new vscode.Position(0, 0), "# oi\r\n");
  await vscode.workspace.applyEdit(typed);
  await vscode.commands.executeCommand("shiro.accept");
  await told("p4:changed");
  assert.equal(document.getText(), `# oi\r\n${code}`, "não passa por cima do que a pessoa escreveu");

  queue.push({ type: "notes", path: file, notes: [{ line: 2, text: "aqui" }] });
  await until(() => notes.byFile.get(document.uri.fsPath)?.length === 1, "marca");
  queue.push({ type: "clear_notes" });
  await until(() => notes.byFile.size === 0, "marcas limpas");

  const before = states.length;
  await vscode.window.showTextDocument(vscode.Uri.file(path.join(root, ".env")));
  await until(() => left > 0, "sair do arquivo de senha");
  assert.ok(!states.slice(before).some((s) => s.text.includes("SENHA")));
  bugs.dispose();
  server.close();
  server.closeAllConnections();
}

exports.run = async () => {
  const result = path.join(process.env.SHIRO_DATA_DIR, "resultado.txt");
  try {
    await scenario();
    fs.writeFileSync(result, "passou\n");
  } catch (error) {
    fs.writeFileSync(result, `falhou: ${error.stack}\n`);
    throw error;
  }
};

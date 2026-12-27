"use strict";

const vscode = require("vscode");
const { randomUUID } = require("node:crypto");
const { Engine } = require("./lib/engine");
const { Notes } = require("./lib/notes");
const { Review } = require("./lib/review");
const { Watcher } = require("./lib/watch");

const RETRY_MS = 5000;
const wait = (ms) => new Promise((done) => setTimeout(done, ms));

/** Pastas que a pessoa liberou, guardadas neste PC (nunca no projeto). */
class Folders {
  constructor(store) {
    this.store = store;
  }

  list() {
    return this.store.get("folders", []);
  }

  allowed(root) {
    return this.list().includes(root);
  }

  async toggle(root) {
    const on = !this.allowed(root);
    const others = this.list().filter((folder) => folder !== root);
    await this.store.update("folders", on ? [...others, root] : others);
    return on;
  }
}

function currentRoot() {
  const uri = vscode.window.activeTextEditor?.document.uri;
  const folder = uri && vscode.workspace.getWorkspaceFolder(uri);
  return (folder ?? vscode.workspace.workspaceFolders?.[0])?.uri.fsPath;
}

let running;

function activate(context) {
  const port = () => vscode.workspace.getConfiguration("shiro").get("port", 8766);
  const engine = new Engine(port);
  const folders = new Folders(context.globalState);
  const client = randomUUID();
  const bar = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Right, 100);
  bar.command = "shiro.toggleFolder";
  let linked = false;

  const paint = () => {
    const root = currentRoot();
    const on = root !== undefined && folders.allowed(root);
    bar.text = !on ? "$(eye-closed) Shiro" : linked ? "$(eye) Shiro" : "$(debug-disconnect) Shiro";
    bar.tooltip = !on
      ? "A Shiro não vê esta pasta. Clique para liberar."
      : linked
        ? "A Shiro vê o arquivo aberto desta pasta. Clique para bloquear."
        : "Pasta liberada, mas a Shiro está desligada.";
    if (root) bar.show();
    else bar.hide();
  };

  const watcher = new Watcher(engine, folders, client, (on) => {
    linked = on;
    paint();
  });
  const review = new Review(engine, folders);
  const notes = new Notes();
  const stop = new AbortController();

  const handle = async (command) => {
    if (command.type === "propose") await review.propose(command);
    else if (command.type === "accept") await review.accept(command.id);
    else if (command.type === "reject") await review.reject(command.id);
    else if (command.type === "undo") await review.undo(command.id);
    else if (command.type === "notes") notes.show(command.path, command.notes);
    else if (command.type === "clear_notes") notes.clear();
  };

  const listen = async () => {
    while (!stop.signal.aborted) {
      if (!watcher.seen) {
        await wait(1000);
        continue;
      }
      try {
        for (const command of await engine.commands(client, stop.signal)) {
          await handle(command).catch((error) => console.error("SHIRO:", error));
        }
      } catch {
        await wait(RETRY_MS);
      }
    }
  };

  const toggle = async () => {
    const root = currentRoot();
    if (!root) return vscode.window.showInformationMessage("Abra uma pasta primeiro.");
    if (!folders.allowed(root)) {
      const yes = "Liberar";
      const picked = await vscode.window.showInformationMessage(
        "Liberar esta pasta para a Shiro?",
        {
          modal: true,
          detail:
            `${root}\n\nEla vê o arquivo aberto e, quando você pede ajuda, o código vai para a IA ` +
            "configurada (Claude ou Gemini). Arquivos de senha e chave nunca são enviados.",
        },
        yes,
      );
      if (picked !== yes) return undefined;
    }
    await folders.toggle(root);
    await watcher.send();
    paint();
    return undefined;
  };

  const command = vscode.commands.registerCommand;
  context.subscriptions.push(
    bar,
    review,
    notes,
    { dispose: () => stop.abort() },
    vscode.window.onDidChangeActiveTextEditor(paint),
    vscode.workspace.onDidChangeWorkspaceFolders(paint),
    command("shiro.toggleFolder", toggle),
    command("shiro.accept", () => review.accept()),
    command("shiro.reject", () => review.reject()),
    command("shiro.clearNotes", () => notes.clear()),
  );
  running = watcher;
  paint();
  watcher.soon();
  void listen();
  return { folders, watcher, review, notes }; // usado nos testes
}

async function deactivate() {
  await running?.dispose();
}

module.exports = { activate, deactivate };

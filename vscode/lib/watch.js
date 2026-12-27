"use strict";
// O que está aberto agora: arquivo, cursor, seleção e erros, só das pastas liberadas.

const vscode = require("vscode");
const path = require("node:path");
const { MAX_FILE, isInside, isSecret, plain } = require("./rules");

const DEBOUNCE_MS = 300;
const ALIVE_MS = 15_000;
const MAX_PROBLEMS = 100;

class Watcher {
  constructor(engine, folders, client, onLink) {
    this.engine = engine;
    this.folders = folders;
    this.client = client;
    this.onLink = onLink;
    this.last = vscode.window.activeTextEditor;
    this.seen = false;
    this.timer = undefined;
    const soon = () => this.soon();
    this.parts = [
      vscode.window.onDidChangeActiveTextEditor((editor) => {
        if (editor && editor.document.uri.scheme === "file") this.last = editor;
        soon();
      }),
      vscode.window.onDidChangeTextEditorSelection(soon),
      vscode.window.onDidChangeWindowState(soon),
      vscode.workspace.onDidChangeTextDocument((e) => {
        if (e.document === this.last?.document) soon();
      }),
      vscode.languages.onDidChangeDiagnostics((e) => {
        const open = this.last?.document.uri.toString();
        if (e.uris.some((uri) => uri.toString() === open)) soon();
      }),
    ];
    this.alive = setInterval(soon, ALIVE_MS);
  }

  soon() {
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.send(), DEBOUNCE_MS);
  }

  /** O que mandar, ou undefined se este arquivo não pode ser visto. */
  snapshot() {
    const editor = this.last;
    const document = editor?.document;
    if (!document || document.isClosed || document.uri.scheme !== "file") return undefined;
    const file = document.uri.fsPath;
    const root = vscode.workspace.getWorkspaceFolder(document.uri)?.uri.fsPath;
    if (!root || !this.folders.allowed(root) || !isInside(root, file) || isSecret(file)) {
      return undefined;
    }
    const text = plain(document.getText());
    if (text.length > MAX_FILE) return undefined;
    const { selection } = editor;
    const problems = vscode.languages
      .getDiagnostics(document.uri)
      .filter((d) => d.severity <= vscode.DiagnosticSeverity.Warning)
      .sort((a, b) => a.severity - b.severity || a.range.start.line - b.range.start.line)
      .slice(0, MAX_PROBLEMS)
      .map((d) => ({
        line: d.range.start.line + 1,
        message: d.message.slice(0, 2000),
        error: d.severity === vscode.DiagnosticSeverity.Error,
      }));
    return {
      client: this.client,
      root,
      path: file,
      relative: path.relative(root, file),
      language: document.languageId,
      text,
      line: selection.active.line + 1,
      selection: selection.isEmpty ? null : [selection.start.line + 1, selection.end.line + 1],
      selected: selection.isEmpty ? "" : plain(document.getText(selection)),
      problems,
      focused: vscode.window.state.focused,
    };
  }

  async send() {
    const body = this.snapshot();
    try {
      if (body) {
        await this.engine.state(body);
        this.seen = true;
      } else if (this.seen) {
        await this.engine.leave(this.client);
        this.seen = false;
      }
      if (body) this.onLink(true);
    } catch {
      if (body) this.onLink(false);
    }
  }

  async dispose() {
    clearInterval(this.alive);
    clearTimeout(this.timer);
    for (const part of this.parts) part.dispose();
    if (this.seen) await this.engine.leave(this.client).catch(() => {});
  }
}

module.exports = { Watcher };

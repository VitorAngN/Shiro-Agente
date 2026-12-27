"use strict";
// A mudança proposta aparece lado a lado com o arquivo; só entra se a pessoa aceitar.

const vscode = require("vscode");
const path = require("node:path");
const { plain, smallestChange } = require("./rules");

const SCHEME = "shiro-proposta";

class Review {
  constructor(engine, folders) {
    this.engine = engine;
    this.folders = folders;
    this.waiting = undefined;
    this.applied = undefined;
    this.parts = [
      vscode.workspace.registerTextDocumentContentProvider(SCHEME, {
        provideTextDocumentContent: (uri) =>
          uri.query === this.waiting?.id ? this.waiting.text : "",
      }),
      // Fechar a comparação é o mesmo que rejeitar.
      vscode.window.tabGroups.onDidChangeTabs((e) => {
        if (e.closed.some((tab) => this.waiting && this.isDiff(tab, this.waiting))) this.reject();
      }),
    ];
  }

  isDiff(tab, proposal) {
    return tab.input?.modified?.scheme === SCHEME && tab.input.modified.query === proposal.id;
  }

  async propose(proposal) {
    const uri = vscode.Uri.file(proposal.path);
    const root = vscode.workspace.getWorkspaceFolder(uri)?.uri.fsPath;
    if (!root || !this.folders.allowed(root)) return this.engine.answer(proposal.id, "rejected");
    if (this.waiting) await this.finish("rejected");
    this.waiting = proposal;
    const name = path.basename(proposal.path);
    const after = vscode.Uri.from({ scheme: SCHEME, path: uri.path, query: proposal.id });
    await vscode.commands.executeCommand("setContext", "shiro.reviewing", true);
    await vscode.commands.executeCommand("vscode.diff", uri, after, `${name}: proposta da Shiro`, {
      preview: true,
    });
  }

  async finish(result) {
    const proposal = this.waiting;
    if (!proposal) return;
    this.waiting = undefined; // antes de fechar a aba, para o fechamento não virar rejeição
    await vscode.commands.executeCommand("setContext", "shiro.reviewing", false);
    const tabs = vscode.window.tabGroups.all.flatMap((group) => group.tabs);
    const open = tabs.filter((tab) => this.isDiff(tab, proposal));
    if (open.length) await vscode.window.tabGroups.close(open);
    await this.engine.answer(proposal.id, result).catch(() => {});
  }

  async accept(id = this.waiting?.id) {
    const proposal = this.waiting;
    if (!proposal || proposal.id !== id) return;
    const done = await this.replace(proposal.path, proposal.base, proposal.text);
    if (done) this.applied = proposal;
    else vscode.window.showWarningMessage("O arquivo mudou desde a proposta. Peça de novo à Shiro.");
    await this.finish(done ? "accepted" : "changed");
  }

  async reject(id = this.waiting?.id) {
    if (this.waiting && this.waiting.id === id) await this.finish("rejected");
  }

  async undo(id) {
    const proposal = this.applied;
    if (!proposal || proposal.id !== id) return;
    const done = await this.replace(proposal.path, proposal.text, proposal.base);
    if (done) this.applied = undefined;
    await this.engine.answer(id, done ? "undone" : "changed");
  }

  /** Troca o texto só se o arquivo ainda está como era esperado. Não salva. */
  async replace(file, expected, text) {
    const document = await vscode.workspace.openTextDocument(vscode.Uri.file(file));
    const raw = document.getText();
    if (plain(raw) !== expected) return false;
    const windows = document.eol === vscode.EndOfLine.CRLF;
    const change = smallestChange(raw, windows ? text.replace(/\n/g, "\r\n") : text);
    const range = new vscode.Range(
      document.positionAt(change.start),
      document.positionAt(change.end),
    );
    const edit = new vscode.WorkspaceEdit();
    edit.replace(document.uri, range, change.text);
    if (!(await vscode.workspace.applyEdit(edit))) return false;
    const editor = await vscode.window.showTextDocument(document, { preview: false });
    editor.revealRange(range, vscode.TextEditorRevealType.InCenterIfOutsideViewport);
    return true;
  }

  dispose() {
    for (const part of this.parts) part.dispose();
  }
}

module.exports = { Review, SCHEME };

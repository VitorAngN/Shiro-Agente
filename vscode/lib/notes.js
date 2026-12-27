"use strict";
// Marcas ao lado da linha. Não mudam o arquivo.

const vscode = require("vscode");
const { moveNotes } = require("./rules");

class Notes {
  constructor() {
    this.byFile = new Map();
    this.look = vscode.window.createTextEditorDecorationType({
      isWholeLine: true,
      backgroundColor: new vscode.ThemeColor("editor.wordHighlightBackground"),
      overviewRulerColor: new vscode.ThemeColor("editorInfo.foreground"),
      overviewRulerLane: vscode.OverviewRulerLane.Right,
    });
    this.parts = [
      this.look,
      vscode.window.onDidChangeVisibleTextEditors(() => this.draw()),
      vscode.workspace.onDidChangeTextDocument((e) => {
        const file = e.document.uri.fsPath;
        const notes = this.byFile.get(file);
        if (!notes || !e.contentChanges.length) return;
        this.byFile.set(file, moveNotes(notes, e.contentChanges));
        this.draw();
      }),
    ];
  }

  show(file, notes) {
    const key = vscode.Uri.file(file).fsPath;
    this.byFile.set(key, notes);
    this.draw();
    const editor = vscode.window.visibleTextEditors.find((e) => e.document.uri.fsPath === key);
    if (!editor || !notes.length) return;
    const first = new vscode.Position(Math.min(...notes.map((n) => n.line)) - 1, 0);
    editor.revealRange(
      new vscode.Range(first, first),
      vscode.TextEditorRevealType.InCenterIfOutsideViewport,
    );
  }

  clear() {
    this.byFile.clear();
    this.draw();
  }

  draw() {
    for (const editor of vscode.window.visibleTextEditors) {
      if (editor.document.uri.scheme !== "file") continue;
      const notes = this.byFile.get(editor.document.uri.fsPath) ?? [];
      const marks = notes
        .filter((note) => note.line <= editor.document.lineCount)
        .map((note) => ({
          range: editor.document.lineAt(note.line - 1).range,
          renderOptions: {
            after: {
              contentText: `Shiro: ${note.text}`,
              color: new vscode.ThemeColor("editorInfo.foreground"),
              margin: "0 0 0 2em",
              fontStyle: "italic",
            },
          },
        }));
      editor.setDecorations(this.look, marks);
    }
  }

  dispose() {
    for (const part of this.parts) part.dispose();
  }
}

module.exports = { Notes };

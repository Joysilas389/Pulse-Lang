// Pulse for VS Code: starts the Pulse language server (`pulse lsp`) and debug adapter (`pulse dap`).
// All the language intelligence lives in Pulse itself, so VS Code, Argon and other editors agree.
"use strict";

const vscode = require("vscode");
const cp = require("child_process");
const path = require("path");
const { LanguageClient, TransportKind } = require("vscode-languageclient/node");

let client = null;
let pulseCmd = null;   // [command, ...args] that starts Pulse
let output = null;

function candidates() {
  const configured = (vscode.workspace.getConfiguration("pulse").get("command") || "").trim();
  if (configured) return [configured.split(/\s+/)];
  const list = [["pulse"]];
  if (process.platform === "win32") list.push(["py", "-m", "pulse"]);
  list.push(["python3", "-m", "pulse"], ["python", "-m", "pulse"]);
  return list;
}

function works(cmd) {
  try {
    const r = cp.spawnSync(cmd[0], cmd.slice(1).concat(["version"]), { encoding: "utf8", timeout: 15000, shell: false });
    return r.status === 0 && /pulse\s+\d/.test(r.stdout || "");
  } catch (e) {
    return false;
  }
}

function findPulse() {
  if (pulseCmd) return pulseCmd;
  for (const c of candidates()) {
    if (works(c)) { pulseCmd = c; return c; }
  }
  return null;
}

function missing() {
  vscode.window.showErrorMessage(
    "Pulse was not found. Install it (see the Pulse installation guide), or set \"pulse.command\" in Settings, e.g. \"python -m pulse\".",
    "Open installation guide", "Open Settings"
  ).then(choice => {
    if (choice === "Open installation guide") {
      vscode.env.openExternal(vscode.Uri.parse("https://github.com/Joysilas389/Pulse-Lang/blob/main/docs/get-started/install.md"));
    } else if (choice === "Open Settings") {
      vscode.commands.executeCommand("workbench.action.openSettings", "pulse.command");
    }
  });
}

async function startClient(context) {
  const cmd = findPulse();
  if (!cmd) { missing(); return; }
  const server = { command: cmd[0], args: cmd.slice(1).concat(["lsp"]), transport: TransportKind.stdio };
  client = new LanguageClient("pulse", "Pulse", { run: server, debug: server }, {
    documentSelector: [{ scheme: "file", language: "pulse" }, { scheme: "untitled", language: "pulse" }],
    outputChannel: output,
  });
  await client.start();
}

function inTerminal(args) {
  const editor = vscode.window.activeTextEditor;
  if (!editor || editor.document.languageId !== "pulse") {
    vscode.window.showWarningMessage("Open a .pulse file first.");
    return;
  }
  const cmd = findPulse();
  if (!cmd) { missing(); return; }
  editor.document.save().then(() => {
    const file = editor.document.fileName;
    let term = vscode.window.terminals.find(t => t.name === "Pulse");
    if (!term) term = vscode.window.createTerminal({ name: "Pulse", cwd: path.dirname(file) });
    term.show();
    const q = s => (/[\s"']/.test(s) ? JSON.stringify(s) : s);
    term.sendText(cmd.concat(args(file)).map(q).join(" "));
  });
}

class PulseDebugAdapterFactory {
  createDebugAdapterDescriptor() {
    const cmd = findPulse();
    if (!cmd) { missing(); return undefined; }
    return new vscode.DebugAdapterExecutable(cmd[0], cmd.slice(1).concat(["dap"]));
  }
}

class PulseDebugConfigurationProvider {
  resolveDebugConfiguration(folder, config) {
    if (!config.type && !config.request && !config.name) {
      const editor = vscode.window.activeTextEditor;
      if (editor && editor.document.languageId === "pulse") {
        config.type = "pulse";
        config.name = "Debug this Pulse file";
        config.request = "launch";
        config.program = "${file}";
      }
    }
    if (!config.program) {
      return vscode.window.showInformationMessage("Open a .pulse file to debug.").then(() => undefined);
    }
    return config;
  }
}

async function activate(context) {
  output = vscode.window.createOutputChannel("Pulse");
  const engine = () => vscode.workspace.getConfiguration("pulse").get("engine") || "auto";
  context.subscriptions.push(
    vscode.commands.registerCommand("pulse.run", () => inTerminal(f => ["run", "--engine", engine(), f])),
    vscode.commands.registerCommand("pulse.check", () => inTerminal(f => ["check", f])),
    vscode.commands.registerCommand("pulse.test", () => inTerminal(f => ["test", "--engine", engine(), f])),
    vscode.commands.registerCommand("pulse.argon", () => {
      const folder = vscode.workspace.workspaceFolders ? vscode.workspace.workspaceFolders[0].uri.fsPath : ".";
      inTerminal(() => ["argon", folder]);
    }),
    vscode.commands.registerCommand("pulse.debug", () => {
      const editor = vscode.window.activeTextEditor;
      if (!editor) return;
      vscode.debug.startDebugging(undefined, { type: "pulse", request: "launch", name: "Debug this Pulse file",
                                               program: editor.document.fileName });
    }),
    vscode.commands.registerCommand("pulse.restart", async () => {
      pulseCmd = null;
      if (client) { await client.stop(); client = null; }
      await startClient(context);
    }),
    vscode.debug.registerDebugAdapterDescriptorFactory("pulse", new PulseDebugAdapterFactory()),
    vscode.debug.registerDebugConfigurationProvider("pulse", new PulseDebugConfigurationProvider()),
    vscode.workspace.onDidChangeConfiguration(e => {
      if (e.affectsConfiguration("pulse.command")) vscode.commands.executeCommand("pulse.restart");
    })
  );
  await startClient(context);
}

async function deactivate() {
  if (client) await client.stop();
}

module.exports = { activate, deactivate };

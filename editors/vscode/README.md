# Pulse for Visual Studio Code

Support for [Pulse](https://github.com/Joysilas389/Pulse-Lang), the programming language for
medicine. Pulse itself does the work (through `pulse lsp` and `pulse dap`), so VS Code shows the
same checks as `pulse check` and Argon.

## Features

- **Errors as you type:** unit mistakes, patient-data leaks, unsafe AI proposals, invalid
  clinical codes and every other Pulse check, with Pulse's hints.
- **Quick fixes** (the light bulb, or Ctrl+.): "did you mean 'degC'?", `Deidentified<Child>`
  for agent parameters, missing `because`, the right LOINC check digit, missing switch cases,
  and more.
- **Go to definition** (F12), **find all uses** (Shift+F12), **highlight uses**, **rename**
  (F2, checked by compiling before it is applied), **outline** and **breadcrumbs**.
- **Hover** shows a name's type, units and whether it holds confidential data.
- **Completion** after a dot: fields, functions, enum values and library functions.
- **Format document** (Shift+Alt+F) with `pulse fmt`.
- **Debugging:** breakpoints, step over / into / out, pause, call stack, variables (confidential
  values hidden) and the Debug Console. Press F5 in a `.pulse` file.
- **Commands:** Pulse: Run File, Check File, Run Tests, Debug File, Open in Argon.
- Syntax colours for keywords, units (`16 kg`, `15 mg/kg`), safety words (`confidential`,
  `constraint`, `require`, `because`) and string interpolation.

## Requirements

Pulse 2.3 or newer must be installed: see the
[installation guide](https://github.com/Joysilas389/Pulse-Lang/blob/main/docs/get-started/install.md).
The extension looks for `pulse`, then `python -m pulse` (`py -m pulse` on Windows). If Pulse is
somewhere else, set **Pulse: Command** in Settings, for example `C:\Python312\python.exe -m pulse`.

## Install

From a `.vsix` file: download `pulse-lang-<version>.vsix` from the
[Releases page](https://github.com/Joysilas389/Pulse-Lang/releases) (the `SHA256SUMS.txt`
next to it lets you check the download). In VS Code open the Extensions view, click `...` at
the top, choose **Install from VSIX...** and pick the file. Or in a terminal:

```sh
code --install-extension pulse-lang-2.3.0.vsix
```

To build it yourself instead: `cd editors/vscode && npm ci --omit=dev`, then
`python tools/build_vsix.py` from the repository folder.

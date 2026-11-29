# Pulse in other editors

Pulse comes with a **language server**: a small program that tells an editor everything Pulse
knows about your code. Any editor that supports the Language Server Protocol (LSP) can use it.
You get:

- errors and warnings as you type, the same as `pulse check` (units, patient-data leaks, unsafe
  AI proposals, clinical codes and the rest), with Pulse's hints;
- quick fixes for many of them, for example "did you mean 'degC'?", a missing `because`, the
  right LOINC check digit, or the missing cases of a `switch`;
- go to definition, find all uses, highlight uses and rename (checked by compiling before it
  is applied, so a rename can't break your program);
- the type, units and privacy status of the name under the cursor;
- completion after a dot, an outline of the file, and formatting with `pulse fmt`.

The server is started with:

```
pulse lsp
```

You never run this yourself: the editor starts it. Pulse 2.3 or newer must be installed (see
[installation](get-started/install.md)), and `pulse` must work in a terminal. If it doesn't,
use `python -m pulse lsp` (on Windows `py -m pulse lsp`) in the settings below.

## Visual Studio Code

The Pulse extension adds colours, the language server and the [debugger](DEBUGGER.md).

1. Download `pulse-lang-2.3.0.vsix` from the
   [Releases page](https://github.com/Joysilas389/Pulse-Lang/releases). To build it from your
   clone instead: `cd editors/vscode && npm ci --omit=dev`, then `python tools/build_vsix.py`.
2. In VS Code open the **Extensions** view, click **...** at the top, choose
   **Install from VSIX...** and pick the file. Or, in a terminal:

   ```sh
   code --install-extension pulse-lang-2.3.0.vsix
   ```

3. Open a folder with `.pulse` files.

Useful keys: F12 go to definition, Shift+F12 find uses, F2 rename, Ctrl+. quick fix,
Shift+Alt+F format, F5 debug. The commands **Pulse: Run File**, **Pulse: Check File**,
**Pulse: Run Tests**, **Pulse: Debug File** and **Pulse: Open in Argon** are in the Command
Palette (Ctrl+Shift+P).

If VS Code can't find Pulse, open Settings, search for **Pulse: Command**, and type how you run
Pulse, for example `python3 -m pulse` or `C:\Python312\python.exe -m pulse`.

To rebuild the `.vsix` after changing the extension:

```sh
cd editors/vscode && npm install && cd ../..
python tools/build_vsix.py
```

## Neovim (0.10 or newer)

Put this in your `init.lua`:

```lua
vim.filetype.add({ extension = { pulse = "pulse" } })
vim.api.nvim_create_autocmd("FileType", {
  pattern = "pulse",
  callback = function(args)
    vim.lsp.start({
      name = "pulse",
      cmd = { "pulse", "lsp" },
      root_dir = vim.fs.root(args.buf, { "pulse.json", ".git" }) or vim.fn.getcwd(),
    })
  end,
})
```

Then `gd` goes to the definition (with the default keys in Neovim 0.10: `grn` rename, `grr`
references, `gra` code actions).

## Helix

Add to `~/.config/helix/languages.toml`:

```toml
[language-server.pulse]
command = "pulse"
args = ["lsp"]

[[language]]
name = "pulse"
scope = "source.pulse"
file-types = ["pulse"]
roots = ["pulse.json"]
comment-token = "//"
indent = { tab-width = 4, unit = "    " }
language-servers = ["pulse"]
```

## Emacs (29 or newer, with Eglot)

```elisp
(define-derived-mode pulse-mode prog-mode "Pulse")
(add-to-list 'auto-mode-alist '("\\.pulse\\'" . pulse-mode))
(with-eval-after-load 'eglot
  (add-to-list 'eglot-server-programs '(pulse-mode "pulse" "lsp")))
(add-hook 'pulse-mode-hook #'eglot-ensure)
```

## Other editors

Any LSP client works. Tell it:

- the files: `*.pulse`;
- the command: `pulse lsp` (it talks over standard input and output);
- the project root: the folder with `pulse.json`, or the folder you opened.

The server sends whole-file updates (full document sync) and positions in UTF-16, as the
protocol asks.

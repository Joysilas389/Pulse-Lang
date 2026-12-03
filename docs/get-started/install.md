# Installing Pulse

Pulse runs on **Windows**, **macOS**, **Linux** and **Android** (through Termux).

**Just want to try it?** Open **[Argon in your browser](https://joysilas389.github.io/Pulse-Lang/)**: the Pulse IDE with
nothing to install, on any computer, tablet or phone. See [Argon in your browser](#argon-in-your-browser).

| Part | Needed? | What it gives you |
| :--- | :--- | :--- |
| Python 3.10 or newer | **Yes** | The `pulse` command: every check, both engines' front end, all tools |
| Git | Recommended | Downloading Pulse and getting updates (you can also download a ZIP) |
| Rust | Optional | The Rust engine: the same results, much faster on loops and number work |
| The `anthropic` package and an API key | Optional | `consult()`: asking Claude from inside a program |
| The `pg8000` package | Optional | Saved records in PostgreSQL instead of SQLite |

Pulse has no other dependencies.

- [Windows](#windows)
- [macOS](#macos)
- [Linux](#linux)
- [Android (Termux)](#android-termux)
- [Argon in your browser](#argon-in-your-browser)
- [Argon as an app](#argon-as-an-app)
- [Without Git (ZIP download)](#without-git-zip-download)
- [The Rust engine](#the-rust-engine)
- [Using a real AI model](#using-a-real-ai-model)
- [PostgreSQL](#postgresql)
- [Checking the installation](#checking-the-installation)
- [Updating](#updating)
- [Uninstalling](#uninstalling)
- [Troubleshooting](#troubleshooting)

## Windows

You can use **Command Prompt** (CMD) or **PowerShell**. Every command below works in both.

**1. Install Python.** Download the installer from
[python.org/downloads/windows](https://www.python.org/downloads/windows/). On the first
screen, tick **Add python.exe to PATH**, then click **Install Now**. To check it, open a new
Command Prompt and type:

```bat
py --version
```

It should print `Python 3.10` or newer.

**2. Install Git.** Download it from [git-scm.com/download/win](https://git-scm.com/download/win)
and keep the default options. (No Git? See [Without Git](#without-git-zip-download).)

**3. Download and install Pulse.**

```bat
cd %USERPROFILE%
git clone https://github.com/Joysilas389/Pulse-Lang.git
cd Pulse-Lang
py -m pip install -e .
```

In PowerShell, use `cd $HOME` instead of `cd %USERPROFILE%`.

`-e` ("editable") installs Pulse from this folder. Keep the folder: `git pull` updates
Pulse in place, and Pulse finds its libraries and the Rust engine here.

**4. Check it.**

```bat
pulse version
```

If Windows says `'pulse' is not recognized`, the folder where pip puts commands is not on
your PATH. You can always run Pulse as `py -m pulse` instead, for example
`py -m pulse version`. To fix the PATH, see [Troubleshooting](#pulse-is-not-found).

## macOS

Open **Terminal** (Applications, then Utilities).

**1. Install the developer tools and Python.**

```sh
xcode-select --install
```

This gives you `git`. For Python, either install [Homebrew](https://brew.sh) and run
`brew install python`, or download the installer from
[python.org/downloads/macos](https://www.python.org/downloads/macos/). Check it:

```sh
python3 --version
```

**2. Download and install Pulse.**

```sh
cd ~
git clone https://github.com/Joysilas389/Pulse-Lang.git
cd Pulse-Lang
sh install.sh
```

`install.sh` needs no pip and no internet. It creates the `pulse` and `argon` commands in
`~/.local/bin`. If it tells you that folder is not on your PATH, run the line it prints, for
example:

```sh
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.zshrc
source ~/.zshrc
```

**3. Check it.**

```sh
pulse version
```

## Linux

**1. Install Python and Git** with your distribution's package manager:

```sh
sudo apt install python3 git            # Debian, Ubuntu, Mint
sudo dnf install python3 git            # Fedora, RHEL
sudo pacman -S python git               # Arch
```

**2. Download and install Pulse.**

```sh
cd ~
git clone https://github.com/Joysilas389/Pulse-Lang.git
cd Pulse-Lang
sh install.sh
```

If `install.sh` says `~/.local/bin` is not on your PATH, run the line it prints and open a
new terminal.

**3. Check it.**

```sh
pulse version
```

> **pip instead of install.sh.** If you prefer pip, use a virtual environment (recent
> Debian and Ubuntu refuse `pip install` outside one):
> `python3 -m venv ~/.venvs/pulse && . ~/.venvs/pulse/bin/activate && pip install -e .`

## Android (Termux)

Install [Termux](https://termux.dev) from F-Droid or GitHub (the Play Store version is out
of date). Then, in Termux:

```sh
pkg update
pkg install python git
cd ~
git clone https://github.com/Joysilas389/Pulse-Lang.git
cd Pulse-Lang
sh install.sh
pulse version
```

On Termux, `install.sh` puts the commands in `$PREFIX/bin`, which is already on the PATH.

## Argon in your browser

Open **https://joysilas389.github.io/Pulse-Lang/** in Chrome, Edge, Firefox or Safari. Pulse itself (the
real checker and interpreter) loads into the page, in the background so the page never freezes;
nothing is installed, and nothing you type leaves the browser unless you use the AI (below). The
first visit downloads about 15 MB; after that it opens at once, even offline.

- Your files are kept in that browser on that device. Clearing the browser's site data
  deletes them, so keep a copy of anything important.
- To keep it like an app: in Chrome or Edge choose **Install Argon** (the icon at the end of
  the address bar, or the menu); on a phone choose **Add to Home screen**.
- It has every button Argon has on a computer:
  - **AI** (Ask AI, suggestions as you type) and **Agents** (the coding agent) work with your own
    key for Claude or another model service. Press **Set key** when it asks: the key stays in this
    browser and is sent only to that service, never to Pulse or GitHub. It is forgotten when you
    close the tab unless you tick **Remember on this device**. Models on your own device (Ollama,
    LM Studio) can't be reached from a web page.
  - **Terminal** is a Pulse console: `pulse run`, `test`, `check`, `fmt`, `doc` and more, plus
    `ls` and `cat`. Type `help` to see them.
  - **Preview** shows a program's api functions and calls them, inside the page. A web page
    preview (`pulse app`) needs a computer; the Simulator shows the same questions there.
  - **Git** and the step **Debugger** need processes a browser tab can't start: they say so
    when you open them.
- Saved records (`records`, `save`) and the Rust engine need a computer too. For those, install
  Pulse and use [Argon as an app](#argon-as-an-app).

## Argon as an app

Once Pulse is installed, one command adds **Argon** (the Pulse IDE) to your computer like
any other app, so you never need to type a command or copy an address again:

```sh
pulse argon --install
```

| System | Where Argon appears |
| :--- | :--- |
| Windows | On the desktop and in the Start menu |
| macOS | In Applications and Launchpad (`~/Applications/Argon.app`) |
| Linux | In the app menu, and on the desktop if you have one |
| Android (Termux) | In the [Termux:Widget](https://f-droid.org/packages/com.termux.widget/) list: add the widget to your home screen |

Click it and Argon opens in its own window, with no command window. Your projects live in
**Pulse Projects** in your home folder (it is made for you, with a first program in it); to
use another folder, give it: `pulse argon --install D:\Clinic`.

- If Chrome, Edge, Brave or Chromium is installed, Argon opens as an app window without
  tabs or an address bar. Otherwise it opens in your normal browser.
- Clicking the icon again brings back the Argon that is already running, with your work.
- Close the window when you are done: Argon stops by itself five minutes later.
- Everything stays on your computer. Argon still only answers on this device.

To remove the icons (your projects are kept): `pulse argon --uninstall`.

On Windows, if `pulse` is not found, use `py -m pulse argon --install`.

## Without Git (ZIP download)

On the [repository page](https://github.com/Joysilas389/Pulse-Lang), click **Code**, then
**Download ZIP**, and unzip it. Open a terminal in the unzipped `Pulse-Lang` folder and
continue from the install step for your system (`py -m pip install -e .` on Windows,
`sh install.sh` elsewhere). To update later, download the ZIP again.

## The Rust engine

The Rust engine runs programs on a bytecode virtual machine. It gives exactly the same
output and errors as the Python engine, and it is much faster on loops, recursion and
number work. Once it is built, Pulse uses it automatically.

**1. Install Rust.**

| System | How |
| :--- | :--- |
| Windows | Run `rustup-init.exe` from [rustup.rs](https://rustup.rs). When it asks, let it install the Visual Studio C++ Build Tools (Rust needs them on Windows). |
| macOS, Linux | `curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs \| sh`, then open a new terminal |
| Termux | `pkg install rust` |

**2. Build the engine** (about a minute), from the `Pulse-Lang` folder:

```sh
cd engine
cargo build --release
cd ..
```

**3. Check it.** This runs an example on the Rust engine, and says so if it can't:

```sh
pulse run --engine rust examples/03_agent.pulse
```

After a `git pull`, run `cargo build --release` in `engine` again. Pulse looks for the
engine in `engine/target/release/`, then at the path in the `PULSE_ENGINE` environment
variable, then for `pulse-engine` on your PATH. More in [ENGINE.md](../ENGINE.md).

## Using a real AI model

`consult()` sends a question to Claude and gets back a typed answer with a reason. Every
other feature works without it.

**1. Install the Anthropic package.**

```sh
python -m pip install anthropic        # Windows: py -m pip install anthropic
```

On Termux, `pip install anthropic` works the same way.

**2. Set your API key in the terminal.** Get a key at
[console.anthropic.com](https://console.anthropic.com). Never write the key in a `.pulse`
file or share it.

| Terminal | For this window only | Permanently |
| :--- | :--- | :--- |
| Command Prompt | `set ANTHROPIC_API_KEY=your-key` | `setx ANTHROPIC_API_KEY your-key` (then open a new window) |
| PowerShell | `$env:ANTHROPIC_API_KEY="your-key"` | `setx ANTHROPIC_API_KEY your-key` (then open a new window) |
| macOS, Linux, Termux | `export ANTHROPIC_API_KEY=your-key` | add that line to `~/.zshrc`, `~/.bashrc` or `~/.profile` |

Optional settings, set the same way: `PULSE_MODEL` (default `claude-opus-5-5`) and
`PULSE_EFFORT` (default `medium`).

**Practise without a key.** `--mock` answers `consult()` from a file instead:

```sh
pulse run --mock examples/ai/05_answers.json examples/ai/05_ai_dosing.pulse
```

## PostgreSQL

Saved records use SQLite, built into Python, by default. To share one database between
several computers, install the PostgreSQL driver and see [POSTGRES.md](../POSTGRES.md):

```sh
python -m pip install pg8000
```

## Checking the installation

```sh
pulse version
pulse run examples/01_dosing.pulse
```

The second command should print:

```
Paracetamol dose for 18.5 kg -> 277.5 mg
Adult (82 kg) dose capped -> 1000 mg
Same dose in grams: 0.2775 g
```

To run Pulse's own test suite (about a minute):

```sh
python -m unittest discover -s tests
```

## Updating

From the `Pulse-Lang` folder:

```sh
git pull
```

With pip's `-e` install, that is all. With `install.sh`, run `sh install.sh` again. If you
built the Rust engine, rebuild it: `cd engine`, then `cargo build --release`.

## Uninstalling

| Installed with | Remove with |
| :--- | :--- |
| `pip install -e .` | `py -m pip uninstall pulse-lang` (Windows) or `python3 -m pip uninstall pulse-lang` |
| `install.sh` | delete `pulse` and `argon` from `~/.local/bin` (Termux: `$PREFIX/bin`) |

Then delete the `Pulse-Lang` folder.

## Troubleshooting

### `pulse` is not found

Run Pulse through Python instead. It is the same program:

| System | Command |
| :--- | :--- |
| Windows | `py -m pulse run file.pulse` |
| macOS, Linux, Termux | `python3 -m pulse run file.pulse` (from the `Pulse-Lang` folder, or after installing) |

To fix it on Windows, find the folder pip used with `py -m pip show -f pulse-lang` (look
for `Scripts`), then add it under **Settings → System → About → Advanced system settings
→ Environment Variables → Path**. On macOS and Linux, add `~/.local/bin` to your PATH as
`install.sh` suggests.

### `python` opens the Microsoft Store (Windows)

Use `py` instead of `python`, or turn off the **App execution aliases** for Python under
**Settings → Apps → Advanced app settings**.

### Your Python is too old

Check with `python3 --version` (Windows: `py --version`) and install a newer Python as
above. On Termux, run `pkg upgrade python`.

### `error: externally-managed-environment`

Your system Python refuses pip installs. Use `sh install.sh`, or a virtual environment as
described under [Linux](#linux).

### Strange characters in the output (Windows)

Use Windows Terminal, which shows Unicode, or set UTF-8 for older consoles with
`set PYTHONUTF8=1`.

### The Rust engine doesn't build

- Windows: `link.exe not found` means the Visual Studio C++ Build Tools are missing. Run
  `rustup-init.exe` again and accept them.
- Run `rustup update` to get a current Rust.
- Pulse works without the Rust engine. Everything still runs on the Python engine.

### `consult()` fails

- `consult() needs an API key`: set `ANTHROPIC_API_KEY` in the same terminal window you
  run Pulse from.
- `consult() needs the Anthropic SDK`: run `python -m pip install anthropic` (Windows:
  `py -m pip install anthropic`).

# The Argon coding agent

Argon has a built-in AI agent that writes Pulse for you. Tell it what to build, for example
"a library for paediatric paracetamol dosing by weight, with tests", and it plans the work,
writes the code, checks every change with Pulse, runs the tests and the simulator, and then
shows you each changed file to accept or reject.

It writes **Pulse only**: `.pulse` files, Markdown and the library manifests. It works with
Claude or any other model service you choose.

## Set it up

The agent needs a model. Pick one service and set its key **in the terminal**, before you start
Argon. Argon never asks for a key, never shows it and never saves it.

| Service | In the terminal |
| :--- | :--- |
| Claude (Anthropic) | `export ANTHROPIC_API_KEY=your-key` (and once: `pip install anthropic`) |
| OpenAI | `export OPENAI_API_KEY=your-key` |
| Google Gemini | `export GEMINI_API_KEY=your-key` |
| OpenRouter (many models) | `export OPENROUTER_API_KEY=your-key` |
| Groq | `export GROQ_API_KEY=your-key` |
| DeepSeek | `export DEEPSEEK_API_KEY=your-key` |
| Mistral | `export MISTRAL_API_KEY=your-key` |
| Together AI | `export TOGETHER_API_KEY=your-key` |
| Ollama (on this device, free) | no key; start it with `ollama serve` and pull a model, e.g. `ollama pull qwen2.5-coder` |
| LM Studio (on this device) | no key; start its local server |
| Any other OpenAI-compatible service | `export PULSE_AGENT_BASE_URL=https://.../v1` and `export PULSE_AGENT_API_KEY=your-key` |

Then start Argon in the same terminal:

```sh
export ANTHROPIC_API_KEY=your-key
argon
```

The key lasts until you close that terminal. To keep it, add the `export` line to your shell's
startup file (on Termux: `~/.bashrc`), and keep that file private.

Claude uses `claude-opus-5-5` unless you pick another model. For other services, choose a model
from the list (Argon asks the service which models it offers) or type its name. The agent
needs a model that supports tool calling; small local models may struggle with big tasks.

## Use it

1. Open the **Agent** tab on the right (on a phone: **Agent** at the bottom).
2. Choose the model service and model.
3. Choose how changes are applied:
   - **I review every change** (the default): nothing in your project changes until you accept it.
   - **Apply changes that pass Pulse's checks**: files that pass every check are saved for you as
     they are written; files with errors still wait for you.
4. Say what to build and press **Start**.

While it works you see:

- **The plan**, as a task list that updates as it goes. Tap **Comment** on a step to steer it
  ("use mL/hours, not drops per minute"). It reads your comment between steps.
- **Each step**: files it read, wrote and checked, with a tick or a cross. Tap a step to see
  what came back.
- **Results**: tests (passed or failed), simulations and library checks. Tap one to see the
  output.
- **Requests**: when it wants to install, uninstall, publish or retire a library, or commit
  to Git, it asks first. Press **Approve** or **Decline**.
- **A walkthrough** at the end: what it changed, how it tested it, and what you should check.

You can reply at any time in the box at the bottom, for example to ask for more, or to say
what is wrong. **Stop** stops it after the current step. **+ New** starts another agent while
this one keeps working, and **End** ends this one.

## Several agents at once

You can run up to 8 agents at the same time, for example one writing a dosing library while
another adds tests to the ward rounds. Each works in its own private copy of the project, so
they never see each other's unfinished work.

Press **Agents** in the toolbar (or **All** in the Agent tab) to open the **Agent Manager**.
The number on the button counts the things waiting for you. The manager shows:

- **Needs you**: every request to approve and every agent with changes to review, from all
  agents in one list. Approve, decline or open the review right there.
- **A warning when agents changed the same file.** Accept one agent's version first; the other
  then sees that the file changed and must not overwrite it silently. Ask it to read the file
  again.
- **A card for each agent**: its task, whether it is working, waiting for you, finished or
  stopped by an error, how far through its plan it is, and its last words. **Open** shows its
  feed, **Stop** stops it, **End** closes it (it asks first if changes are still waiting).
- **Write project knowledge**, which opens `PULSE.md` (see below), creating it if needed.

## Review the changes

**Changes** opens every file the agent changed, as a diff (green added, red removed), with
Pulse's verdict on each: *passes Pulse's checks* or the errors. For each file, press **Accept**
(it is saved into your project) or **Reject** (it is thrown away, and the agent is told).
**Accept all that pass** accepts every file without errors.

If you edited a file yourself after the agent read it, Argon warns you before accepting would
replace your edits.

## Libraries

The agent can write a whole library and take it through its life:

| It can | How |
| :--- | :--- |
| create one | in `libs/NAME/`, with the code, a test file, a README and `pulse-lib.json` |
| check it | it must compile, only declare things (functions, classes, enums, const, agents) and pass its tests |
| install it into your project | asks you first; approving also accepts the library's files |
| uninstall a library | asks you first |
| publish it to the registry | asks you first; a published version never changes |
| retire a version or a whole library | asks you first, with the reason and the replacement |

The same steps work in the terminal: see [writing a library](LIBRARIES.md#writing-a-library).

## What keeps it safe

- **A private copy.** The agent works in a copy of your project. Your files change only when
  you accept (or, in auto mode, when a file passes every Pulse check).
- **Pulse only, inside the project.** It can write `.pulse`, `.md`, `pulse-lib.json` and
  `pulse.json`, and nothing outside the project folder. It cannot run shell commands.
- **Every change checked.** Each `.pulse` file is checked by Pulse as soon as it is written:
  units, patient-data privacy and AI safety. The result goes back to the model so it can fix
  the errors, and you see it next to the change.
- **Safe running.** Its simulations write files only to a throwaway folder and never call the
  internet or the AI model. Tests and the debugger run in the private copy.
- **You approve what matters.** Installing or removing libraries (unless you chose auto mode),
  publishing, retiring and Git commits always wait for your answer.
- **Keys stay in the terminal.** Argon tells the page only *whether* a key is set.

The agent can still be wrong about medicine. Read the walkthrough, check the clinical rules it
encoded against the guideline it names, and keep a clinician in the loop.

## Teach it about your project

Put a file called `PULSE.md` (or `AGENTS.md`) in the project folder with anything the agent
should always know: your hospital's units and formulary, naming rules, which libraries to use,
what never to do. The agent reads it at the start of every session.

**Write project knowledge** in the Agent Manager creates `PULSE.md` with headings to fill in
(clinical rules, units, libraries, naming, never do) and opens it. When an agent learns
something the next agent should know, it suggests a line for `PULSE.md`; adding it is your
choice.

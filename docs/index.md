# Pulse documentation

Pulse is a programming language for medicine. It checks units, protects patient data and keeps
AI suggestions inside a safety cage, all **before** the program runs.

> Pulse is a research and teaching language. It is not a medical device and has not been
> validated for clinical use. See [CLINICAL_DISCLAIMER.md](../CLINICAL_DISCLAIMER.md).

## Get started

| | |
| :--- | :--- |
| [Installation](get-started/install.md) | Windows, macOS, Linux and Android (Termux); the optional Rust engine, AI key and PostgreSQL |
| [Quickstart](get-started/quickstart.md) | your first programs in ten minutes: units, privacy, an AI agent and a test |

## Learn

| | |
| :--- | :--- |
| **[Pulse Notes (PDF book)](https://joysilas389.github.io/Pulse-Lang/pulse-notes.pdf)** | everything below in one downloadable book: the language, Argon with pictures, and the use cases; rebuilt on every change |
| [Tutorial: the Pulse guide](guide/00-start-here.md) | 32 chapters, from the first program to agents, records, the web, the Argon IDE and safety engineering (proven tables, contracts, state machines, traceability) |
| [Cheat sheet](guide/24-cheat-sheet.md) | the whole language on one page |
| [Topics by example](TOPICS.md) | the classic programming topics, shown the medical way |
| [Use cases](usecases.md) | complete medical programs written only in Pulse: a paediatric emergency department, medication safety and a laboratory results interface |

## Reference

| | |
| :--- | :--- |
| [Language reference](reference/index.md) | syntax and meaning: types, units, statements, classes, agents, privacy, modules |
| [Built-in function reference](api/index.md) | every built-in function and method, with signatures, errors and tested examples |
| [Command line](cli.md) | every `pulse` command, option, exit code and environment variable |
| [Error reference](guide/23-error-reference.md) | every error kind and how to fix it |
| [Specification](SPEC.md) | the complete language specification |

## Tools and integrations

| | |
| :--- | :--- |
| [Argon IDE](ARGON.md) | the browser IDE: live simulator, go to definition, rename, quick fixes, debugger and Git |
| [Coding agent](AGENT.md) | the AI agents in Argon that write, check and test Pulse with any model, several at once |
| [Debugger](DEBUGGER.md) | breakpoints and stepping in Argon, VS Code and the terminal |
| [Other editors](EDITORS.md) | the language server and the VS Code extension; Neovim, Helix and Emacs set-up |
| [Libraries](LIBRARIES.md) | installing, writing, publishing and retiring libraries; the standard clinical libraries |
| [Rust engine](ENGINE.md) | the bytecode engine, the host bridge, and building it |
| [PostgreSQL](POSTGRES.md) | sharing records between computers |

## Project

| | |
| :--- | :--- |
| [Changelog](changelog.md) | what changed in each version |
| [Security](../SECURITY.md) | reporting a vulnerability |
| [Source code](https://github.com/Joysilas389/Pulse-Lang) | the repository on GitHub |

## How this documentation is tested

Every Pulse example in the tutorial, the get-started pages and both references is run by
`python tools/guide_check.py`, and the output shown below it is what Pulse really printed,
errors included. If you find an example that doesn't behave as shown, that is a bug: please
[report it](https://github.com/Joysilas389/Pulse-Lang/issues).

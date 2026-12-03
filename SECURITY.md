<!-- BEGIN MICROSOFT SECURITY.MD V1.0.0 BLOCK -->

## Security

Microsoft takes the security of our software products and services seriously, which
includes all source code repositories in our GitHub organizations.

**Please do not report security vulnerabilities through public GitHub issues.**

For security reporting information, locations, contact information, and policies,
please review the latest guidance for Microsoft repositories at
[https://aka.ms/SECURITY.md](https://aka.ms/SECURITY.md).

<!-- END MICROSOFT SECURITY.MD BLOCK -->

## What counts as a vulnerability in Freehand

Freehand has no sandbox: the model's commands run with the permissions of the person who started it, and nothing
asks before one runs (see the [security model](docs/security.md)). The following are by design and out of
scope:

- anything a command the model runs does, including reading, changing or sending any file the account can reach;
- the model being steered by hostile content (prompt injection) into running such a command;
- what an MCP server or hook the person configured does.

In scope, for example:

- Freehand itself running code from a folder before the model runs a command there, such as a command named in a
  repository's `.git/config`, or a hook, setting or MCP server taken from a repository;
- `AGENTS.md`, `CLAUDE.md` or project skills from a folder the person has not trusted reaching the model;
- a request to `freehand web` answered without the token, or from another origin or host;
- credentials or tokens written to a log, transcript, trace or export by Freehand itself;
- a flaw in the sign-in flow.

# ADR 0027: Codex plugin distribution

- Status: Accepted
- Date: 2026-11-30
- Extends: ADR 0021 and ADR 0023

## Context

Codex now installs plugins from marketplaces: `codex plugin marketplace add OWNER/REPO`, then `codex plugin add NAME@MARKETPLACE` or the `/plugins` browser. A repository marketplace lives at `.agents/plugins/marketplace.json`. Plugins use the Agent Plugins layout: `plugin.json` at the plugin root, `mcp.json` with an explicit transport `type`, `skills/<name>/SKILL.md`, and `hooks/hooks.json` in the same three-level format Codex reads from `~/.codex/hooks.json`. Codex does not run a plugin's hooks until the user trusts them in `/hooks`.

Today Codex users get Provena only through `provena quickstart codex`, which merges hooks into `~/.codex/hooks.json` and adds a `provena` MCP server with `codex mcp add` (ADR 0021).

## Decision

1. **Apply ADR 0023 to Codex unchanged.** Ship a second thin adapter in `plugins/provena-codex/`, listed in `.agents/plugins/marketplace.json` with a `local` source. It runs `provena-mcp --host codex`, the same `UserPromptSubmit` and `Stop` handlers as ADR 0021 with `--host codex`, and read-only `status` and `why` skills. Every hook command ends in `|| true`, for the reason given in ADR 0023.

2. **Keep the Claude Code plugin separate.** The two plugins differ only in the `--host` argument and host wording, but Codex reads `.agents/plugins/marketplace.json` while Claude Code reads `.claude-plugin/marketplace.json`, and each needs its own connection file. Sharing one directory would force one host's argument on the other.

3. **`--plugin` covers Codex.** `provena quickstart codex --plugin` and `provena connect codex --plugin` write the protected `codex.json` connection file. They remove Provena-owned handlers from `~/.codex/hooks.json` and remove the `provena` MCP server only when `codex mcp get provena` shows it runs `provena-mcp`. Unrelated hooks and servers are kept, and all file changes are restored if a Codex command fails.

4. **Trust stays with the user.** Installing the plugin does not start capture by itself: the hooks run only after the user trusts them in Codex, and they stay inert until the connection file exists.

## Consequences

- Codex users can find and install Provena from a marketplace, and the launch can name one-step installs for both Claude Code and Codex.
- The skills and hook commands now exist in two places. Tests check that both plugins match the package version and scripts.
- Gemini CLI is not covered. Google replaced Gemini CLI with Antigravity CLI in June 2026, so a `gemini-extension.json` would reach few users. An Antigravity plugin needs its own decision once its format is checked.

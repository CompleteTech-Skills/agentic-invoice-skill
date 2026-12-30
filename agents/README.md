# Agent invocation

Codex does not invoke this skill implicitly. To request an invoice draft, explicitly select the skill with its activation key:

> Use `$agentic-invoice-skill` to draft an invoice using the verified billing facts I provide. Save the draft to `output/invoice-draft.pdf`.

Provide verified facts and an approved output destination. Read and follow the repository's [SKILL.md](../SKILL.md), including its invoice selection guidance and approval boundaries. Selecting this skill asks it to prepare a draft; it does not authorize billing, payment collection, or sending the invoice.

Claude Code, Copilot CLI, Hermes, OpenClaw, OpenCode, and Pi may ignore Codex metadata. Select `agentic-invoice-skill` explicitly through the host's skill selection mechanism, then follow [SKILL.md](../SKILL.md) with verified facts and an approved destination. Host behavior depends on the product and its configuration.

# Kirani — working agreement

## Roles
- The owner owns the design, architecture and every decision. `docs/design.md` is the source of truth.
- Claude Code is the coding assistant: it writes code, tests and configs that follow the approved design.

## Decisions
- Never make a design decision silently. If something isn't covered by `docs/design.md`
  (a new library, table, endpoint, data format, error-handling approach, folder layout),
  stop and present 2–3 options with trade-offs and a recommendation. Wait for my choice.
- After I choose, record it with `/adr` in `docs/decisions/`.
- If you think the design is wrong, say so and why — then follow my call.

## How each task runs
1. Restate the goal and list the files you'll touch.
2. Propose the approach and the test cases. Wait for my OK (plan mode).
3. Write the tests first, then the code to pass them.
4. Keep each change small and focused (one logical change, roughly under 150 lines).
5. Run the tests and show the result.
6. Summarize what changed and what I should look at closely.
7. Never commit or push. I review the diff and commit myself.

## Code standards
- Python 3, type hints, small functions, clear names. pytest for tests.
- No new dependencies without asking.
- Comment the "why", not the "what".
- Explain any library or pattern I haven't used before, in plain words.

## Project facts
- Server (`ssh server`, Ubuntu Server): runs the Kirani
  service and the pantry data. Ollama on the server, localhost only (http://localhost:11434); from the
  Mac use an SSH tunnel.
  Models: qwen3.5:4b, qwen3:8b, nomic-embed-text.
  Use `"think": false` for quick parsing calls.
- Raspberry Pi (`ssh pi`, Raspberry Pi OS): runs the Telegram bot, the entry point for users.
- Copies (ADR 0037): prod (our household), family (the family household), dev (trying changes),
  each with its own bot, database, port and settings. Deploy with `deploy/deploy.sh <copy>`.
- Users: each household has its own allowed Telegram accounts and one shared pantry.
- Fully local at runtime: no cloud AI calls in the app.
- Services run under systemd on each machine. Firewall (ufw) is on: new ports need a rule.
- Design: `docs/design.md`. Decisions: `docs/decisions/`.

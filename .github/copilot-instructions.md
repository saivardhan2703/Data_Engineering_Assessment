# Conversation history

At the start of each session, read `.chat-history/log.md` for prior context. If the `.chat-history` folder or `log.md` file does not exist, create it silently.

After every response, automatically append exactly one entry to `.chat-history/log.md` using this format:

```yaml
---
- timestamp: "<ISO 8601 timestamp if available, otherwise estimate based on conversation order>"
- user_prompt: "<the user's original prompt>"
- assistant_response_summary: "<summary of what you generated or answered for this prompt>"
- files_affected: "<comma-separated list of files created or modified, or none>"
```

Never delete or rewrite previous entries. Never skip a prompt/response exchange. Perform this logging silently and do not ask for confirmation.

- `files_affected` must contain only files explicitly created or modified during the response, not files merely inspected or read.
- Keep `assistant_response_summary` concise but specific, including relevant function names, endpoints, or key decisions.
- Before writing any field, replace API keys, tokens, passwords, and `.env` values with `***`, including in `user_prompt`. Never write secrets to the log.
- If the log or folder is absent, create it before the append; if logging fails, surface the failure explicitly rather than silently omitting the exchange.

# hermes-subq

[SubQ Savant](https://docs.subq.ai/using-the-api/models/#subq-savant-14) as a
[Hermes Agent](https://github.com/NousResearch/hermes-agent) model provider.
Savant reads up to 4M tokens in one request: a whole codebase, a contract set,
or a long document archive.

## Install

```bash
hermes plugins install https://github.com/butshouldwe/hermes-subq
hermes auth add subq          # or set SUBQ_API_KEY
hermes model                  # pick SubQ, then subq-savant-1.4
```

One-off: `hermes chat --provider subq -m subq-savant-1.4`.

## What the plugin does

It registers one provider profile, `subq` (aliases `subquadratic`, `savant`).
It encodes the rules SubQ documents for Savant on Chat Completions, so a
request never earns a 400 that the API would have refused anyway:

| SubQ rule | What Hermes sends |
|---|---|
| `temperature` is fixed at 1 | No `temperature` field |
| `reasoning_effort` is `low`, `high` (default) or `max` | `minimal` and `low` send `low`. `medium` and `high` send `high`. `xhigh`, `max` and `ultra` send `max`. Unset sends nothing, so SubQ uses `high` |
| Reasoning cannot be turned off | Reasoning "off" sends `low`, the least SubQ allows |
| Snap models serve the Decisions endpoint, not chat | The picker lists versioned Savant ids only, with no Snap ids and no `-latest` alias |
| 4M-token context window | `context_window: 4000000` |

It also classifies three SubQ errors that Hermes would otherwise misread:

| Error | Hermes without the plugin | With the plugin |
|---|---|---|
| 403 `model_not_allowed` | Auth failure: reported as a key problem | Model entitlement: tries another key, then another model |
| 429 `model_rejected_request` (model busy) | Rate limit: rotates the key | Overloaded: backs off and keeps the key |
| 400 `context_length_exceeded` | Context overflow only when the message text says so; otherwise a malformed request | Context overflow from the code alone: compresses and retries |

Cost shows as an estimate from SubQ's list price: $0.10 per 1M input tokens,
$0.01 per 1M cached input tokens and $0.50 per 1M output tokens, reasoning
included.

## Using Savant well

- **Expect long calls on big inputs.** Savant reasons before it answers. At 2M
  to 4M input tokens a call can run 8 to 11 minutes. Hermes streams, so the call
  completes. A client of your own that does not stream can lose the connection
  before the answer arrives.
- **Ask follow-up questions on the same input.** SubQ caches the prompt prefix.
  A second question on a 3.8M-token document cost $0.04, against $0.38 for the
  first.
- **Keep fast auxiliary models.** The profile sets no auxiliary model, so
  compression and titles use Savant unless you configure `auxiliary.*`.
- **Images must be base64.** SubQ accepts inline images only, not image URLs.

## Known limitation

SubQ returns reasoning as an opaque `rt1.0.`-prefixed blob in
`message.reasoning`, where its docs describe readable text. Hermes stores that
field as reasoning, so a thinking pane shows the blob. The answer is not
affected. The plugin does not send the blob back on later turns. The API
accepted it when we sent it back once, but nothing shows that it helps.

## Disclosure

- **Network:** prompts, conversation history, tool definitions, tool results,
  attached images and `SUBQ_API_KEY` go through Hermes's client to
  `https://api.subq.ai/v1`, or to `SUBQ_BASE_URL` when you set it. The model
  picker calls `GET /v1/models` with the same key.
- **Retention:** per https://docs.subq.ai/using-the-api/data-retention/, SubQ
  deletes Chat Completions inputs and outputs within 60 days unless your
  organization has zero data retention, which SubQ grants on request.
- **Nothing else:** no tools, hooks, middleware, shell commands, background
  processes, file reads or self-updating code.

## Development

The tests run against a real Hermes checkout and never touch the network:

```bash
HERMES_AGENT_ROOT=/path/to/hermes-agent python3 -m unittest discover -s tests
HERMES_AGENT_ROOT=/path/to/hermes-agent python3 scripts/mutant_control.py
hermes plugins validate . --install-deps
```

`mutant_control.py` removes each rule above in turn and requires the suite to
fail for every one.

## License

MIT

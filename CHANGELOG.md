# Changelog

All notable changes to this plugin are recorded here. Versions follow
`plugin.yaml`; each release has a `v<version>` git tag and a GitHub release.

## 0.1.1 - 2026-12-21

First public release. Earlier versions were developed privately and were not
released.

### Added

- Model provider profile `subq` (aliases `subquadratic`, `savant`) for SubQ
  Savant on Chat Completions, with its 4M-token context window.
- Request rules from the SubQ documentation: no `temperature` field,
  `reasoning_effort` mapped onto `low`, `high` and `max`, and reasoning "off"
  sent as `low`.
- A model picker that lists versioned Savant ids only, without Snap ids or a
  `-latest` alias.
- Error classification for 403 `model_not_allowed`, 429
  `model_rejected_request` and 400 `context_length_exceeded`.
- Cost estimates from SubQ's list price.
- Offline tests against a real Hermes checkout, and a mutant control that
  removes each rule in turn and requires the suite to fail.

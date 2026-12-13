# hermes-subq: instructions for coding agents

This repository is one Hermes model-provider plugin: it registers the `subq`
provider profile and encodes the rules SubQ documents for Savant. People read
`CONTRIBUTING.md`; agents follow both files.

## Layout

- `__init__.py`: the plugin. It registers the provider profile, maps reasoning
  effort, sets the context window, and classifies three SubQ errors.
- `plugin.yaml`: catalog metadata. Its `name` (`subq`), `kind`
  (`model-provider`), version and `requires_hermes` are read by `hermes
  plugins validate`.
- `tests/test_subq.py`: the suite. It installs the plugin into a throwaway
  `HERMES_HOME` and asserts through Hermes's own discovery, transport, error
  classifier, pricing and metadata code. It never touches the network.
- `scripts/mutant_control.py`: removes each encoded rule in turn and requires
  the suite to fail for every mutant.
- `receipts/`: internal evidence, when present in a private working copy. It is
  excluded from the public tree; never cite it from public documentation.

## Commands

```bash
HERMES_AGENT_ROOT=/path/to/hermes-agent python3 -m unittest discover -s tests
HERMES_AGENT_ROOT=/path/to/hermes-agent python3 scripts/mutant_control.py
hermes plugins validate .
```

CI runs the same three checks in the official Hermes image. Run them locally
first; CI re-runs what you proved.

## Rules

- Every encoded SubQ rule has a test AND a mutant. A rule without both does not
  guard anything.
- No network in tests. Mock the transport, not Hermes.
- No secret, internal host name, private path or private URL in code, tests,
  comments or commit messages.
- One concern per pull request. Disclose AI assistance in the PR template.
- `main` is protected: pull request, required checks, no force push, no
  deletion.

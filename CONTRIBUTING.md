# Contributing to BarkMesh

Start in a clean checkout with the [offline walkthrough](docs/setup.md). A contribution can be tested without connecting a wallet, attaching a radio or running a live service. Use synthetic data in tests and reports.

## Choose a check

Run commands from the repository root. `make` lists the available targets.

| Change | Check | What to look for |
| --- | --- | --- |
| First run, demo or dashboard | `make check` | Preview payments reconcile on both sides. The locked dashboard limits access. |
| Browser behavior | `make test-ui` and `make preview` | Check the narrow and wide layouts. Try the [10-sat request](docs/setup.md#verify-your-first-simulated-payment). |
| Protocol, wallet, gateway or Compose | [Build the test dependencies](docs/testing.md#tests), then run `make test` | Python and JavaScript tests, packet measurements and all four Compose profiles pass. |
| Compression | Full suite plus `./bm test-frames` and the [packet boundary sweep](docs/results/history.md#checking-packet-boundaries) | Check all supported frame sizes, byte-for-byte reconstruction, stale references and fallback. |
| Chart or measurement data | `make charts` then `git diff -- docs/results` | Every chart is reproducible from the reviewed CSVs. |

The full suite uses temporary identities and simulated radio links. Preparing dependencies may require Internet access. Keep external probes and hardware experiments separate from offline checks.

## Describe what changed

- Use focused commits. Include a regression test for a fix when possible. Explain any compatibility or upgrade requirement for the other station.
- For a user-visible change, add a short entry under the newest applicable date in [CHANGELOG.md](CHANGELOG.md). Add a new date above the last one when the day changes. Keep measurements and reproduction steps linked from the entry.
- Label results as simulation, physical radios with synthetic traffic, or funded Signet. For a timing claim, give the sample size, direction, preset, frame size, acknowledgement settings, clock boundaries and retry counts. Separate pairing from payment verification.
- Run `git diff --check`. Stage individual files and review `git diff --cached` before committing. Keep credentials, real identifiers, local notes and runtime files out of the change.

## Report a setup problem

Identify the failing step and the expected result. Include tool versions and a small reproduction using the preview or test fixtures. Rewrite error messages with placeholders. Follow the [security and privacy guide](SECURITY.md) for anything sensitive.

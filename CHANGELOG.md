# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and this
project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- Contract documentation (`docs/DESIGN.md`) resolved from the official problem pack.
- Ground-truth fixtures transcribed from the practice night (`tests/fixtures/night0.py`):
  the compiled forms of R-ATO-02 and R-ATO-03 exactly as printed in Rule Language PDF
  section 1.7, both English wordings of R-ATO-02, and the wave-derived delivery order.
- The exact expected facts map for Night 0 seq 6
  (`tests/fixtures/expected_facts_seq6.py`).
- Ground-truth test suite (`tests/test_ground_truth.py`) asserting the fixtures match
  the pack: the compiled rules against PDF section 1.7, the four-key facts map, and
  the delivery order `[1, 2, 5, 6, 7, 4, 3]`.
- Practice-night replay and diff tooling (`scripts/replay_night.py`).
- Deployment artefacts for a persistent VM: Dockerfile, docker-compose, systemd unit,
  Caddy configuration, deploy and smoke-test scripts.
- Setup, submission and video-script documentation.
- `pre-commit` configuration running ruff, ruff-format and mypy, so the team cannot
  commit broken code by accident.
- Keyword glossary covering every keyword of the Rule Language table
  (`docs/GLOSSARY.md`).
- The keyword table (`src/nightwatch/features/registry.py`): one authoritative,
  frozen, import-time-validated table of all 93 keywords the Rule Language
  PDF defines — 36 event fields, 8 built-in facts and 49 features — each with
  the PDF's Meaning column transcribed verbatim. A feature's window, counted
  event types, shared key, filters and "the current event also counts" rule are
  derived mechanically from that prose by regex, so the semantics live in one
  place and stay auditable against the PDF.
- The window helpers (`src/nightwatch/features/windows.py`): the history model,
  an inclusive-both-ends window, the shared-key reader and the dotted-path
  value reader.
- The eight built-in facts (`src/nightwatch/features/builtin.py`), each
  implemented against its own scope rule, behind a `SessionView` protocol so
  the features layer stays free of the state layer.
- The feature/fact computer (`src/nightwatch/features/evaluate.py`): six
  generic feature families (`count_events`, `count_distinct`, `sum_amount`,
  `max_amount`, `last_event`, `mins_since`) implemented once, plus
  `compute_facts` and `facts_read_by`.
- Feature and fact test suite (`tests/unit/test_features.py`): a hand-built
  14-event history with every feature's expected value written out by hand,
  window-edge and key-sharing cases, and a check that the registry matches
  the PDF's own keyword column.

### Changed
- `scripts/replay_night.py`: removed dead code in the wave-ordering helper and
  rebuilt it on a seq lookup, so it agrees with the fixture's delivery-order
  derivation.
- `docs/DESIGN.md`: corrected the "current event also counts" set. The PDF
  gives `f.payers_60m` "The current event does not count", unlike its three
  otherwise-identical siblings; and `f.out_sum_30m_inc` does count the
  current event.

### Notes
- The service is stateful by design and therefore targets a persistent VM with a
  single worker process, not a stateless serverless platform.
- The compiler does not exist yet, so the test that compiles Night 0's rules against
  PDF section 1.7 is marked pending and is un-skipped in Prompt 3.

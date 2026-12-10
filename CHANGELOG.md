# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and this
project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- Contract documentation (`docs/DESIGN.md`) resolved from the official problem pack.
- Ground-truth fixtures transcribed from the practice night (`tests/fixtures/night0.py`).
- Practice-night replay and diff tooling (`scripts/replay_night.py`).
- Deployment artefacts for a persistent VM: Dockerfile, docker-compose, systemd unit,
  Caddy configuration, deploy and smoke-test scripts.
- Setup, submission and video-script documentation.

### Notes
- The service is stateful by design and therefore targets a persistent VM with a
  single worker process, not a stateless serverless platform.

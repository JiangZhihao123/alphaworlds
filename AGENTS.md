# AlphaWorlds — development instructions

## Source of truth

Read [docs/AlphaWorlds_V0.1_SPEC.md](docs/AlphaWorlds_V0.1_SPEC.md) in full before implementation. The 13 confirmed founder decisions are binding. Proposed engineering defaults may be refined with evidence; do not silently change product decisions.

## Development discipline

- Start at M0 and follow the specification's milestone and acceptance criteria.
- Keep the scope to V0.1. Prefer mature open-source components and a modular monolith; do not build unnecessary infrastructure.
- Preserve the separation of controlled and semi-synthetic worlds, training and blind evaluation, observable data and hidden truth.
- Use Remote MCP as the sole public agent integration protocol; no proprietary agent runtime.
- Do not execute untrusted submissions on the application host. Enforce isolation, resource limits and least privilege before exposing execution.
- Never present mocks, hypothetical results or unverified scientific claims as completed functionality or evidence.
- Write and run tests; preserve reproducibility, version identifiers and data provenance. Report actual test results and blockers.
- This repository is public and MIT-licensed; never commit secrets, private datasets, or user credentials.
- Keep the MVP free, English-first, research-focused and community-oriented. Do not add payment, trading, prize competitions or complex anti-cheating systems.
- Release when the product meets its functional and safety acceptance criteria; positive scientific results and real-market transfer are not release prerequisites.

## Working process

Inspect the repository and specification, implement the smallest coherent milestone, run relevant checks, and report changes, evidence, remaining issues and next steps. Update documentation when implementation decisions change. Ask for founder approval for changes to confirmed product scope.

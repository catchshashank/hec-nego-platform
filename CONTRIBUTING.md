# Working in this repo

- **Branches.** Never commit to `main` directly. Make a branch (`<name>/<topic>`), push it
  and open a pull request. One other person reviews before merging.
- **Tests.** CI runs the session service and agent tests on every PR. Add a test with any
  change to assignment, turns, exports or guardrails.
- **Research-critical fields.** Column names and meanings in
  [docs/data-model.md](docs/data-model.md) marked *frozen* must not change once data
  collection starts. Add new columns instead.
- **Secrets.** API keys go in `infra/.env` (git-ignored) or the secrets manager, never in code.
- **Agent designs.** A design that has been used in a session is never edited: copy it
  to a new id and version.
- **Docs.** If you change an endpoint, regenerate `docs/openapi.json`:
  `cd services/session && python -c "import json; from app.main import app; print(json.dumps(app.openapi(), indent=2))" > ../../docs/openapi.json`

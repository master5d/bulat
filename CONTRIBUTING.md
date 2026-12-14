# Contributing to Bulat

Issues and pull requests are welcome.

## Issues

- **Bugs:** use the bug report template; include the version (`GET /api/v1/health` shows it), steps to reproduce and
  what you expected. Never attach real customer data — reproduce on the demo shop (`bulat demo reset`).
- **Ideas:** use the feature request template and describe the shop workflow behind the request.
- **Security problems:** do not open an issue — see [SECURITY.md](SECURITY.md).

## Pull requests

1. Keep a pull request focused on one change and describe why it is needed.
2. Run the full check from the repository root (see [README.md](README.md#local-development)):

   ```sh
   uv run pytest -q
   npm --prefix web test
   npm --prefix web run build
   ```

   The backend tests start their own PostgreSQL through pgserver.
3. Update the documentation in the same pull request when behaviour, commands or API routes change.
4. Use only fictitious data in code, tests, fixtures and screenshots. Demo tax IDs and bank requisites start with `00`.
5. New dependencies must be under a permissive license (MIT, Apache-2.0, BSD; LGPL only as a library) — GPL and
   AGPL code is not accepted. Regenerate the SBOM with `uv run bulat sbom --write`.

By contributing you agree that your contribution is licensed under the [MIT License](LICENSE).

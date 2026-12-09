# EliteAxis Global Engine

<p align="center">
  <img src="https://tanvirsparklegifts.github.io/assets/eliteaxis-global-logo.svg" alt="EliteAxis Global logo" width="150">
</p>

<p align="center">
  <a href="https://tanvirsparklegifts.github.io/">EliteAxis Global portfolio</a> · <a href="https://github.com/tanvirsparklegifts">GitHub profile</a>
</p>

**Python / FastAPI backend foundation for the EliteAxis digital product ecosystem**

[![Python CI](https://github.com/tanvirsparklegifts/elite-axis-engine/actions/workflows/python-ci.yml/badge.svg)](https://github.com/tanvirsparklegifts/elite-axis-engine/actions/workflows/python-ci.yml)

An in-development backend baseline for exploring modular API design, configuration boundaries, and testable service foundations. This repository is a learning and portfolio project—not a production financial platform.

## Implemented today

- FastAPI application entry point in `app/main.py`.
- Environment-backed settings using Pydantic Settings.
- Fail-closed startup validation for distinct signing and vault-encryption secrets.
- Root metadata and application-level health endpoints.
- API smoke tests for the root endpoint, health endpoint, and generated OpenAPI schema.
- A separate sandbox payment webhook demo with HMAC verification, SQLite-backed event deduplication, and atomic order-state persistence.

## Technology

- Python 3.11+
- FastAPI
- Pydantic Settings
- pytest and HTTPX for tests
- GitHub Actions for continuous integration

## Run locally

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
pip install pytest httpx
```

Set two different secrets (each at least 32 characters) before starting the app:

```bash
export SECRET_KEY='replace-with-a-long-random-signing-secret'
export VAULT_ENCRYPTION_KEY='replace-with-a-different-long-random-vault-secret'
uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000/docs` for the OpenAPI interface.

Run tests:

```bash
PYTHONPATH=. python -m pytest -q
```

Tests use test-only secrets injected by the fixture. Never reuse those values outside the test suite.

## Authenticated reconciliation API

- `GET /api/v1/reconciliation/mismatches` — tenant-scoped mismatch review.
- `PATCH /api/v1/reconciliation/mismatches/{mismatch_id}/resolution` — operator/admin resolution with audit history.

## Identity and authentication

- [Tenant Identity and Authentication](docs/architecture/tenant-identity-and-authentication.md) — PostgreSQL tenant membership, administrator bootstrap, and login API.

## Production readiness

- [Production Readiness Roadmap](docs/roadmap/production-readiness.md) — verified scope, production blockers, and release gates.

## Architecture and partnership materials

- [Architecture overview](docs/architecture.md)
- [Payment webhook production blueprint](docs/architecture/payment-webhook-production-blueprint.md)
- [Statement import and reconciliation](docs/architecture/statement-import-reconciliation.md)
- [PostgreSQL webhook foundation and migration guide](docs/architecture/postgresql-webhook-foundation.md)
- [PostgreSQL migration scripts](migrations/postgresql/)
- [Payment Integration Partner Kit](docs/partnerships/payment-integration-partner-kit.md)
- [Provider Partner Shortlist & Due Diligence](docs/partnerships/provider-partner-shortlist.md)
- [Payment integration service scope](docs/partnerships/payment-integration-services.md)
- [Merchant integration discovery intake](docs/partnerships/merchant-integration-intake.md)
- [Sandbox webhook demo](examples/payment-webhook-demo/)

## Configuration and security

- Do not commit secrets, production credentials, signing keys, or customer data.
- Use a secrets manager or protected environment variables for deployments.
- Keep `SECRET_KEY` and `VAULT_ENCRYPTION_KEY` distinct.
- The current `/health` endpoint reports application process health only; it does not check databases, queues, payment providers, or other dependencies.

## Project status and roadmap

**Status: early development.** Before production use, this project needs authentication and authorization implementation with negative-path tests, database migrations, dependency health checks, observability, rate limiting, threat modelling, deployment hardening, and independent security review.

The payment webhook example is sandbox-only and is not a production payment integration. No payment processing, custody, banking, or regulated financial capability is claimed.

## Engineering workflow

GitHub Actions runs the test suite on pushes and pull requests. Changes should include focused tests and documentation describing observable behavior.

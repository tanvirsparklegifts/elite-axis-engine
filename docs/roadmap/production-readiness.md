# EliteAxis Global Engine — Production Readiness Roadmap

**Status date:** 2026-12-09  
**Repository:** `tanvirsparklegifts/elite-axis-engine`  
**Release posture:** engineering foundation and sandbox examples only; not a live payment service.

## Verified implementation

The following capabilities exist in the repository and are covered by the current CI workflow:

- Raw-body HMAC-SHA256 webhook verification in the isolated example.
- PostgreSQL webhook inbox/outbox persistence with tenant boundaries and duplicate-event conflict checks.
- Atomic outbox claiming with worker leases, expired-lease recovery, lease-owner enforcement, retry scheduling, and dead-letter handling.
- Provider-neutral CSV statement parsing with normalized-field allowlisting, size/row limits, duplicate transaction detection, and strict value validation.
- Idempotent statement import scoped by tenant, provider, provider account, environment, and file digest.
- Reconciliation mismatch persistence, explicit complete-period coverage attestation, and tenant-scoped mismatch status transitions.
- Append-only resolution history with actor UUID, status transition, and required operator note.
- Tenant-scoped PostgreSQL identity, database-backed login, JWT authentication, and role-protected mismatch review/resolution APIs.
- Login throttling with independent sliding-window buckets for source IP and normalized account identifier, plus unit/API tests.
- PostgreSQL 16 integration tests in GitHub Actions, including concurrency and migration coverage.

A passing CI run validates the tested code paths in the CI environment only. It does not establish production deployment, PSP certification, regulatory compliance, or live settlement correctness.

## Production blockers

These items are deliberately not represented as complete:

1. **Provider selection and approval:** no provider-specific integration is certified. A provider partner/referral account is not the same as an API integration approval or merchant-processing agreement.
2. **Provider adapter:** no selected PSP's official API, webhook signature rules, idempotency behavior, refund/reversal semantics, settlement report, or sandbox has been implemented and verified.
3. **Identity and tenant authorization:** database-backed tenant membership and 15-minute JWT login exist. Login throttling is process-local and is only an application-layer safety net; distributed edge/gateway limits, MFA or managed identity, password recovery, account lifecycle controls, and signing-key rotation remain pending.
4. **Application API:** tenant login and authenticated mismatch list/resolution APIs now exist. Merchant checkout, webhook ingestion, secure statement upload, and broader merchant configuration APIs are not exposed.
5. **Infrastructure:** no approved production PostgreSQL instance, secret manager, secure statement-delivery path, deployed worker, scheduler, alerting, backup/restore procedure, or disaster-recovery plan is configured.
6. **Security and compliance:** no independent security review, provider certification, PCI scope assessment, privacy/data-processing review, retention schedule, or incident-response procedure has been completed.
7. **Commercial operations:** provider partner terms, client contracts, pricing, support SLA, and referral commission eligibility must be confirmed in writing before making commercial claims.

## Recommended delivery sequence

### Gate 1 — Provider and merchant requirements
- Select one provider based on written eligibility for the intended merchant geography and business model.
- Obtain official API documentation, sandbox credentials, webhook test tooling, statement format, and written partner/merchant terms.
- Confirm which party owns KYC/AML, disputes, refunds, chargebacks, settlement, customer support, and data-controller/processor responsibilities.
- Keep provider account ownership and fund settlement directly between the merchant and its authorized provider.

### Gate 2 — Provider adapter and contract tests
- Implement a dedicated adapter for the selected provider; do not infer behavior from a generic API.
- Verify exact raw-body signature and replay/timestamp rules.
- Define provider event-to-internal-state mappings, stable idempotency keys, retry behavior, and out-of-order event handling.
- Map provider statement fields and provider-verified transaction timestamps.
- Run sandbox tests for success, decline, timeout, duplicate, delayed webhook, refund, reversal, dispute, and settlement reconciliation.

### Gate 3 — Authentication and application API
- Select and configure a trusted identity issuer and protect its signing keys.
- Configure the managed identity/database environment and run migrations 001-004.
- Provision the first tenant administrator using the trusted CLI; never expose bootstrap through HTTP.
- Add distributed login rate limiting at the trusted edge/gateway; the current in-process limiter is not sufficient for multi-worker or multi-instance deployments.
- Add MFA or managed identity, password recovery, and account lifecycle controls.
- Wire auth dependencies into each route and prove cross-tenant isolation in API-level tests; token claims must only be issued after server-side membership checks.
- Enforce tenant membership and permission checks at every API boundary; never accept a tenant ID from a request as proof of access.
- Add authenticated APIs for merchant integration configuration, webhook status, and secure statement upload. Tenant-scoped mismatch review and resolution endpoints now exist.
- Add request limits, file scanning/validation, secure upload handling, and audit logging.

### Gate 4 — Infrastructure and release
- Provision managed PostgreSQL and managed secrets outside source control.
- Deploy the API and outbox worker separately with least-privilege database roles.
- Add a secure provider statement delivery workflow, scheduled reconciliation, monitoring, alerting, backups, and restore drills.
- Complete provider UAT/certification and independent security/privacy review.
- Release to one controlled pilot merchant before wider availability.

## Login throttling behavior

The login endpoint applies independent sliding windows: 30 attempts per source IP per 60 seconds and 10 attempts per normalized account per 900 seconds. Both buckets must permit the request. The source address comes from the ASGI connection peer; client-supplied forwarding headers are ignored. Requests over either limit receive a generic HTTP 429 response.

The limiter stores counters in process memory. It resets on restart and is not shared between workers or instances. Production must add a trusted edge/gateway limiter (and preferably a shared distributed limiter) with proxy trust configured only for the actual deployment topology. Do not treat this control as complete brute-force protection.

## Explicit non-goals

EliteAxis Global must not claim to be a bank, payment processor, Merchant of Record, custodian, licensed PSP, or approved partner unless that status is independently established in writing. The engineering service does not collect, pool, hold, or route customer or merchant funds. No production credential, seed phrase, card data, or customer personal data belongs in this repository.

# Merchant Payment Integration — Discovery Intake

Use this checklist before estimating or accepting a payment integration. Do not send passwords, API keys, card data, CVV, or wallet seed phrases in this document or ordinary email.

## A. Business and provider
- Merchant legal/business name:
- Merchant website and product:
- Country of establishment:
- Countries where customers are located:
- Payment provider and product:
- Is the merchant's provider account approved and active? (Yes / No / In progress)
- Is the requested work covered by the provider's terms and merchant account approval? (To be confirmed by merchant)

## B. Checkout requirements
- Hosted checkout, embedded checkout, or provider SDK:
- One-time payments, subscriptions, or both:
- Required currencies:
- Expected payment methods (provider-supported only):
- Customer journey and frontend framework:
- Required success, cancel, and pending return URLs:

## C. Backend and data
- Backend language/framework:
- Existing order database:
- Order ID format:
- Required order/payment states:
- Existing authentication/authorization:
- Hosting/deployment environment:
- Required environments (sandbox, staging, production):

## D. Webhooks and operations
- Provider webhook documentation URL:
- Required event types:
- Webhook endpoint ownership and deployment:
- Provider signature scheme and timestamp/replay requirements:
- Retry behavior and acknowledgement deadline:
- Expected event volume:
- Reconciliation requirements:
- Monitoring and alert recipient:

## E. Delivery and acceptance
- Target delivery date:
- Technical contact:
- Sandbox test account available? (Yes / No)
- Test cases required:
- Acceptance criteria:
- Post-launch support expectation:
- Change-control contact:

## F. Security and compliance boundary
- Merchant confirms it owns the provider account and receives settlement directly.
- Merchant confirms it will supply sandbox access through an approved secret-sharing method.
- No production secrets or customer payment data are included in this intake.
- PCI scope and any applicable legal/regulatory obligations are determined by the merchant and its qualified advisers/provider.
- Refunds, disputes, chargebacks, tax, and settlement remain under the merchant/provider relationship unless separately contracted and authorized.

## Initial technical review
- Provider API and webhook capabilities verified against official documentation:
- Authentication and credential scopes:
- Signature verification and replay controls:
- Durable idempotency design:
- State-transition and out-of-order event handling:
- Retry/dead-letter and reconciliation design:
- Data retention and privacy considerations:
- Open risks and assumptions:

**Estimate only after** the provider, checkout flow, backend, event model, sandbox access, and acceptance criteria are sufficiently clear.

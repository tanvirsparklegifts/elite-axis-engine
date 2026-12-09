# EliteAxis Global — Payment Integration Partner Kit

**Business positioning:** Founder-led independent technology provider  
**Founder:** Md Tanvir Ahammed Tonmoy  
**Website:** https://tanvirsparklegifts.github.io  
**GitHub:** https://github.com/tanvirsparklegifts  
**Primary stack:** Python, FastAPI, REST APIs, webhook automation, backend integrations

> EliteAxis Global is presented as a founder-led independent technology provider. Do not claim incorporation, regulatory authorization, or an official provider partnership unless separately verified and approved.

## Services offered

- Hosted checkout and payment API integration for merchant-owned provider accounts.
- Webhook receiver implementation with raw-body signature verification.
- Idempotent event processing, payment/order state synchronization, and reconciliation workflows.
- Subscription lifecycle and billing automation.
- Technical merchant onboarding and integration support.

## Operating boundaries

- The merchant owns its payment-provider account and receives settlement directly from that provider.
- EliteAxis Global does not collect, pool, transmit, or hold customer or merchant funds.
- EliteAxis Global does not request or store card numbers, CVV, passwords, API secrets, or wallet seed phrases.
- Use provider-hosted checkout/tokenization and least-privilege API credentials.
- Do not market EliteAxis Global as a payment processor, money service, merchant of record, or licensed financial institution.

## Technical evidence

The sandbox webhook example in this repository demonstrates:

- HMAC-SHA256 verification over the exact raw request body.
- Rejection when the webhook secret is missing.
- Input and payment-status validation.
- SQLite-backed unique event IDs and atomic order-state persistence for a single-node demo.
- CI tests for invalid signatures, successful processing, duplicate events across client instances, unsupported statuses, missing secrets, and malformed payloads.

Repository path: `examples/payment-webhook-demo/`

**Important:** This is an educational single-node sandbox. SQLite is not a production multi-instance payment datastore. A production implementation must use managed PostgreSQL or an equivalent durable database, provider-specific signature and replay controls, a transactional inbox/outbox, asynchronous processing, retries/dead-letter handling, reconciliation, monitoring, and security review.

## Partnership target assessment

### 1. 2Checkout / Verifone — first application target

Official Developer Partner page: https://www.2checkout.com/partners/developer/  
Registration: https://avangate.my.salesforce-sites.com/referral/

2Checkout publicly describes a Developer Partner route for developers integrating API or hosted checkout for customers, with referral revenue opportunities and technical resources. Its signup form requests name, email, website, company name, country, street address, city, state/province, postal code, and additional contact details. The public page describes reach across 200+ markets, but does not itself confirm Bangladesh-based partner approval or payout eligibility. Confirm these with the partner team before relying on commissions.

### 2. Paddle — second application / technical ecosystem target

Partner overview: https://www.paddle.com/partners  
Developer partner documentation: https://developer.paddle.com/partners/

Paddle describes integration and referral partnership tracks, plus embedded billing and OAuth-connected apps. Its supported-seller country documentation lists Bangladesh, which is useful for seller-country eligibility but is **not** proof that every Paddle partner or referral program is open to Bangladesh-based applicants. Ask Paddle to confirm partner acceptance, contracting party requirements, and payout method for a Bangladesh-based founder-led provider.

Supported seller countries: https://developer.paddle.com/concepts/sell/supported-countries-locales/

### 3. PayPal Developer Referral — do not apply from Bangladesh

Official program: https://developer.paypal.com/community/referral-program/

The current official FAQ states that this referral program is available only to individuals or businesses based in the United States and Canada, and requires a PayPal Business account for commission payouts. Bangladesh is outside the stated eligibility. Do not submit an application using another person's or another country's details.

## Application checklist

Before submitting any external application, confirm:

- Exact legal/contracting name to use (or explicitly state founder-led / unincorporated if the form permits).
- Accurate street address, city, division/province, and postal code.
- A business contact email and reachable phone number.
- Public portfolio and GitHub URLs.
- Whether the program accepts Bangladesh-based applicants and how commissions are paid.
- Referral attribution rules, minimum activity, tax documentation, and agreement terms.

Never fabricate a registered-company number, tax ID, local bank capability, partner status, customer references, or merchant volume. Never submit an application that requires a legal entity or payout account the applicant does not have.

## Outreach message

**Subject:** Developer Integration Partnership — EliteAxis Global

Hello Partner Team,

I lead EliteAxis Global, a founder-led independent technology provider based in Bangladesh. We build Python/FastAPI backend integrations for software and e-commerce businesses, including hosted checkout integration, signed webhook handling, idempotent event processing, order/payment synchronization, and subscription automation.

We are interested in your Developer / Integration Partner program and would like to confirm whether Bangladesh-based independent developers can participate, what business or contracting documentation is required, and which commission or referral payout methods are available.

Our public portfolio: https://tanvirsparklegifts.github.io  
GitHub: https://github.com/tanvirsparklegifts  
Sandbox webhook example: https://github.com/tanvirsparklegifts/elite-axis-engine/tree/main/examples/payment-webhook-demo

We work only as a technical integration provider. Merchants contract with your platform directly, receive settlements directly, and retain control of their payment accounts. We do not collect or hold third-party funds or payment credentials.

Regards,  
Md Tanvir Ahammed Tonmoy  
Founder & Chief Technology Architect  
EliteAxis Global

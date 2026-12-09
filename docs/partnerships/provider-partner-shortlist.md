# Payment provider and partner route shortlist

**Research date:** 9 December 2026  
**Business:** EliteAxis Global, founder-led independent technical integration provider  
**Rule:** A public partner page is not proof of approval, regulatory authorization, payout eligibility, or permission to represent a provider.

## Priority 1 — PAYJN: Bangladesh local pay-in / payout partner candidate

- Partner programme: https://www.payjn.com/partners/
- Company information: https://www.payjn.com/company/
- Developer overview: https://www.payjn.com/developers/
- Contact: sales@payjn.com

PAYJN publicly describes a partner / reseller programme for consultants, software vendors, and payment platforms. Its market list explicitly includes Bangladesh and names bKash, Nagad, and Upay. It describes wholesale-rate and net-revenue-share models, but says rates and payout terms are agreed individually and in writing.

Important constraints and verification gates:
- The partner brief asks for the websites/apps of one or two real merchants, their expected volume, and their collections/payout needs. Do not invent merchant leads or volume.
- Merchant products are reviewed individually; the merchant must have its own website/app and integrate PAYJN.
- The partner must not receive, hold, or forward merchant/customer funds.
- Production API host, credentials, and official schema are provided privately after merchant onboarding; public examples are explicitly illustrative, not production API contracts.
- The website's statements are vendor claims, not independent confirmation of licensing or local regulatory permissions. Its public terms describe third-party upstream processing but do not identify the contracting legal entity or name Bangladesh-specific regulated partners/licence details. This is a material due-diligence gap. Bangladesh Bank publishes the list of MFS providers and authorized PSO/PSP entities at https://www.bb.org.bd/en/index.php/financialsystems/paysystems; its page describes licensing oversight for payment service providers and operators. Ask PAYJN to identify the exact Bangladesh-licensed upstream PSO/PSP, the contractual and settlement chain, and the legal basis for each method. Before any referral or implementation, request the contracting legal entity and registration details, relevant licenses/regulated-entity relationships for Bangladesh routes, settlement flow, safeguarding/complaints responsibilities, AML/KYC allocation, data processing terms, API security specification, sandbox access, SLA, refund/dispute handling, and written partner agreement.
- Do not work with prohibited or unclear merchant categories. Require documented merchant business model and provider approval.

**Assessment:** Strongest immediate geographic fit for a Bangladesh-local payment integration conversation, but only a candidate pending due diligence and actual merchant pipeline. Do not sign, refer a merchant, publish a partner claim, or build against production endpoints until the legal entity, regulatory chain, settlement path, and written agreement are independently checked.

## Priority 2 — 2Checkout / Verifone: global checkout and subscriptions

- Developer Partner: https://www.2checkout.com/partners/developer/
- Partner programme: https://www.2checkout.com/partners/

The official programme describes API or hosted-checkout integrations for customers, technical resources, and referral revenue. EliteAxis already has an active standard Referral account and referral URL. That is not the same as Developer Partner approval or API certification.

Next action: follow up on the existing email to referrals@2checkout.com. Ask for the Developer Partner application path, Bangladesh-based partner acceptance, payout methods, technical portal access, and the distinction between the active Referral account and Developer Partner onboarding. Do not send a duplicate request while the existing email is awaiting a response.

## Priority 3 — Visa Acceptance Solutions: technology partner pathway

- Official guide: https://docs.visaacceptance.com/experience/tech-partner/get-started/overview/

The official guide says software vendors and platform developers can register a software solution, integrate payment services, refer merchants, and potentially earn commission under the partner agreement. It does not establish Bangladesh-based applicant eligibility or local merchant coverage for this use case.

Next action: request eligibility and commercial details before investing in a provider-specific adapter. Treat this as a medium-term platform partnership, not an immediate Bangladesh merchant route.

## Lower priority / conditional

### PayU India
- Partner overview: https://docs.payu.in/docs/payu-partner-program-overview

The official documentation describes a partner API/referral programme and names freelancers, developers, and small businesses as potential partner types. This documentation is on PayU India. It is not evidence that the same programme covers Bangladesh-based merchants or Bangladesh payment rails. Revisit only if a real India-market merchant lead exists and PayU confirms applicant and merchant eligibility.

### GoCardless / Mollie
- Partner page: https://gocardless.com/partner-with-us

The partner page describes integration approval and revenue share for bank-payment collections, with coverage focused on supported bank schemes and countries. The page also states GoCardless is now part of Mollie. This is not a first choice for Bangladesh-local bKash/Nagad flows; consider only for an eligible UK/EU/AU merchant use case after confirming current product, country and contracting eligibility.

## Application / onboarding rules

1. Use accurate identity, country, business status, and contact details. If the business is not incorporated, say founder-led / unincorporated where the form permits.
2. Never fabricate a company registration, tax ID, merchant list, processing volume, client reference, license, or provider approval.
3. Keep referral, technology-partner, reseller, and developer-access statuses distinct.
4. The merchant contracts directly with the approved provider and receives settlement directly. EliteAxis remains a technical integration provider unless a separate written agreement and legal review explicitly authorize another role.
5. Never collect, pool, route, or hold customer/merchant funds, card data, passwords, API secrets, or wallet credentials.
6. Do not build a live adapter until official API documentation, sandbox credentials, webhook signature rules, idempotency semantics, settlement/reversal behavior, and support escalation are confirmed.

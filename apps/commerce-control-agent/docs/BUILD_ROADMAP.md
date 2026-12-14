# Commerce Control Agent — build roadmap

## Architecture
- Storefront: WooCommerce.
- Payments: Paystack, subject to Nigerian merchant onboarding and international-card activation.
- Fulfilment: Printful, subject to account/billing verification and selected-product/destination checks.
- Operations app: FastAPI service on Render.
- Data store: PostgreSQL for durable event, alert, order-link and approval records.
- Automation: signed provider webhooks first; a background worker/queue can be added for retries and longer tasks.
- Marketing: Metricool for organic scheduling and analytics after a separate brand and social accounts exist.
- Paid ads: Meta Marketing API only after business/ad account permissions are approved.
- Notifications: email or Telegram after the owner chooses a channel and credentials are configured.
- AI layer: optional model API for classification, copy drafts and analysis; deterministic event handling remains the source of truth for money and order state.

## Phase 1 — Monitoring foundation (this commit)
Protected dashboard and health endpoint; PostgreSQL/SQLite data model; signature verification for Paystack, WooCommerce and Printful; event deduplication; basic payment/order/fulfilment alerts; approval record structure; connector readiness view; customer-data minimisation.

Not yet enabled: live integrations, order submission, customer notifications, AI API calls, publishing, ad buying, refunds or payouts.

## Phase 2 — Connect store and payments
1. Create a separate WooCommerce store and owner-controlled administrator account.
2. Open/verify Paystack merchant account; confirm international card processing and settlement currency.
3. Configure webhook secrets on Paystack and WooCommerce.
4. Add signed webhook endpoints and test provider test events.
5. Match Paystack references to WooCommerce order IDs.
6. Verify success, failure, duplicate, refund and payout/settlement scenarios.
7. Run end-to-end test orders before public launch.

Release gate: no live orders until payment verification, refund policy, customer emails and reconciliation have passed tests.

## Phase 3 — Fulfilment
1. Verify Printful account and billing method.
2. Select two initial garment SKUs and verify sizes, print locations, colour availability and shipping destinations.
3. Order physical samples.
4. Configure Printful/WooCommerce integration.
5. Receive Printful webhooks and record production/shipping/tracking events.
6. Reconcile a test order from checkout through delivery.

Release gate: no customer-facing delivery estimate until product-specific routes and sample quality have been checked.

## Phase 4 — Owner notifications and customer support
- Primary: owner email alerts to the owner's existing inbox, sent using a separate sender address on the new retail brand's verified domain.
- Secondary: installable dashboard/PWA with Android browser push notifications using a service worker, VAPID keys and an approved device subscription.
- Telegram is not part of the selected design.
- Notify owner about successful payments, order failures, shipment/tracking and exceptions; create daily sales and fulfilment briefs; add FAQ support drafts and an approval queue; set privacy controls and retention policy.

## Phase 5 — Marketing automation
1. Establish brand identity and separate social accounts.
2. Connect the brand to Metricool.
3. Generate content drafts using approved product facts and mockups.
4. Schedule approved posts.
5. Measure clicks and conversion with privacy-respecting analytics.
6. Add Meta Ads insights after account permissions are verified.
7. Add campaign creation only with hard spending caps and per-campaign approval.

## Phase 6 — Production hardening
Move from prototype storage to durable PostgreSQL and reliable web compute; add queue-backed worker for long-running/retryable jobs; add webhook audit/replay protection, monitoring and backups; add rate limits, audit trail and secure access controls; add automated integration tests; separate staging and production credentials.

## Cost controls
No paid Render service, database or advertising account without explicit approval of recurring costs. Render free Postgres is temporary (30-day expiry) and free web services are not recommended for production commerce. Use free resources only for a non-customer-facing prototype. No model API calls until an AI budget is chosen. No customer orders before payment and fulfilment have passed end-to-end testing.

# Commerce Control Agent

A separate commerce operations application for a global print-on-demand retail brand. This project is isolated from Ovelstra Business Studio and HIS RISEN Films.

## Phase 1 contains

- Protected operations dashboard.
- PostgreSQL/SQLite event ledger.
- Verified webhook receivers for Paystack, WooCommerce and Printful.
- Duplicate-event protection and basic alerts.
- Approval queue foundation.
- Connector-readiness view that does not pretend unconnected services are live.

This is a monitoring prototype, not a live store. No payment processor, WooCommerce shop, Printful account, social account or advertising account is connected yet. Do not publish products or accept customer payments through this prototype.

## Documentation

- Agent roles: docs/AGENT_ROLES.md
- Build roadmap: docs/BUILD_ROADMAP.md

## Local development

Requires Python 3.11+.

    python -m venv .venv
    source .venv/bin/activate
    pip install -r requirements.txt
    cp .env.example .env
    uvicorn app.main:app --reload

Set a long random DASHBOARD_TOKEN in .env, then open http://127.0.0.1:8000. The dashboard asks for the token and keeps it only in the current browser session.

The default local database is SQLite. Use PostgreSQL for deployment. Do not use SQLite on an ephemeral hosting filesystem for live commerce data.

Run tests:

    python -m unittest discover -s tests -v

## Webhook endpoints

- POST /webhooks/paystack
- POST /webhooks/woocommerce
- POST /webhooks/printful

Each endpoint rejects requests if its signing secret is not configured or the signature is invalid. Secrets must be stored in the hosting provider's protected environment settings, never committed to Git.

Paystack: set PAYSTACK_WEBHOOK_SECRET to the current webhook signing secret (whsec_...). A legacy x-paystack-signature verifier is also supported when PAYSTACK_SECRET_KEY is configured.

WooCommerce: set WOO_WEBHOOK_SECRET to the secret used when creating the webhook. The receiver verifies X-WC-Webhook-Signature.

Printful: set PRINTFUL_WEBHOOK_SECRET_HEX to the hexadecimal secret key associated with the Printful Webhook v2 configuration. The receiver verifies x-pf-webhook-signature.

## Security and operating boundaries

- Signatures are checked against the raw request body before JSON is trusted.
- Events are deduplicated.
- Stored webhook payloads are redacted to minimise customer personal data.
- Dashboard APIs require X-Dashboard-Token.
- This prototype records approval decisions but does not execute refunds, transfers, ad spend, price changes or cancellations.
- A successful Paystack charge event is distinct from a payout/settlement reaching the business bank account.
- Configure HTTPS before adding real webhook URLs.

## Owner notifications

Email alerts to the owner's inbox are primary. Android/browser push from the installable dashboard/PWA is secondary.

Required environment variables:

- `RESEND_API_KEY`: a Resend sending API key.
- `ALERT_EMAIL_FROM`: a sender on the new retail brand's verified domain.
- `ALERT_EMAIL_TO`: the owner's Gmail/inbox destination.
- `VAPID_PUBLIC_KEY`: the public application-server key used by the browser.
- `VAPID_PRIVATE_KEY`: the corresponding private key or the path to a protected PEM secret file.
- `VAPID_SUBJECT`: a contact URI such as `mailto:alerts@yourbranddomain.com`.
- `APP_PUBLIC_URL`: the HTTPS dashboard address included in owner alerts.

For a new push-key pair, install the project dependencies and run `vapid --gen`; the VAPID tool documents `vapid --applicationServerKey` for printing the browser public key. Store the private PEM outside Git (for example, as a protected host secret file) and set `VAPID_PRIVATE_KEY` to its file path. A VAPID key pair must remain stable: rotating it requires browsers to subscribe again.

Never use the Ovelstra or HIS RISEN sender identities for the retail brand. Never commit Resend or VAPID secrets to Git. The browser push public key is safe to expose to authenticated dashboard clients; the private key is not. The dashboard has an explicit button so the owner can grant browser notification permission and register that device. On Android, open the dashboard in Chrome and use the browser menu to install/add it to the home screen.

New webhook alerts are queued as background delivery tasks. Email requests use Resend's HTTPS API and an idempotency key; push delivery uses the Web Push protocol with VAPID. Delivery results and invalid/expired push subscriptions are recorded. A channel stays inactive until its credentials and destination/device subscription are configured.

Telegram is not part of the selected design.

## Hosting

Render deployment is intentionally not configured in this first commit. A durable PostgreSQL plan, hosting budget, secrets and production notification route must be chosen before creating billable resources. Render free Postgres databases expire after 30 days and free web services are not intended for production commerce.

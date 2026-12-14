# Commerce Control Agent — role map

The system uses specialised modules with one shared event ledger. "Agent" means a bounded role with explicit permissions, not an unrestricted AI with access to money or customer accounts.

## 1. Owner / Approval Steward (human)
Final authority for money, customer exceptions and brand decisions. Approves refunds, cancellations, price changes, discounts, new ad budgets and campaign launches. Can pause integrations and automation. Owns credentials and policy.

## 2. Sales & Checkout Watcher
Receives WooCommerce order and checkout events and Paystack payment webhooks. Distinguishes pending, failed and successful charges. Detects duplicate callbacks and links payment references to store orders. Flags failed payments, repeated checkout attempts and paid orders missing an order match. Read events and create alerts only.

## 3. Payment & Settlement Reconciler
Matches successful charges to orders; tracks fees, currency and gross amount; separately records settlement/payout activity; flags unmatched payments, delayed settlements, refunds and chargebacks. Read/report only; cannot initiate transfers or refunds.

## 4. Order & Fulfilment Coordinator
Submits eligible paid orders after approval, tracks Printful order acceptance, production, shipping and tracking, flags failures/delays/address problems, updates tracking where supported. Cannot cancel or replace orders without approval.

## 5. Customer Experience Assistant
Answers approved questions about sizes, materials, delivery estimates, returns and tracking. Drafts replies for complaints, refunds, damaged goods and disputes. Escalates chargebacks, legal threats and personal-data requests. Cannot issue refunds or policy exceptions.

## 6. Product & Merchandising Analyst
Monitors product availability, variant stock, production/shipping costs and contribution margins. Recommends products to feature, pause or test. Cannot publish price or product changes without approval.

## 7. Content Studio Agent
Turns approved mockups and product facts into scripts, captions and creative briefs. Prepares batches of short-form posts for TikTok, Instagram and Facebook. No invented product features, fake testimonials, fake scarcity or unapproved discounts.

## 8. Social Publisher & Community Monitor
Schedules approved content through the connected publisher, tracks post status and analytics, flags buying questions and routes social enquiries into the support queue. Sensitive replies remain drafts.

## 9. Paid Campaign Analyst
Reads Meta campaign spend, reach, clicks, conversions and cost per purchase. Recommends budget changes, pauses and creative tests. Requires Meta app permissions, business assets, billing and compliant conversion tracking. Launches and budget changes require owner approval and a hard cap.

## 10. Finance & Daily Briefing Agent
Summarises orders, gross sales, refunds, fees, shipping, production costs and advertising spend. Reports cash settlements separately from sales. Calculates estimated contribution profit by product and currency. Read/report only.

## Autonomy levels

| Level | Allowed activity | Examples |
|---|---|---|
| A0 — Observe | Read and report | Watch sales, shipping and campaign data |
| A1 — Draft | Prepare but do not execute | Captions, customer replies, product edits, ad proposals |
| A2 — Routine | Reversible, pre-approved work | Schedule an approved post, add tracking, send standard order notice |
| A3 — Restricted | Human approval required | Refunds, transfers, cancellations, price changes, discounts, ad budget changes and new campaign launches |

Initial release operates at A0/A1. A2 is enabled only after integrations are tested. A3 remains human-approved.

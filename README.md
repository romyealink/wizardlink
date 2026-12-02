# Wizard Link

A subscription-based link-in-bio service. Each owner has a private studio. Solo includes one brand for $9/month. Multi-brand includes up to five for $19/month. The owner can draft a page for free and publish after email verification and payment.

## Run locally

Use Python 3.12. In the repository root:

```sh
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Open http://localhost:8000. Local development uses SQLite and prints email verification and reset links to the console. To test the operator console, run `python manage.py createsuperuser` and visit `/admin/`. Use a Stripe sandbox to test paid publishing. The checkout return page never grants publishing access.

## Deploy on Railway

1. Create a Railway project, add PostgreSQL, and deploy a web service from **romyealink/wizardlink**, branch **main**. The Dockerfile installs the pinned dependencies and collects static assets. The Railway pre-deploy command applies migrations. The web server listens on Railway's assigned port.
2. Generate a public HTTPS domain for the web service. Use a permanent branded domain before distributing printed QR codes. Every QR contains that origin.
3. Set the web service variables below and redeploy. A typical database reference for a service named Postgres is `${{Postgres.DATABASE_URL}}`. Generate a secret locally with `python -c "import secrets; print(secrets.token_urlsafe(64))"`.
4. Configure SMTP and Stripe, then verify a sandbox signup, email verification, checkout, published page, QR, and cancellation before accepting payments. Enable PostgreSQL backups and test a restore into staging. Logos are resized to small WebP images stored in the database alongside the page snapshot. A database backup includes both.
5. Run `python manage.py createsuperuser` inside the deployed service for the platform admin. To run daily billing reconciliation and expired-data cleanup, add a separate Railway scheduled service from this image to the same environment, with the web service's variables, command `python manage.py maintenance`, and a daily cron such as `0 5 * * *`. Use cron-service settings without the web health check.

| Variable | Value |
| --- | --- |
| DATABASE_URL | Railway PostgreSQL connection string. Required on Railway. |
| SECRET_KEY | Persistent random Django secret. Required on Railway. |
| APP_URL | Canonical public HTTPS origin. Defaults to the generated Railway public domain when available. |
| EMAIL_HOST, EMAIL_PORT | SMTP endpoint and port. Defaults to port 587. |
| EMAIL_HOST_USER, EMAIL_HOST_PASSWORD | SMTP credentials for verification and recovery. |
| EMAIL_USE_TLS, DEFAULT_FROM_EMAIL | STARTTLS flag (default true) and verified sender address. |
| STRIPE_API_KEY | Restricted platform key with customer, checkout session and portal session access and subscription/invoice read access. |
| STRIPE_WEBHOOK_SECRET | Signing secret of this environment's event destination. |
| STRIPE_SOLO_PRICE_ID | Monthly recurring USD price for $9. |
| STRIPE_MULTI_PRICE_ID | Monthly recurring USD price for $19. |

Set secrets in Railway variables. Use separate database, Stripe sandbox keys, prices and webhook secret for staging. The health endpoint is `/health/`; it checks database connectivity.

## Stripe settings

Create both recurring prices in your platform Stripe account. Enable the customer portal for payment method updates, invoices, and cancellations at the end of the paid period. Allow changes between these two prices and configure downgrades to take effect at period end. Enable failed-payment emails in Stripe. Register `https://YOUR-DOMAIN/api/stripe/` for checkout.session.completed, checkout.session.async_payment_succeeded, invoice.paid, invoice.payment_failed and customer.subscription.created/updated/deleted. Each signed notification retrieves the current subscription before updating access. Match API keys, price IDs and webhook endpoints to the same mode.

## How publishing works

- Every brand has a private editor, an immutable-until-republished public snapshot, and a permanent QR at `/q/<brand UUID>/`. Old published handles redirect after a rename.
- Owners can arrange links, social links and headings, upload a logo, switch themes and customize colors. Per-brand analytics counts page views and outbound clicks in daily aggregates.
- On Solo, only the owner's selected primary brand can be public. Choose the primary in the studio before downgrading. Other pages retain their drafts and last published version.
- Failed renewal allows seven days from the invoice finalization time. A confirmed cancellation takes effect when the paid period ends. A suspended page stays offline even after a subscription is restored.
- The maintenance command clears brand pages and reserved handles 90 days after confirmed subscription expiry. Invalid webhook signatures are rejected before subscription data is read.
- Visitors can report a public page. Platform admins review reports and suspend or restore the brand in Django admin. Admin changes appear in the admin log.

## Verification

```sh
python manage.py check
python manage.py test
python manage.py collectstatic --noinput
```

Supplying a PostgreSQL DATABASE_URL runs the same tests against a separate PostgreSQL test database. The database role must be able to create it. The suite exercises tenant isolation, signup and reset, paid publishing, stable QR and aliases, billing grace and plan changes, checkout reuse, signed webhook retries, and click counts.

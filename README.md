# PayFlow — Payment Gateway Integration Platform

A full-stack Django + Django REST Framework payment gateway integration platform supporting **secure transactions**, **multiple payment methods**, **multi-gateway routing (Razorpay, Stripe, PayPal)**, **cryptographic payment & webhook verification**, **partial/full refunds**, **PDF invoice generation**, **Excel exports**, **Chart.js analytics**, and **recurring subscription management**.

## Task Link
- Internship Task Link: `https://www.freeinternships.in/python-full-stack-internship/python-full-stack-internship-free-payment-gateway-integration-py-fn-004.php`

---

## Features Implemented

| Feature | Priority | Description |
| :--- | :--- | :--- |
| **Multiple Payment Methods** | High | Credit Card, Debit Card (Luhn-validated & masked), UPI, Net Banking, Digital Wallet, Cryptocurrency |
| **Transaction Logging** | High | Full lifecycle persistence (`pending`, `processing`, `completed`, `failed`, `refunded`, `cancelled`) |
| **Payment Verification** | High | Constant-time HMAC-SHA256 signature verification & SDK verification guards |
| **Refund Handling** | High | Full and partial refunds with atomic row locking and over-refund protection |
| **Webhook Integration** | High | CSRF-exempt signed webhook endpoints for Razorpay, Stripe, and PayPal with `WebhookLog` audit trail |
| **Payment Dashboard** | Medium | KPI cards, searchable/filterable transaction history, Chart.js analytics, and Excel (`.xlsx`) export |
| **Invoice Generation** | Medium | Automated ReportLab PDF tax receipts (`Invoice`) generated upon payment completion |
| **Subscription Management** | Low | Recurring plan activation and cancellation (`Subscription`) |

---

## Technology Stack

- **Backend:** Python 3.8+, Django, Django REST Framework
- **Database:** MySQL 8.x (`PyMySQL`) with out-of-the-box SQLite fallback for local development
- **Payment Gateways:** Razorpay SDK, Stripe SDK, PayPal REST API + deterministic Sandbox Simulation mode
- **Analytics & Reporting:** Chart.js, ReportLab (PDF), OpenPyXL (Excel)

---

## Project Structure

```text
payment_gateway/
├── manage.py
├── requirements.txt
├── .env.example
├── database.sql
├── README.md
├── payments/
│   ├── __init__.py
│   ├── settings.py
│   ├── urls.py
│   └── wsgi.py
└── gateway/
    ├── admin.py
    ├── api_views.py
    ├── forms.py
    ├── models.py
    ├── serializers.py
    ├── tests.py
    ├── urls.py
    ├── views.py
    ├── management/commands/seed_demo_data.py
    ├── services/
    │   ├── security.py
    │   ├── gateways.py
    │   └── invoices.py
    ├── static/gateway/css/style.css
    └── templates/
        ├── base.html
        ├── registration/{login.html, register.html}
        └── payments/{payment.html, checkout_verify.html, success.html, failure.html, dashboard.html, transaction_detail.html, subscriptions.html}
```

---

## Setup Instructions

### 1. Virtual Environment & Dependencies

```bash
git clone https://github.com/Subiramaniofficial78/Payment-Gateway-Integration-Platform.git
cd Payment-Gateway-Integration-Platform
python -m venv venv
# Windows:
venv\Scripts\activate
# macOS/Linux:
# source venv/bin/activate

pip install -r requirements.txt
```

### 2. Environment & Database Configuration

By default (`USE_MYSQL=False`), the project runs immediately using SQLite (`db.sqlite3`) and deterministic gateway sandbox mode (`PAYMENT_SANDBOX_MODE=True`).

To use **MySQL 8.x**:

1. Create the database and user in MySQL:
   ```sql
   CREATE DATABASE payment_db CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
   CREATE USER 'payment_user'@'localhost' IDENTIFIED BY 'your_password';
   GRANT ALL PRIVILEGES ON payment_db.* TO 'payment_user'@'localhost';
   FLUSH PRIVILEGES;
   ```
   Or import the provided dump file:
   ```bash
   mysql -u root -p < database.sql
   ```
2. Copy `.env.example` to `.env` and set `USE_MYSQL=True` along with your `DB_PASSWORD` and gateway API keys.

### 3. Migrate, Seed Demo Data, and Run

```bash
python manage.py makemigrations
python manage.py migrate
python manage.py seed_demo_data
python manage.py createsuperuser
python manage.py collectstatic --noinput
python manage.py runserver
```

Open `http://127.0.0.1:8000/` in your browser (or sign in with `demo_user` / `DemoPass123!` after seeding).

---
## Demo Login

- Username: `demo_user`
- Password: `DemoPass123!`
  
## REST API Endpoints

- `GET /api/transactions/` — List transactions (supports `?status=` and `?payment_method=`)
- `GET /api/transactions/<transaction_id>/` — Retrieve transaction details, refunds & invoices
- `POST /api/payments/initiate/` — Initiate a new payment transaction
- `POST /api/payments/verify/` — Verify payment signature and complete transaction
- `POST /api/refunds/<transaction_id>/` — Issue a full or partial refund
- `GET / POST /api/subscriptions/` — List or create subscriptions
- `POST /api/subscriptions/<subscription_id>/cancel/` — Cancel a subscription
- `GET /api/analytics/` — Aggregated volume and method/status breakdown
- `POST /webhooks/<gateway_name>/` — Signed webhook receiver (`razorpay`, `stripe`, `paypal`)

---

## Running Tests

```bash
python manage.py test gateway
```
## Live Demo

**Live Website:** https://subiramani78.pythonanywhere.com

**Hosting Platform:** PythonAnywhere

**Deployment Status:** Successfully Deployed

**GitHub Repository:** https://github.com/Subiramaniofficial78/Payment-Gateway-Integration-Platform

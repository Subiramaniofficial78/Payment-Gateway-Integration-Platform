from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from django.utils import timezone

from gateway.models import PaymentSettings, PaymentTransaction, Subscription, WebhookLog
from gateway.services.gateways import PaymentGatewayService
from gateway.services.security import generate_unique_id


class Command(BaseCommand):
    help = 'Seed demo user, gateway settings, transactions, invoices, refunds, and subscriptions.'

    def handle(self, *args, **options):
        demo_user, created = User.objects.get_or_create(
            username='demo_user',
            defaults={'email': 'demo@payflow.local', 'first_name': 'Demo', 'last_name': 'Merchant'},
        )
        if created:
            demo_user.set_password('DemoPass123!')
            demo_user.save()
            self.stdout.write(self.style.SUCCESS('Created demo_user (password: DemoPass123!)'))

        for gw in ('razorpay', 'stripe', 'paypal'):
            PaymentSettings.objects.get_or_create(
                gateway_name=gw,
                defaults={
                    'api_key': f'{gw}_test_key_sandbox',
                    'api_secret': f'{gw}_secret_sandbox',
                    'webhook_secret': f'{gw}_webhook_sandbox',
                    'is_active': True,
                },
            )

        if not PaymentTransaction.objects.filter(user=demo_user).exists():
            service = PaymentGatewayService()
            samples = [
                ('credit_card', 'razorpay', Decimal('2499.00'), 'INR', '4111', 'Visa', 'Pro Plan Annual Upgrade', 'success'),
                ('upi', 'razorpay', Decimal('799.00'), 'INR', '', '', 'Monthly SaaS Invoice', 'success'),
                ('debit_card', 'stripe', Decimal('49.00'), 'USD', '0004', 'Mastercard', 'Cloud Storage Add-on', 'success'),
                ('net_banking', 'paypal', Decimal('1250.00'), 'INR', '', '', 'Enterprise API Pack', 'failure'),
            ]
            for method, gw, amt, curr, last4, brand, desc, outcome in samples:
                txn = PaymentTransaction.objects.create(
                    transaction_id=generate_unique_id('TXN'),
                    user=demo_user,
                    amount=amt,
                    currency=curr,
                    payment_method=method,
                    status='pending',
                    description=desc,
                    card_last_four=last4,
                    card_type=brand,
                )
                gw_payload = service.initiate_payment(txn, gateway_name=gw)
                service.verify_payment(
                    txn,
                    signature=gw_payload.get('expected_signature', ''),
                    gateway_payment_id=f'pay_seed_{txn.transaction_id[-6:]}',
                    simulate_outcome=outcome,
                )

            # Issue one partial refund on a high-value completed transaction
        target_for_refund = (
            PaymentTransaction.objects.filter(
                user=demo_user,
                status='completed',
                amount__gte=Decimal('500.00'),
            )
            .order_by('-amount')
            .first()
        )
        if target_for_refund and not target_for_refund.refunds.exists():
            service = PaymentGatewayService()
            service.process_refund(target_for_refund, Decimal('250.00'), 'Promotional credit adjustment')

        if not Subscription.objects.filter(user=demo_user).exists():
            now = timezone.now()
            Subscription.objects.create(
                user=demo_user,
                subscription_id=generate_unique_id('SUB'),
                plan_name='Pro Monthly',
                amount=Decimal('1499.00'),
                currency='INR',
                status='active',
                start_date=now,
                end_date=now + timedelta(days=30),
            )

        if not WebhookLog.objects.exists():
            WebhookLog.objects.create(
                event_type='payment.captured',
                payload='{"event": "payment.captured", "amount": 249900}',
                headers='{"X-Razorpay-Signature": "verified_seed"}',
                status='processed',
                processed_at=timezone.now(),
            )

        self.stdout.write(self.style.SUCCESS('Demo data seeded successfully.'))

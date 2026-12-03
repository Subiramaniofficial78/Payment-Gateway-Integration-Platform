import json
from datetime import timedelta
from decimal import Decimal
from io import BytesIO

from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook
from rest_framework.test import APIClient

from gateway.models import (
    Customer,
    Invoice,
    PaymentSettings,
    PaymentTransaction,
    Refund,
    Subscription,
    WebhookLog,
)
from gateway.services.gateways import PaymentGatewayService
from gateway.services.security import (
    detect_card_type,
    extract_masked_card,
    generate_hmac_signature,
    luhn_check,
    validate_upi_id,
)


class SecurityUtilsTests(TestCase):
    def test_luhn_and_card_masking(self):
        self.assertTrue(luhn_check('4111111111111111'))
        self.assertFalse(luhn_check('4111111111111112'))
        self.assertEqual(detect_card_type('4111111111111111'), 'Visa')
        self.assertEqual(detect_card_type('5500000000000004'), 'Mastercard')
        last4, brand = extract_masked_card('4111 1111 1111 1111')
        self.assertEqual(last4, '1111')
        self.assertEqual(brand, 'Visa')

    def test_upi_validation(self):
        self.assertTrue(validate_upi_id('aarav.sharma@oksbi'))
        self.assertFalse(validate_upi_id('invalid-upi'))


class PaymentWorkflowTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='alice', email='alice@example.com', password='Password123!')
        self.client = Client()
        self.client.login(username='alice', password='Password123!')

    def test_credit_card_checkout_verification_and_invoice_pdf(self):
        resp = self.client.post(
            reverse('gateway:payment_initiate'),
            {
                'amount': '1500.00',
                'currency': 'INR',
                'payment_method': 'credit_card',
                'gateway_name': 'razorpay',
                'description': 'Annual Membership',
                'card_holder_name': 'Alice',
                'card_number': '4111111111111111',
                'card_expiry': '12/29',
                'card_cvv': '123',
            },
        )
        self.assertEqual(resp.status_code, 302)
        txn = PaymentTransaction.objects.get(user=self.user)
        self.assertEqual(txn.status, 'processing')
        self.assertEqual(txn.card_last_four, '1111')
        self.assertEqual(txn.card_type, 'Visa')
        # Ensure full PAN is never persisted anywhere in gateway_response
        self.assertNotIn('4111111111111111', txn.gateway_response)

        sig = txn.get_gateway_metadata()['expected_signature']
        verify_resp = self.client.post(
            reverse('gateway:payment_verify'),
            {
                'transaction_id': txn.transaction_id,
                'signature': sig,
                'gateway_payment_id': 'pay_test_001',
                'outcome': 'success',
            },
        )
        self.assertEqual(verify_resp.status_code, 302)
        txn.refresh_from_db()
        self.assertEqual(txn.status, 'completed')
        self.assertIsNotNone(txn.completed_at)

        invoice = Invoice.objects.get(transaction=txn)
        self.assertTrue(invoice.is_paid)
        pdf_resp = self.client.get(reverse('gateway:invoice_download', args=[invoice.invoice_number]))
        self.assertEqual(pdf_resp.status_code, 200)
        self.assertEqual(pdf_resp['Content-Type'], 'application/pdf')
        self.assertTrue(pdf_resp.content.startswith(b'%PDF'))

    def test_tampered_signature_fails_verification(self):
        txn = PaymentTransaction.objects.create(
            transaction_id='TXN-TAMPER-1',
            user=self.user,
            amount=Decimal('500.00'),
            currency='INR',
            payment_method='upi',
            status='pending',
        )
        PaymentGatewayService().initiate_payment(txn, gateway_name='razorpay', extra_details={'upi_id': 'alice@oksbi'})
        resp = self.client.post(
            reverse('gateway:payment_verify'),
            {
                'transaction_id': txn.transaction_id,
                'signature': 'tampered_invalid_signature',
                'outcome': 'success',
            },
        )
        self.assertEqual(resp.status_code, 302)
        txn.refresh_from_db()
        self.assertEqual(txn.status, 'failed')

    def test_partial_and_full_refunds_with_over_refund_guard(self):
        txn = PaymentTransaction.objects.create(
            transaction_id='TXN-REFUND-1',
            user=self.user,
            amount=Decimal('1000.00'),
            currency='INR',
            payment_method='net_banking',
            status='pending',
        )
        gw = PaymentGatewayService().initiate_payment(txn, gateway_name='stripe')
        ok, _ = PaymentGatewayService().verify_payment(txn, signature=gw['expected_signature'])
        self.assertTrue(ok)

        # Partial refund
        self.client.post(
            reverse('gateway:refund_create', args=[txn.transaction_id]),
            {'amount': '400.00', 'reason': 'Partial item return'},
        )
        txn.refresh_from_db()
        self.assertEqual(txn.status, 'completed')
        self.assertEqual(txn.refundable_amount, Decimal('600.00'))

        # Over-refund rejected
        self.client.post(
            reverse('gateway:refund_create', args=[txn.transaction_id]),
            {'amount': '700.00', 'reason': 'Too much'},
        )
        self.assertEqual(Refund.objects.filter(transaction=txn).count(), 1)

        # Remaining full refund
        self.client.post(
            reverse('gateway:refund_create', args=[txn.transaction_id]),
            {'amount': '600.00', 'reason': 'Remaining balance'},
        )
        txn.refresh_from_db()
        self.assertEqual(txn.status, 'refunded')
        self.assertEqual(txn.refundable_amount, Decimal('0.00'))

    def test_webhook_signature_and_capture(self):
        PaymentSettings.objects.create(
            gateway_name='razorpay',
            api_key='rzp_k',
            api_secret='rzp_s',
            webhook_secret='wh_secret_123',
            is_active=True,
        )
        txn = PaymentTransaction.objects.create(
            transaction_id='TXN-WH-1',
            user=self.user,
            amount=Decimal('850.00'),
            currency='INR',
            payment_method='upi',
            status='processing',
            gateway_transaction_id='order_rzp_wh1',
        )
        payload = json.dumps({'event': 'payment.captured', 'transaction_id': 'TXN-WH-1'})
        bad_resp = self.client.post(
            reverse('gateway:webhook_receiver', args=['razorpay']),
            data=payload,
            content_type='application/json',
            HTTP_X_RAZORPAY_SIGNATURE='invalid',
        )
        self.assertEqual(bad_resp.status_code, 400)
        self.assertEqual(WebhookLog.objects.filter(status='rejected').count(), 1)

        sig = generate_hmac_signature('wh_secret_123', payload)
        good_resp = self.client.post(
            reverse('gateway:webhook_receiver', args=['razorpay']),
            data=payload,
            content_type='application/json',
            HTTP_X_RAZORPAY_SIGNATURE=sig,
        )
        self.assertEqual(good_resp.status_code, 200)
        txn.refresh_from_db()
        self.assertEqual(txn.status, 'completed')
        self.assertEqual(WebhookLog.objects.filter(status='processed').count(), 1)

    def test_dashboard_excel_export_and_subscriptions(self):
        txn = PaymentTransaction.objects.create(
            transaction_id='TXN-EXP-1',
            user=self.user,
            amount=Decimal('320.00'),
            currency='USD',
            payment_method='debit_card',
            status='completed',
            completed_at=timezone.now(),
        )
        Customer.objects.create(user=self.user)
        dash_resp = self.client.get(reverse('gateway:dashboard'))
        self.assertEqual(dash_resp.status_code, 200)
        self.assertContains(dash_resp, txn.transaction_id)

        xlsx_resp = self.client.get(reverse('gateway:export_excel'))
        self.assertEqual(xlsx_resp.status_code, 200)
        wb = load_workbook(BytesIO(xlsx_resp.content))
        self.assertIn('Transactions', wb.sheetnames)
        self.assertEqual(wb['Transactions'].cell(row=2, column=1).value, 'TXN-EXP-1')

        # Subscription create & cancel
        self.client.post(reverse('gateway:subscriptions'), {'plan_name': 'Pro Monthly', 'currency': 'INR'})
        sub = Subscription.objects.get(user=self.user)
        self.assertEqual(sub.status, 'active')
        self.client.post(reverse('gateway:subscription_cancel', args=[sub.subscription_id]))
        sub.refresh_from_db()
        self.assertEqual(sub.status, 'cancelled')


class APIIntegrationTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='apiuser', password='ApiPassword123!')
        self.api = APIClient()
        self.api.force_authenticate(user=self.user)

    def test_api_initiate_verify_refund_and_analytics(self):
        init_resp = self.api.post(
            reverse('gateway:api_payment_initiate'),
            {
                'amount': '999.00',
                'currency': 'INR',
                'payment_method': 'upi',
                'gateway_name': 'razorpay',
                'upi_id': 'apiuser@oksbi',
            },
            format='json',
        )
        self.assertEqual(init_resp.status_code, 201)
        txn_id = init_resp.data['transaction']['transaction_id']
        sig = init_resp.data['gateway_payload']['expected_signature']

        verify_resp = self.api.post(
            reverse('gateway:api_payment_verify'),
            {'transaction_id': txn_id, 'signature': sig, 'outcome': 'success'},
            format='json',
        )
        self.assertEqual(verify_resp.status_code, 200)
        self.assertTrue(verify_resp.data['verified'])

        refund_resp = self.api.post(
            reverse('gateway:api_refund_create', args=[txn_id]),
            {'amount': '999.00', 'reason': 'API refund test'},
            format='json',
        )
        self.assertEqual(refund_resp.status_code, 201)

        analytics_resp = self.api.get(reverse('gateway:api_analytics'))
        self.assertEqual(analytics_resp.status_code, 200)
        self.assertEqual(analytics_resp.data['total_transactions'], 1)

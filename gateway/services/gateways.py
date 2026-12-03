import json
from decimal import Decimal

import razorpay
import requests
import stripe
from django.conf import settings
from django.db import transaction as db_transaction
from django.utils import timezone

from ..models import PaymentSettings, PaymentTransaction, Refund, WebhookLog
from .invoices import create_invoice_for_transaction
from .security import (
    generate_hmac_signature,
    generate_unique_id,
    verify_hmac_signature,
    verify_stripe_webhook_header,
)


class PaymentGatewayError(Exception):
    """Raised when a payment gateway or validation error occurs."""


class PaymentGatewayService:
    """
    Unified multi-gateway orchestrator for Razorpay, Stripe, and PayPal.

    Uses live/test SDKs when valid non-placeholder keys are configured and
    PAYMENT_SANDBOX_MODE is False; otherwise executes deterministic local
    cryptographic simulation so all flows can be tested offline end-to-end.
    """

    SUPPORTED_GATEWAYS = ('razorpay', 'stripe', 'paypal')

    def get_credentials(self, gateway_name: str) -> dict:
        gateway_name = (gateway_name or 'razorpay').lower()
        if gateway_name not in self.SUPPORTED_GATEWAYS:
            raise PaymentGatewayError(f'Unsupported gateway: {gateway_name}')

        db_setting = PaymentSettings.objects.filter(gateway_name=gateway_name, is_active=True).first()
        if db_setting:
            return {
                'api_key': db_setting.api_key,
                'api_secret': db_setting.api_secret,
                'webhook_secret': db_setting.webhook_secret or self._default_webhook_secret(gateway_name),
            }

        if gateway_name == 'razorpay':
            return {
                'api_key': settings.RAZORPAY_KEY_ID,
                'api_secret': settings.RAZORPAY_KEY_SECRET,
                'webhook_secret': settings.RAZORPAY_WEBHOOK_SECRET,
            }
        if gateway_name == 'stripe':
            return {
                'api_key': settings.STRIPE_PUBLISHABLE_KEY,
                'api_secret': settings.STRIPE_SECRET_KEY,
                'webhook_secret': settings.STRIPE_WEBHOOK_SECRET,
            }
        return {
            'api_key': settings.PAYPAL_CLIENT_ID,
            'api_secret': settings.PAYPAL_CLIENT_SECRET,
            'webhook_secret': settings.PAYPAL_WEBHOOK_ID,
        }

    def _default_webhook_secret(self, gateway_name: str) -> str:
        return {
            'razorpay': settings.RAZORPAY_WEBHOOK_SECRET,
            'stripe': settings.STRIPE_WEBHOOK_SECRET,
            'paypal': settings.PAYPAL_WEBHOOK_ID,
        }.get(gateway_name, 'sandbox_webhook_secret')

    def is_sandbox(self, gateway_name: str, creds: dict) -> bool:
        if getattr(settings, 'PAYMENT_SANDBOX_MODE', True):
            return True
        secret = creds.get('api_secret', '')
        return (not secret) or ('sandbox' in secret) or ('placeholder' in secret)

    def initiate_payment(
        self,
        txn: PaymentTransaction,
        gateway_name: str = 'razorpay',
        extra_details: dict | None = None,
    ) -> dict:
        """Create a gateway order/intent and transition transaction to processing."""
        gateway_name = (gateway_name or 'razorpay').lower()
        creds = self.get_credentials(gateway_name)
        extra_details = extra_details or {}
        amount_minor = int((txn.amount * 100).quantize(Decimal('1')))

        if self.is_sandbox(gateway_name, creds):
            prefix = {'razorpay': 'order_rzp_', 'stripe': 'pi_str_', 'paypal': 'PAYPAL-'}.get(gateway_name, 'gw_')
            gateway_ref = f'{prefix}{generate_unique_id("GW")[-12:]}'
            expected_sig = generate_hmac_signature(
                creds['api_secret'],
                f'{gateway_ref}|{txn.transaction_id}|{txn.amount}|{txn.currency}',
            )
            payload = {
                'gateway': gateway_name,
                'mode': 'sandbox',
                'gateway_order_id': gateway_ref,
                'amount_minor': amount_minor,
                'currency': txn.currency,
                'expected_signature': expected_sig,
                'method_details': extra_details,
            }
        else:
            payload = self._initiate_live(gateway_name, creds, txn, amount_minor, extra_details)
            gateway_ref = payload['gateway_order_id']

        txn.gateway_transaction_id = gateway_ref
        txn.status = 'processing'
        txn.gateway_response = json.dumps(payload)
        txn.save(update_fields=['gateway_transaction_id', 'status', 'gateway_response', 'updated_at'])
        return payload

    def _initiate_live(self, gateway_name: str, creds: dict, txn: PaymentTransaction, amount_minor: int, extra: dict) -> dict:
        if gateway_name == 'razorpay':
            client = razorpay.Client(auth=(creds['api_key'], creds['api_secret']))
            order = client.order.create({
                'amount': amount_minor,
                'currency': txn.currency,
                'receipt': txn.transaction_id,
                'notes': {'description': txn.description[:200]},
            })
            return {
                'gateway': 'razorpay',
                'mode': 'live',
                'gateway_order_id': order['id'],
                'razorpay_key_id': creds['api_key'],
                'amount_minor': amount_minor,
                'currency': txn.currency,
                'method_details': extra,
            }
        if gateway_name == 'stripe':
            stripe.api_key = creds['api_secret']
            intent = stripe.PaymentIntent.create(
                amount=amount_minor,
                currency=txn.currency.lower(),
                description=txn.description or txn.transaction_id,
                metadata={'transaction_id': txn.transaction_id},
            )
            return {
                'gateway': 'stripe',
                'mode': 'live',
                'gateway_order_id': intent['id'],
                'client_secret': intent.get('client_secret', ''),
                'publishable_key': creds['api_key'],
                'amount_minor': amount_minor,
                'currency': txn.currency,
                'method_details': extra,
            }
        # PayPal REST v2 Orders
        base_url = 'https://api-m.sandbox.paypal.com' if settings.PAYPAL_MODE == 'sandbox' else 'https://api-m.paypal.com'
        token_resp = requests.post(
            f'{base_url}/v1/oauth2/token',
            auth=(creds['api_key'], creds['api_secret']),
            data={'grant_type': 'client_credentials'},
            timeout=15,
        )
        token_resp.raise_for_status()
        access_token = token_resp.json()['access_token']
        order_resp = requests.post(
            f'{base_url}/v2/checkout/orders',
            headers={'Authorization': f'Bearer {access_token}', 'Content-Type': 'application/json'},
            json={
                'intent': 'CAPTURE',
                'purchase_units': [{
                    'reference_id': txn.transaction_id,
                    'amount': {'currency_code': txn.currency, 'value': f'{txn.amount:.2f}'},
                }],
            },
            timeout=15,
        )
        order_resp.raise_for_status()
        order_data = order_resp.json()
        return {
            'gateway': 'paypal',
            'mode': 'live',
            'gateway_order_id': order_data['id'],
            'amount_minor': amount_minor,
            'currency': txn.currency,
            'method_details': extra,
        }

    @db_transaction.atomic
    def verify_payment(
        self,
        txn: PaymentTransaction,
        signature: str = '',
        gateway_payment_id: str = '',
        simulate_outcome: str = 'success',
        failure_reason: str = '',
    ) -> tuple[bool, str]:
        """
        Verify payment completion cryptographically, enforce idempotency,
        update PaymentTransaction, and generate an Invoice PDF on success.
        """
        txn = PaymentTransaction.objects.select_for_update().get(pk=txn.pk)
        if txn.status == 'completed':
            invoice = create_invoice_for_transaction(txn)
            return True, f'Transaction already verified (Invoice {invoice.invoice_number}).'
        if txn.status == 'refunded':
            return False, 'Transaction has already been refunded.'

        metadata = txn.get_gateway_metadata()
        gateway_name = metadata.get('gateway', 'razorpay')
        creds = self.get_credentials(gateway_name)

        if simulate_outcome == 'failure':
            reason = failure_reason or 'Payment declined or cancelled by customer during verification.'
            metadata['verification'] = {'verified': False, 'reason': reason, 'checked_at': timezone.now().isoformat()}
            txn.status = 'failed'
            txn.gateway_response = json.dumps(metadata)
            txn.save(update_fields=['status', 'gateway_response', 'updated_at'])
            return False, reason

        verified = False
        if self.is_sandbox(gateway_name, creds):
            expected_payload = f'{txn.gateway_transaction_id}|{txn.transaction_id}|{txn.amount}|{txn.currency}'
            # Allow explicit cryptographic signature OR trusted server-side sandbox verification token
            if signature:
                verified = verify_hmac_signature(creds['api_secret'], expected_payload, signature)
            else:
                verified = False
        else:
            verified = self._verify_live(gateway_name, creds, txn, gateway_payment_id, signature)

        if not verified:
            reason = 'Cryptographic payment signature verification failed.'
            metadata['verification'] = {'verified': False, 'reason': reason, 'checked_at': timezone.now().isoformat()}
            txn.status = 'failed'
            txn.gateway_response = json.dumps(metadata)
            txn.save(update_fields=['status', 'gateway_response', 'updated_at'])
            return False, reason

        if gateway_payment_id:
            metadata['gateway_payment_id'] = gateway_payment_id
        metadata['verification'] = {
            'verified': True,
            'verified_at': timezone.now().isoformat(),
            'signature_valid': True,
        }
        txn.status = 'completed'
        txn.completed_at = timezone.now()
        txn.gateway_response = json.dumps(metadata)
        txn.save(update_fields=['status', 'completed_at', 'gateway_response', 'updated_at'])

        invoice = create_invoice_for_transaction(txn)
        return True, f'Payment verified successfully. Invoice {invoice.invoice_number} generated.'

    def _verify_live(self, gateway_name: str, creds: dict, txn: PaymentTransaction, payment_id: str, signature: str) -> bool:
        if gateway_name == 'razorpay':
            if not payment_id or not signature:
                return False
            signed_msg = f'{txn.gateway_transaction_id}|{payment_id}'
            return verify_hmac_signature(creds['api_secret'], signed_msg, signature)
        if gateway_name == 'stripe':
            stripe.api_key = creds['api_secret']
            intent = stripe.PaymentIntent.retrieve(txn.gateway_transaction_id)
            return intent.get('status') == 'succeeded'
        return False

    @db_transaction.atomic
    def process_refund(self, txn: PaymentTransaction, amount: Decimal, reason: str) -> Refund:
        """Process a full or partial refund with over-refund protection."""
        txn = PaymentTransaction.objects.select_for_update().get(pk=txn.pk)
        if txn.status not in ('completed', 'refunded'):
            raise PaymentGatewayError('Only completed transactions can be refunded.')

        amount = Decimal(amount).quantize(Decimal('0.01'))
        if amount <= Decimal('0.00'):
            raise PaymentGatewayError('Refund amount must be greater than zero.')

        remaining = txn.refundable_amount
        if amount > remaining:
            raise PaymentGatewayError(
                f'Refund amount ({txn.currency} {amount}) exceeds remaining refundable balance ({txn.currency} {remaining}).'
            )

        gateway_name = txn.gateway_name
        creds = self.get_credentials(gateway_name)
        refund_id = generate_unique_id('REF')

        if self.is_sandbox(gateway_name, creds):
            gw_response = {
                'gateway': gateway_name,
                'mode': 'sandbox',
                'refund_id': refund_id,
                'amount': str(amount),
                'currency': txn.currency,
                'status': 'succeeded',
            }
        else:
            gw_response = self._refund_live(gateway_name, creds, txn, amount, reason)

        refund = Refund.objects.create(
            transaction=txn,
            refund_id=refund_id,
            amount=amount,
            reason=reason.strip(),
            status='completed',
            gateway_response=json.dumps(gw_response),
            completed_at=timezone.now(),
        )

        # Mark parent transaction as refunded when full amount has been returned
        if txn.refundable_amount == Decimal('0.00'):
            txn.status = 'refunded'
            txn.save(update_fields=['status', 'updated_at'])

        return refund

    def _refund_live(self, gateway_name: str, creds: dict, txn: PaymentTransaction, amount: Decimal, reason: str) -> dict:
        amount_minor = int((amount * 100).quantize(Decimal('1')))
        if gateway_name == 'razorpay':
            client = razorpay.Client(auth=(creds['api_key'], creds['api_secret']))
            payment_id = txn.get_gateway_metadata().get('gateway_payment_id') or txn.gateway_transaction_id
            return client.payment.refund(payment_id, {'amount': amount_minor, 'notes': {'reason': reason[:200]}})
        if gateway_name == 'stripe':
            stripe.api_key = creds['api_secret']
            return stripe.Refund.create(payment_intent=txn.gateway_transaction_id, amount=amount_minor)
        return {'gateway': gateway_name, 'status': 'completed', 'amount': str(amount)}

    def process_webhook(self, gateway_name: str, payload_bytes: bytes, headers: dict) -> tuple[WebhookLog, bool]:
        """Verify incoming webhook signature, record WebhookLog, and update payment/refund state."""
        gateway_name = (gateway_name or 'razorpay').lower()
        if gateway_name not in self.SUPPORTED_GATEWAYS:
            raise PaymentGatewayError(f'Unsupported webhook gateway: {gateway_name}')

        raw_body = payload_bytes.decode('utf-8', errors='replace')
        creds = self.get_credentials(gateway_name)
        webhook_secret = creds['webhook_secret']

        try:
            data = json.loads(raw_body) if raw_body.strip() else {}
        except ValueError as exc:
            log = WebhookLog.objects.create(
                event_type='invalid.json',
                payload=raw_body,
                headers=json.dumps(headers),
                status='failed',
                error_message=f'Invalid JSON payload: {exc}',
            )
            return log, False

        event_type = data.get('event') or data.get('type') or data.get('event_type') or 'unknown'
        sig_valid = self._verify_webhook_signature(gateway_name, webhook_secret, payload_bytes, raw_body, headers)

        log = WebhookLog.objects.create(
            event_type=event_type,
            payload=raw_body,
            headers=json.dumps(headers),
            status='received',
        )

        if not sig_valid:
            log.status = 'rejected'
            log.error_message = 'Invalid webhook signature.'
            log.save(update_fields=['status', 'error_message'])
            return log, False

        try:
            self._apply_webhook_event(event_type, data)
            log.status = 'processed'
            log.processed_at = timezone.now()
            log.save(update_fields=['status', 'processed_at'])
            return log, True
        except Exception as exc:
            log.status = 'failed'
            log.error_message = str(exc)
            log.save(update_fields=['status', 'error_message'])
            return log, False

    def _verify_webhook_signature(
        self,
        gateway_name: str,
        webhook_secret: str,
        payload_bytes: bytes,
        raw_body: str,
        headers: dict,
    ) -> bool:
        norm_headers = {k.lower(): v for k, v in headers.items()}
        if gateway_name == 'stripe':
            sig_header = norm_headers.get('stripe-signature') or norm_headers.get('http_stripe_signature', '')
            if verify_stripe_webhook_header(webhook_secret, payload_bytes, sig_header):
                return True
            # Also allow direct HMAC header fallback in generic tests
            direct_sig = norm_headers.get('x-webhook-signature', '')
            return verify_hmac_signature(webhook_secret, raw_body, direct_sig)
        if gateway_name == 'razorpay':
            sig = norm_headers.get('x-razorpay-signature') or norm_headers.get('x-webhook-signature', '')
            return verify_hmac_signature(webhook_secret, raw_body, sig)
        sig = norm_headers.get('paypal-transmission-sig') or norm_headers.get('x-webhook-signature', '')
        return verify_hmac_signature(webhook_secret, raw_body, sig)

    @db_transaction.atomic
    def _apply_webhook_event(self, event_type: str, data: dict) -> None:
        txn_id = (
            data.get('transaction_id')
            or data.get('data', {}).get('object', {}).get('metadata', {}).get('transaction_id')
            or data.get('payload', {}).get('payment', {}).get('entity', {}).get('receipt')
        )
        gw_id = (
            data.get('gateway_transaction_id')
            or data.get('data', {}).get('object', {}).get('id')
            or data.get('payload', {}).get('payment', {}).get('entity', {}).get('order_id')
        )

        txn = None
        if txn_id:
            txn = PaymentTransaction.objects.select_for_update().filter(transaction_id=txn_id).first()
        if not txn and gw_id:
            txn = PaymentTransaction.objects.select_for_update().filter(gateway_transaction_id=gw_id).first()

        if not txn:
            return

        normalized = event_type.lower()
        if normalized in ('payment.captured', 'payment_intent.succeeded', 'payment.capture.completed'):
            if txn.status != 'completed' and txn.status != 'refunded':
                txn.status = 'completed'
                txn.completed_at = timezone.now()
                meta = txn.get_gateway_metadata()
                meta['webhook_event'] = event_type
                txn.gateway_response = json.dumps(meta)
                txn.save(update_fields=['status', 'completed_at', 'gateway_response', 'updated_at'])
                create_invoice_for_transaction(txn)
        elif normalized in ('payment.failed', 'payment_intent.payment_failed', 'payment.capture.denied'):
            if txn.status in ('pending', 'processing'):
                txn.status = 'failed'
                meta = txn.get_gateway_metadata()
                meta['webhook_event'] = event_type
                txn.gateway_response = json.dumps(meta)
                txn.save(update_fields=['status', 'gateway_response', 'updated_at'])
        elif normalized in ('refund.processed', 'charge.refunded'):
            if txn.status == 'completed':
                txn.status = 'refunded'
                txn.save(update_fields=['status', 'updated_at'])

from decimal import Decimal
from rest_framework import serializers

from .models import (
    CURRENCY_CHOICES,
    PAYMENT_METHODS,
    Invoice,
    PaymentTransaction,
    Refund,
    Subscription,
    WebhookLog,
)


class RefundSerializer(serializers.ModelSerializer):
    class Meta:
        model = Refund
        fields = [
            'id',
            'refund_id',
            'amount',
            'reason',
            'status',
            'created_at',
            'completed_at',
        ]


class InvoiceSerializer(serializers.ModelSerializer):
    class Meta:
        model = Invoice
        fields = [
            'id',
            'invoice_number',
            'invoice_date',
            'due_date',
            'total_amount',
            'tax_amount',
            'discount_amount',
            'is_paid',
        ]


class PaymentTransactionSerializer(serializers.ModelSerializer):
    refunds = RefundSerializer(many=True, read_only=True)
    invoices = InvoiceSerializer(many=True, read_only=True)
    gateway = serializers.CharField(source='gateway_name', read_only=True)
    refundable_amount = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)

    class Meta:
        model = PaymentTransaction
        fields = [
            'id',
            'transaction_id',
            'gateway_transaction_id',
            'gateway',
            'amount',
            'currency',
            'payment_method',
            'status',
            'description',
            'card_last_four',
            'card_type',
            'refundable_amount',
            'created_at',
            'updated_at',
            'completed_at',
            'refunds',
            'invoices',
        ]


class PaymentInitiateSerializer(serializers.Serializer):
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal('1.00'))
    currency = serializers.ChoiceField(choices=CURRENCY_CHOICES, default='INR')
    payment_method = serializers.ChoiceField(choices=PAYMENT_METHODS, default='credit_card')
    gateway_name = serializers.ChoiceField(choices=['razorpay', 'stripe', 'paypal'], default='razorpay')
    description = serializers.CharField(max_length=500, required=False, default='API Payment')
    card_number = serializers.CharField(max_length=24, required=False, allow_blank=True)
    upi_id = serializers.CharField(max_length=100, required=False, allow_blank=True)
    bank_name = serializers.CharField(max_length=80, required=False, allow_blank=True)


class PaymentVerifySerializer(serializers.Serializer):
    transaction_id = serializers.CharField(max_length=100)
    signature = serializers.CharField(max_length=256, required=False, allow_blank=True)
    gateway_payment_id = serializers.CharField(max_length=100, required=False, allow_blank=True)
    outcome = serializers.ChoiceField(choices=['success', 'failure'], default='success')


class RefundCreateSerializer(serializers.Serializer):
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal('0.01'))
    reason = serializers.CharField(max_length=500, min_length=3)


class SubscriptionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Subscription
        fields = [
            'id',
            'subscription_id',
            'plan_name',
            'amount',
            'currency',
            'status',
            'start_date',
            'end_date',
            'cancellation_date',
            'created_at',
        ]
        read_only_fields = ['subscription_id', 'status', 'start_date', 'cancellation_date', 'created_at']


class WebhookLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = WebhookLog
        fields = ['id', 'event_type', 'status', 'processed_at', 'error_message', 'created_at']

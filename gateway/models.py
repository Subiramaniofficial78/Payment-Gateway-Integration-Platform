import json
from decimal import Decimal

from django.contrib.auth.models import User
from django.db import models
from django.db.models import Sum
from django.utils import timezone

# Payment Method Choices
PAYMENT_METHODS = [
    ('credit_card', 'Credit Card'),
    ('debit_card', 'Debit Card'),
    ('upi', 'UPI'),
    ('net_banking', 'Net Banking'),
    ('wallet', 'Wallet'),
    ('crypto', 'Cryptocurrency'),
]

# Payment Status Choices
PAYMENT_STATUS = [
    ('pending', 'Pending'),
    ('processing', 'Processing'),
    ('completed', 'Completed'),
    ('failed', 'Failed'),
    ('refunded', 'Refunded'),
    ('cancelled', 'Cancelled'),
]

# Currency Choices
CURRENCY_CHOICES = [
    ('USD', 'USD'),
    ('EUR', 'EUR'),
    ('GBP', 'GBP'),
    ('INR', 'INR'),
]


class PaymentTransaction(models.Model):
    """Represents a single payment attempt and its lifecycle state."""

    transaction_id = models.CharField(max_length=100, unique=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='payments')
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=3, choices=CURRENCY_CHOICES, default='INR')
    payment_method = models.CharField(max_length=20, choices=PAYMENT_METHODS)
    status = models.CharField(max_length=20, choices=PAYMENT_STATUS, default='pending')
    description = models.TextField(blank=True)
    gateway_response = models.TextField(blank=True)  # JSON response from gateway
    gateway_transaction_id = models.CharField(max_length=100, blank=True)
    card_last_four = models.CharField(max_length=4, blank=True)
    card_type = models.CharField(max_length=20, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"{self.transaction_id} - {self.user.username} - {self.amount}"

    def get_gateway_metadata(self):
        """Safely deserialize gateway_response JSON into a dictionary."""
        if not self.gateway_response:
            return {}
        try:
            data = json.loads(self.gateway_response)
            return data if isinstance(data, dict) else {'raw': data}
        except (ValueError, TypeError):
            return {'raw': self.gateway_response}

    @property
    def gateway_name(self):
        return self.get_gateway_metadata().get('gateway', 'razorpay')

    @property
    def total_refunded(self):
        agg = self.refunds.filter(status__in=['completed', 'processing']).aggregate(total=Sum('amount'))
        return agg['total'] or Decimal('0.00')

    @property
    def refundable_amount(self):
        remaining = self.amount - self.total_refunded
        return max(remaining, Decimal('0.00'))

    class Meta:
        ordering = ['-created_at']


class Refund(models.Model):
    """Represents a full or partial refund against a completed PaymentTransaction."""

    REFUND_STATUS = [
        ('pending', 'Pending'),
        ('processing', 'Processing'),
        ('completed', 'Completed'),
        ('failed', 'Failed'),
    ]

    transaction = models.ForeignKey(PaymentTransaction, on_delete=models.CASCADE, related_name='refunds')
    refund_id = models.CharField(max_length=100, unique=True)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    reason = models.TextField()
    status = models.CharField(max_length=20, choices=REFUND_STATUS, default='pending')
    gateway_response = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"Refund {self.refund_id} - {self.transaction.transaction_id}"

    class Meta:
        ordering = ['-created_at']


class Customer(models.Model):
    """Stores gateway customer identifiers and billing/shipping profile for a user."""

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='customer_profile')
    stripe_customer_id = models.CharField(max_length=100, blank=True)
    razorpay_customer_id = models.CharField(max_length=100, blank=True)
    default_payment_method = models.CharField(max_length=20, blank=True)
    billing_address = models.TextField(blank=True)
    shipping_address = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.user.username} - Customer"


class Subscription(models.Model):
    """Represents a recurring billing subscription plan for a user."""

    SUBSCRIPTION_STATUS = [
        ('active', 'Active'),
        ('inactive', 'Inactive'),
        ('cancelled', 'Cancelled'),
        ('expired', 'Expired'),
    ]

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='subscriptions')
    subscription_id = models.CharField(max_length=100, unique=True)
    plan_name = models.CharField(max_length=100)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=3, default='INR')
    status = models.CharField(max_length=20, choices=SUBSCRIPTION_STATUS, default='active')
    start_date = models.DateTimeField(default=timezone.now)
    end_date = models.DateTimeField()
    cancellation_date = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.user.username} - {self.plan_name}"

    class Meta:
        ordering = ['-created_at']


class Invoice(models.Model):
    """Represents a downloadable payment receipt / tax invoice for a transaction."""

    transaction = models.ForeignKey(PaymentTransaction, on_delete=models.CASCADE, related_name='invoices')
    invoice_number = models.CharField(max_length=50, unique=True)
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE)
    invoice_date = models.DateTimeField(auto_now_add=True)
    due_date = models.DateTimeField()
    total_amount = models.DecimalField(max_digits=12, decimal_places=2)
    tax_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    discount_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    is_paid = models.BooleanField(default=False)
    pdf_file = models.FileField(upload_to='invoices/', blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Invoice {self.invoice_number} - {self.customer.user.username}"

    class Meta:
        ordering = ['-created_at']


class WebhookLog(models.Model):
    """Audit log of incoming gateway webhooks and their processing status."""

    event_type = models.CharField(max_length=100)
    payload = models.TextField()
    headers = models.TextField()
    status = models.CharField(max_length=20, default='received')
    processed_at = models.DateTimeField(null=True, blank=True)
    error_message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.event_type} - {self.created_at}"

    class Meta:
        ordering = ['-created_at']


class PaymentSettings(models.Model):
    """Stores per-gateway API credentials and active status."""

    gateway_name = models.CharField(max_length=50)  # razorpay, stripe, paypal
    api_key = models.CharField(max_length=200)
    api_secret = models.CharField(max_length=200)
    webhook_secret = models.CharField(max_length=200, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.gateway_name} - {self.is_active}"

    class Meta:
        verbose_name_plural = 'Payment settings'

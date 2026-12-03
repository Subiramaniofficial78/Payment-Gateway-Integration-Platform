from decimal import Decimal
from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User

from .models import CURRENCY_CHOICES, PAYMENT_METHODS
from .services.security import extract_masked_card, validate_expiry, validate_upi_id


class RegisterForm(UserCreationForm):
    email = forms.EmailField(required=True)
    first_name = forms.CharField(max_length=50, required=False)
    last_name = forms.CharField(max_length=50, required=False)

    class Meta:
        model = User
        fields = ('username', 'email', 'first_name', 'last_name', 'password1', 'password2')


class PaymentInitiateForm(forms.Form):
    GATEWAY_CHOICES = [
        ('razorpay', 'Razorpay'),
        ('stripe', 'Stripe'),
        ('paypal', 'PayPal'),
    ]

    amount = forms.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal('1.00'))
    currency = forms.ChoiceField(choices=CURRENCY_CHOICES, initial='INR')
    payment_method = forms.ChoiceField(choices=PAYMENT_METHODS, initial='credit_card')
    gateway_name = forms.ChoiceField(choices=GATEWAY_CHOICES, initial='razorpay')
    description = forms.CharField(max_length=500, required=False)

    # Method-specific transient fields (never persisted raw)
    card_number = forms.CharField(max_length=24, required=False)
    card_expiry = forms.CharField(max_length=7, required=False)
    card_cvv = forms.CharField(max_length=4, required=False)
    card_holder_name = forms.CharField(max_length=100, required=False)

    upi_id = forms.CharField(max_length=100, required=False)
    bank_name = forms.CharField(max_length=80, required=False)
    wallet_provider = forms.CharField(max_length=50, required=False)
    crypto_network = forms.CharField(max_length=50, required=False)

    def clean(self):
        cleaned = super().clean()
        method = cleaned.get('payment_method')

        if method in ('credit_card', 'debit_card'):
            card_number = (cleaned.get('card_number') or '').strip()
            expiry = (cleaned.get('card_expiry') or '').strip()
            cvv = (cleaned.get('card_cvv') or '').strip()

            if not card_number:
                self.add_error('card_number', 'Card number is required for card payments.')
            else:
                try:
                    last_four, card_type = extract_masked_card(card_number)
                    cleaned['card_last_four'] = last_four
                    cleaned['card_type'] = card_type
                except ValueError as exc:
                    self.add_error('card_number', str(exc))

            if '/' not in expiry:
                self.add_error('card_expiry', 'Enter expiry in MM/YY format.')
            else:
                mm, yy = [p.strip() for p in expiry.split('/', 1)]
                if not validate_expiry(mm, yy):
                    self.add_error('card_expiry', 'Card expiry date is invalid or expired.')

            if not (cvv.isdigit() and len(cvv) in (3, 4)):
                self.add_error('card_cvv', 'Enter a valid 3 or 4 digit CVV.')

            # Scrub sensitive raw values immediately after validation
            cleaned['card_number'] = ''
            cleaned['card_cvv'] = ''

        elif method == 'upi':
            upi_id = (cleaned.get('upi_id') or '').strip()
            if not validate_upi_id(upi_id):
                self.add_error('upi_id', 'Enter a valid UPI ID (e.g., name@oksbi).')

        elif method == 'net_banking':
            if not (cleaned.get('bank_name') or '').strip():
                self.add_error('bank_name', 'Please select a bank for Net Banking.')

        elif method == 'wallet':
            if not (cleaned.get('wallet_provider') or '').strip():
                self.add_error('wallet_provider', 'Please select a digital wallet provider.')

        elif method == 'crypto':
            if not (cleaned.get('crypto_network') or '').strip():
                self.add_error('crypto_network', 'Please select a cryptocurrency network.')

        return cleaned


class RefundForm(forms.Form):
    amount = forms.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal('0.01'))
    reason = forms.CharField(max_length=500, min_length=3)


class SubscriptionCreateForm(forms.Form):
    PLAN_CHOICES = [
        ('Starter Monthly', 'Starter Monthly — INR 499.00'),
        ('Pro Monthly', 'Pro Monthly — INR 1,499.00'),
        ('Enterprise Annual', 'Enterprise Annual — INR 14,999.00'),
    ]
    PLAN_PRICING = {
        'Starter Monthly': (Decimal('499.00'), 30),
        'Pro Monthly': (Decimal('1499.00'), 30),
        'Enterprise Annual': (Decimal('14999.00'), 365),
    }

    plan_name = forms.ChoiceField(choices=PLAN_CHOICES)
    currency = forms.ChoiceField(choices=CURRENCY_CHOICES, initial='INR')

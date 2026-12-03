from django.contrib import admin

from .models import (
    Customer,
    Invoice,
    PaymentSettings,
    PaymentTransaction,
    Refund,
    Subscription,
    WebhookLog,
)


@admin.register(PaymentTransaction)
class PaymentTransactionAdmin(admin.ModelAdmin):
    list_display = (
        'transaction_id',
        'user',
        'amount',
        'currency',
        'payment_method',
        'status',
        'gateway_transaction_id',
        'created_at',
    )
    list_filter = ('status', 'payment_method', 'currency', 'created_at')
    search_fields = ('transaction_id', 'gateway_transaction_id', 'user__username', 'description')
    readonly_fields = ('created_at', 'updated_at', 'completed_at')


@admin.register(Refund)
class RefundAdmin(admin.ModelAdmin):
    list_display = ('refund_id', 'transaction', 'amount', 'status', 'created_at', 'completed_at')
    list_filter = ('status', 'created_at')
    search_fields = ('refund_id', 'transaction__transaction_id', 'reason')
    readonly_fields = ('created_at', 'updated_at', 'completed_at')


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ('user', 'default_payment_method', 'stripe_customer_id', 'razorpay_customer_id', 'created_at')
    search_fields = ('user__username', 'user__email', 'stripe_customer_id', 'razorpay_customer_id')
    readonly_fields = ('created_at', 'updated_at')


@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = ('subscription_id', 'user', 'plan_name', 'amount', 'currency', 'status', 'start_date', 'end_date')
    list_filter = ('status', 'currency', 'plan_name')
    search_fields = ('subscription_id', 'user__username', 'plan_name')
    readonly_fields = ('created_at', 'updated_at')


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ('invoice_number', 'transaction', 'customer', 'total_amount', 'tax_amount', 'is_paid', 'invoice_date')
    list_filter = ('is_paid', 'invoice_date')
    search_fields = ('invoice_number', 'transaction__transaction_id', 'customer__user__username')
    readonly_fields = ('invoice_date', 'created_at', 'updated_at')


@admin.register(WebhookLog)
class WebhookLogAdmin(admin.ModelAdmin):
    list_display = ('event_type', 'status', 'processed_at', 'created_at')
    list_filter = ('status', 'event_type', 'created_at')
    search_fields = ('event_type', 'payload', 'error_message')
    readonly_fields = ('created_at', 'processed_at')


@admin.register(PaymentSettings)
class PaymentSettingsAdmin(admin.ModelAdmin):
    list_display = ('gateway_name', 'is_active', 'updated_at')
    list_filter = ('gateway_name', 'is_active')
    search_fields = ('gateway_name',)
    readonly_fields = ('created_at', 'updated_at')

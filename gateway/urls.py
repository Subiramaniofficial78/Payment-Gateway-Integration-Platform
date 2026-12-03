from django.contrib.auth import views as auth_views
from django.urls import path

from . import api_views, views

app_name = 'gateway'

urlpatterns = [
    # Authentication
    path('login/', auth_views.LoginView.as_view(template_name='registration/login.html'), name='login'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),
    path('register/', views.RegisterView.as_view(), name='register'),

    # Core Payment Checkout & Verification
    path('', views.PaymentInitiateView.as_view(), name='payment_initiate'),
    path('pay/', views.PaymentInitiateView.as_view(), name='pay'),
    path('pay/process/<str:transaction_id>/', views.PaymentProcessView.as_view(), name='payment_process'),
    path('pay/verify/', views.PaymentVerifyView.as_view(), name='payment_verify'),
    path('pay/success/<str:transaction_id>/', views.PaymentSuccessView.as_view(), name='payment_success'),
    path('pay/failure/<str:transaction_id>/', views.PaymentFailureView.as_view(), name='payment_failure'),

    # Dashboard, History, Refunds, Invoices & Excel Export
    path('dashboard/', views.DashboardView.as_view(), name='dashboard'),
    path('transactions/<str:transaction_id>/', views.TransactionDetailView.as_view(), name='transaction_detail'),
    path('refund/<str:transaction_id>/', views.RefundCreateView.as_view(), name='refund_create'),
    path('invoices/<str:invoice_number>/download/', views.InvoiceDownloadView.as_view(), name='invoice_download'),
    path('export/excel/', views.ExportTransactionsExcelView.as_view(), name='export_excel'),

    # Subscriptions
    path('subscriptions/', views.SubscriptionListCreateView.as_view(), name='subscriptions'),
    path('subscriptions/<str:subscription_id>/cancel/', views.SubscriptionCancelView.as_view(), name='subscription_cancel'),

    # Webhooks (CSRF-exempt, cryptographically signed)
    path('webhooks/<str:gateway_name>/', views.WebhookReceiverView.as_view(), name='webhook_receiver'),

    # Django REST Framework APIs
    path('api/transactions/', api_views.TransactionListAPIView.as_view(), name='api_transactions'),
    path('api/transactions/<str:transaction_id>/', api_views.TransactionDetailAPIView.as_view(), name='api_transaction_detail'),
    path('api/payments/initiate/', api_views.PaymentInitiateAPIView.as_view(), name='api_payment_initiate'),
    path('api/payments/verify/', api_views.PaymentVerifyAPIView.as_view(), name='api_payment_verify'),
    path('api/refunds/<str:transaction_id>/', api_views.RefundCreateAPIView.as_view(), name='api_refund_create'),
    path('api/subscriptions/', api_views.SubscriptionListCreateAPIView.as_view(), name='api_subscriptions'),
    path('api/subscriptions/<str:subscription_id>/cancel/', api_views.SubscriptionCancelAPIView.as_view(), name='api_subscription_cancel'),
    path('api/analytics/', api_views.AnalyticsSummaryAPIView.as_view(), name='api_analytics'),
    path('api/webhooks/', api_views.WebhookLogListAPIView.as_view(), name='api_webhooks'),
]

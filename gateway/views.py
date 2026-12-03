import json
from datetime import timedelta
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncDate
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from django.views.generic import DetailView, FormView, ListView, TemplateView

from .forms import PaymentInitiateForm, RefundForm, RegisterForm, SubscriptionCreateForm
from .models import Invoice, PaymentTransaction, Refund, Subscription, WebhookLog
from .services.gateways import PaymentGatewayError, PaymentGatewayService
from .services.invoices import (
    build_invoice_pdf_bytes,
    build_transactions_excel_bytes,
    create_invoice_for_transaction,
)
from .services.security import generate_unique_id


def _user_transactions(user):
    if user.is_staff:
        return PaymentTransaction.objects.all()
    return PaymentTransaction.objects.filter(user=user)


class RegisterView(FormView):
    template_name = 'registration/register.html'
    form_class = RegisterForm

    def form_valid(self, form):
        user = form.save()
        login(self.request, user)
        messages.success(self.request, f'Welcome, {user.username}! Your account is ready.')
        return redirect('gateway:payment_initiate')


class PaymentInitiateView(LoginRequiredMixin, FormView):
    template_name = 'payments/payment.html'
    form_class = PaymentInitiateForm

    def form_valid(self, form):
        data = form.cleaned_data
        method = data['payment_method']
        gateway_name = data['gateway_name']

        extra_details = {}
        if method == 'upi':
            extra_details['upi_id'] = data.get('upi_id', '')
        elif method == 'net_banking':
            extra_details['bank_name'] = data.get('bank_name', '')
        elif method == 'wallet':
            extra_details['wallet_provider'] = data.get('wallet_provider', '')
        elif method == 'crypto':
            extra_details['crypto_network'] = data.get('crypto_network', '')
        elif method in ('credit_card', 'debit_card'):
            extra_details['card_holder_name'] = data.get('card_holder_name', '')

        txn = PaymentTransaction.objects.create(
            transaction_id=generate_unique_id('TXN'),
            user=self.request.user,
            amount=data['amount'],
            currency=data['currency'],
            payment_method=method,
            status='pending',
            description=data.get('description') or f'{dict(PaymentInitiateForm.GATEWAY_CHOICES).get(gateway_name)} Payment',
            card_last_four=data.get('card_last_four', ''),
            card_type=data.get('card_type', ''),
        )

        service = PaymentGatewayService()
        try:
            service.initiate_payment(txn, gateway_name=gateway_name, extra_details=extra_details)
        except Exception as exc:
            txn.status = 'failed'
            txn.gateway_response = json.dumps({'error': str(exc), 'gateway': gateway_name})
            txn.save(update_fields=['status', 'gateway_response', 'updated_at'])
            messages.error(self.request, f'Could not initiate payment: {exc}')
            return redirect('gateway:payment_failure', transaction_id=txn.transaction_id)

        return redirect('gateway:payment_process', transaction_id=txn.transaction_id)


class PaymentProcessView(LoginRequiredMixin, DetailView):
    model = PaymentTransaction
    template_name = 'payments/checkout_verify.html'
    context_object_name = 'transaction'
    slug_field = 'transaction_id'
    slug_url_kwarg = 'transaction_id'

    def get_queryset(self):
        return _user_transactions(self.request.user)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        metadata = self.object.get_gateway_metadata()
        context['gateway_metadata'] = metadata
        context['expected_signature'] = metadata.get('expected_signature', '')
        return context


class PaymentVerifyView(LoginRequiredMixin, View):
    def post(self, request):
        transaction_id = request.POST.get('transaction_id', '').strip()
        txn = get_object_or_404(_user_transactions(request.user), transaction_id=transaction_id)

        outcome = request.POST.get('outcome', 'success')
        signature = request.POST.get('signature', '').strip()
        gateway_payment_id = request.POST.get('gateway_payment_id', '').strip()
        failure_reason = request.POST.get('failure_reason', '').strip()

        service = PaymentGatewayService()
        ok, message = service.verify_payment(
            txn,
            signature=signature,
            gateway_payment_id=gateway_payment_id,
            simulate_outcome=outcome,
            failure_reason=failure_reason,
        )

        if ok:
            messages.success(request, message)
            return redirect('gateway:payment_success', transaction_id=txn.transaction_id)

        messages.error(request, message)
        return redirect('gateway:payment_failure', transaction_id=txn.transaction_id)


class PaymentSuccessView(LoginRequiredMixin, DetailView):
    model = PaymentTransaction
    template_name = 'payments/success.html'
    context_object_name = 'transaction'
    slug_field = 'transaction_id'
    slug_url_kwarg = 'transaction_id'

    def get_queryset(self):
        return _user_transactions(self.request.user).prefetch_related('invoices')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        invoice = self.object.invoices.first()
        if not invoice and self.object.status == 'completed':
            invoice = create_invoice_for_transaction(self.object)
        context['invoice'] = invoice
        return context


class PaymentFailureView(LoginRequiredMixin, DetailView):
    model = PaymentTransaction
    template_name = 'payments/failure.html'
    context_object_name = 'transaction'
    slug_field = 'transaction_id'
    slug_url_kwarg = 'transaction_id'

    def get_queryset(self):
        return _user_transactions(self.request.user)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        meta = self.object.get_gateway_metadata()
        context['failure_reason'] = meta.get('verification', {}).get('reason') or meta.get('error') or 'Transaction could not be completed.'
        return context


class DashboardView(LoginRequiredMixin, ListView):
    model = PaymentTransaction
    template_name = 'payments/dashboard.html'
    context_object_name = 'transactions'
    paginate_by = 15

    def get_filtered_queryset(self):
        qs = _user_transactions(self.request.user).select_related('user').prefetch_related('refunds', 'invoices')
        q = self.request.GET.get('q', '').strip()
        status_filter = self.request.GET.get('status', '').strip()
        method_filter = self.request.GET.get('method', '').strip()
        currency_filter = self.request.GET.get('currency', '').strip()

        if q:
            qs = qs.filter(
                Q(transaction_id__icontains=q)
                | Q(gateway_transaction_id__icontains=q)
                | Q(description__icontains=q)
                | Q(user__username__icontains=q)
            )
        if status_filter:
            qs = qs.filter(status=status_filter)
        if method_filter:
            qs = qs.filter(payment_method=method_filter)
        if currency_filter:
            qs = qs.filter(currency=currency_filter)
        return qs

    def get_queryset(self):
        return self.get_filtered_queryset()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        all_user_txns = _user_transactions(self.request.user)
        filtered_qs = self.get_filtered_queryset()

        total_count = all_user_txns.count()
        completed_qs = all_user_txns.filter(status='completed')
        completed_count = completed_qs.count()
        failed_count = all_user_txns.filter(status='failed').count()
        total_volume = completed_qs.aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
        total_refunded = (
            Refund.objects.filter(transaction__in=all_user_txns, status='completed').aggregate(total=Sum('amount'))['total']
            or Decimal('0.00')
        )
        success_rate = round((completed_count / total_count) * 100, 1) if total_count > 0 else 0.0

        # Chart.js aggregations
        method_stats = list(
            filtered_qs.values('payment_method').annotate(count=Count('id'), volume=Sum('amount')).order_by('-count')
        )
        status_stats = list(filtered_qs.values('status').annotate(count=Count('id')).order_by('status'))
        daily_stats = list(
            filtered_qs.filter(status='completed')
            .annotate(day=TruncDate('created_at'))
            .values('day')
            .annotate(volume=Sum('amount'), count=Count('id'))
            .order_by('day')[:14]
        )

        context.update({
            'total_count': total_count,
            'completed_count': completed_count,
            'failed_count': failed_count,
            'total_volume': total_volume,
            'total_refunded': total_refunded,
            'success_rate': success_rate,
            'webhook_logs': WebhookLog.objects.all()[:8],
            'chart_methods_json': json.dumps({
                'labels': [m['payment_method'].replace('_', ' ').title() for m in method_stats],
                'counts': [m['count'] for m in method_stats],
            }),
            'chart_status_json': json.dumps({
                'labels': [s['status'].title() for s in status_stats],
                'counts': [s['count'] for s in status_stats],
            }),
            'chart_daily_json': json.dumps({
                'labels': [d['day'].strftime('%Y-%m-%d') if d['day'] else '' for d in daily_stats],
                'volumes': [float(d['volume'] or 0) for d in daily_stats],
            }),
            'filter_q': self.request.GET.get('q', ''),
            'filter_status': self.request.GET.get('status', ''),
            'filter_method': self.request.GET.get('method', ''),
            'filter_currency': self.request.GET.get('currency', ''),
        })
        return context


class TransactionDetailView(LoginRequiredMixin, DetailView):
    model = PaymentTransaction
    template_name = 'payments/transaction_detail.html'
    context_object_name = 'transaction'
    slug_field = 'transaction_id'
    slug_url_kwarg = 'transaction_id'

    def get_queryset(self):
        return _user_transactions(self.request.user).prefetch_related('refunds', 'invoices')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['refund_form'] = RefundForm(initial={'amount': self.object.refundable_amount})
        context['gateway_metadata'] = self.object.get_gateway_metadata()
        return context


class RefundCreateView(LoginRequiredMixin, View):
    def post(self, request, transaction_id):
        txn = get_object_or_404(_user_transactions(request.user), transaction_id=transaction_id)
        form = RefundForm(request.POST)
        if not form.is_valid():
            for field, errs in form.errors.items():
                messages.error(request, f'{field}: {", ".join(errs)}')
            return redirect('gateway:transaction_detail', transaction_id=txn.transaction_id)

        service = PaymentGatewayService()
        try:
            refund = service.process_refund(
                txn,
                amount=form.cleaned_data['amount'],
                reason=form.cleaned_data['reason'],
            )
            messages.success(
                request,
                f'Refund {refund.refund_id} for {txn.currency} {refund.amount} processed successfully.',
            )
        except PaymentGatewayError as exc:
            messages.error(request, str(exc))

        return redirect('gateway:transaction_detail', transaction_id=txn.transaction_id)


class InvoiceDownloadView(LoginRequiredMixin, View):
    def get(self, request, invoice_number):
        if request.user.is_staff:
            invoice = get_object_or_404(Invoice, invoice_number=invoice_number)
        else:
            invoice = get_object_or_404(Invoice, invoice_number=invoice_number, customer__user=request.user)

        pdf_bytes = build_invoice_pdf_bytes(invoice)
        response = HttpResponse(pdf_bytes, content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="{invoice.invoice_number}.pdf"'
        return response


class ExportTransactionsExcelView(LoginRequiredMixin, View):
    def get(self, request):
        qs = _user_transactions(request.user).select_related('user')
        status_filter = request.GET.get('status', '').strip()
        method_filter = request.GET.get('method', '').strip()
        if status_filter:
            qs = qs.filter(status=status_filter)
        if method_filter:
            qs = qs.filter(payment_method=method_filter)

        xlsx_bytes = build_transactions_excel_bytes(qs)
        response = HttpResponse(
            xlsx_bytes,
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )
        response['Content-Disposition'] = 'attachment; filename="payment_transactions.xlsx"'
        return response


class SubscriptionListCreateView(LoginRequiredMixin, TemplateView):
    template_name = 'payments/subscriptions.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['subscriptions'] = Subscription.objects.filter(user=self.request.user)
        context['form'] = kwargs.get('form') or SubscriptionCreateForm()
        return context

    def post(self, request):
        form = SubscriptionCreateForm(request.POST)
        if not form.is_valid():
            return self.render_to_response(self.get_context_data(form=form))

        plan_name = form.cleaned_data['plan_name']
        currency = form.cleaned_data['currency']
        amount, duration_days = SubscriptionCreateForm.PLAN_PRICING[plan_name]
        now = timezone.now()

        sub = Subscription.objects.create(
            user=request.user,
            subscription_id=generate_unique_id('SUB'),
            plan_name=plan_name,
            amount=amount,
            currency=currency,
            status='active',
            start_date=now,
            end_date=now + timedelta(days=duration_days),
        )
        messages.success(request, f'Subscription {sub.subscription_id} ({plan_name}) activated.')
        return redirect('gateway:subscriptions')


class SubscriptionCancelView(LoginRequiredMixin, View):
    def post(self, request, subscription_id):
        sub = get_object_or_404(Subscription, user=request.user, subscription_id=subscription_id)
        if sub.status == 'cancelled':
            messages.info(request, 'Subscription is already cancelled.')
        else:
            sub.status = 'cancelled'
            sub.cancellation_date = timezone.now()
            sub.save(update_fields=['status', 'cancellation_date', 'updated_at'])
            messages.success(request, f'Subscription {sub.subscription_id} has been cancelled.')
        return redirect('gateway:subscriptions')


@method_decorator(csrf_exempt, name='dispatch')
class WebhookReceiverView(View):
    """Receives and verifies signed webhooks from Razorpay, Stripe, or PayPal."""

    def post(self, request, gateway_name):
        headers = {
            k: v
            for k, v in request.headers.items()
            if k.lower() in ('x-razorpay-signature', 'stripe-signature', 'paypal-transmission-sig', 'x-webhook-signature', 'content-type')
        }
        service = PaymentGatewayService()
        try:
            log, ok = service.process_webhook(gateway_name, request.body, headers)
        except PaymentGatewayError as exc:
            return JsonResponse({'error': str(exc)}, status=400)

        if not ok:
            return JsonResponse(
                {'status': log.status, 'error': log.error_message, 'webhook_id': log.id},
                status=400,
            )

        return JsonResponse(
            {'status': log.status, 'event_type': log.event_type, 'webhook_id': log.id},
            status=200,
        )

from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import PaymentTransaction, Subscription, WebhookLog
from .serializers import (
    PaymentInitiateSerializer,
    PaymentTransactionSerializer,
    PaymentVerifySerializer,
    RefundCreateSerializer,
    RefundSerializer,
    SubscriptionSerializer,
    WebhookLogSerializer,
)
from .services.gateways import PaymentGatewayError, PaymentGatewayService
from .services.security import extract_masked_card, generate_unique_id, validate_upi_id


def _scoped_transactions(user):
    if user.is_staff:
        return PaymentTransaction.objects.all()
    return PaymentTransaction.objects.filter(user=user)


class TransactionListAPIView(generics.ListAPIView):
    serializer_class = PaymentTransactionSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        qs = _scoped_transactions(self.request.user).prefetch_related('refunds', 'invoices')
        status_filter = self.request.query_params.get('status')
        method_filter = self.request.query_params.get('payment_method')
        if status_filter:
            qs = qs.filter(status=status_filter)
        if method_filter:
            qs = qs.filter(payment_method=method_filter)
        return qs


class TransactionDetailAPIView(generics.RetrieveAPIView):
    serializer_class = PaymentTransactionSerializer
    permission_classes = [permissions.IsAuthenticated]
    lookup_field = 'transaction_id'

    def get_queryset(self):
        return _scoped_transactions(self.request.user).prefetch_related('refunds', 'invoices')


class PaymentInitiateAPIView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        serializer = PaymentInitiateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        method = data['payment_method']
        last_four = ''
        card_type = ''
        extra = {}

        if method in ('credit_card', 'debit_card'):
            card_num = data.get('card_number', '')
            if card_num:
                try:
                    last_four, card_type = extract_masked_card(card_num)
                except ValueError as exc:
                    return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        elif method == 'upi':
            upi_id = data.get('upi_id', '')
            if upi_id and not validate_upi_id(upi_id):
                return Response({'detail': 'Invalid UPI ID format.'}, status=status.HTTP_400_BAD_REQUEST)
            extra['upi_id'] = upi_id
        elif method == 'net_banking':
            extra['bank_name'] = data.get('bank_name', '')

        txn = PaymentTransaction.objects.create(
            transaction_id=generate_unique_id('TXN'),
            user=request.user,
            amount=data['amount'],
            currency=data['currency'],
            payment_method=method,
            status='pending',
            description=data.get('description', 'API Payment'),
            card_last_four=last_four,
            card_type=card_type,
        )
        service = PaymentGatewayService()
        gw_payload = service.initiate_payment(txn, gateway_name=data['gateway_name'], extra_details=extra)

        return Response(
            {
                'transaction': PaymentTransactionSerializer(txn).data,
                'gateway_payload': gw_payload,
            },
            status=status.HTTP_201_CREATED,
        )


class PaymentVerifyAPIView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        serializer = PaymentVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        txn = get_object_or_404(_scoped_transactions(request.user), transaction_id=data['transaction_id'])
        service = PaymentGatewayService()
        ok, message = service.verify_payment(
            txn,
            signature=data.get('signature', ''),
            gateway_payment_id=data.get('gateway_payment_id', ''),
            simulate_outcome=data.get('outcome', 'success'),
        )
        txn.refresh_from_db()
        http_status = status.HTTP_200_OK if ok else status.HTTP_400_BAD_REQUEST
        return Response(
            {
                'verified': ok,
                'message': message,
                'transaction': PaymentTransactionSerializer(txn).data,
            },
            status=http_status,
        )


class RefundCreateAPIView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, transaction_id):
        txn = get_object_or_404(_scoped_transactions(request.user), transaction_id=transaction_id)
        serializer = RefundCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        service = PaymentGatewayService()
        try:
            refund = service.process_refund(
                txn,
                amount=serializer.validated_data['amount'],
                reason=serializer.validated_data['reason'],
            )
        except PaymentGatewayError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(RefundSerializer(refund).data, status=status.HTTP_201_CREATED)


class SubscriptionListCreateAPIView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        subs = Subscription.objects.filter(user=request.user)
        return Response(SubscriptionSerializer(subs, many=True).data)

    def post(self, request):
        plan_name = request.data.get('plan_name', 'Pro Monthly')
        amount = Decimal(str(request.data.get('amount', '1499.00')))
        currency = request.data.get('currency', 'INR')
        days = int(request.data.get('duration_days', 30))

        now = timezone.now()
        sub = Subscription.objects.create(
            user=request.user,
            subscription_id=generate_unique_id('SUB'),
            plan_name=plan_name,
            amount=amount,
            currency=currency,
            status='active',
            start_date=now,
            end_date=now + timedelta(days=days),
        )
        return Response(SubscriptionSerializer(sub).data, status=status.HTTP_201_CREATED)


class SubscriptionCancelAPIView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, subscription_id):
        sub = get_object_or_404(Subscription, user=request.user, subscription_id=subscription_id)
        if sub.status == 'cancelled':
            return Response({'detail': 'Subscription is already cancelled.'}, status=status.HTTP_400_BAD_REQUEST)
        sub.status = 'cancelled'
        sub.cancellation_date = timezone.now()
        sub.save(update_fields=['status', 'cancellation_date', 'updated_at'])
        return Response(SubscriptionSerializer(sub).data)


class AnalyticsSummaryAPIView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        qs = _scoped_transactions(request.user)
        completed = qs.filter(status='completed')
        total_volume = completed.aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
        by_method = list(qs.values('payment_method').annotate(count=Count('id'), volume=Sum('amount')))
        by_status = list(qs.values('status').annotate(count=Count('id')))
        return Response(
            {
                'total_transactions': qs.count(),
                'completed_transactions': completed.count(),
                'total_volume': str(total_volume),
                'by_method': by_method,
                'by_status': by_status,
            }
        )


class WebhookLogListAPIView(generics.ListAPIView):
    serializer_class = WebhookLogSerializer
    permission_classes = [permissions.IsAdminUser]
    queryset = WebhookLog.objects.all()[:50]

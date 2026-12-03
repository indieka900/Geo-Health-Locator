import logging
import smtplib
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth import authenticate, get_user_model, login, logout
from django.contrib.sites.shortcuts import get_current_site
from django.core.cache import cache
from django.core.mail import EmailMessage
from django.db import transaction
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.encoding import force_bytes, force_str
from django.utils.http import url_has_allowed_host_and_scheme, urlsafe_base64_decode, urlsafe_base64_encode
from django.views.decorators.http import require_POST
from django.views.generic import CreateView

from accounts.demo import demo_accounts
from accounts.forms import MedicalPersonnelSignUpForm, UserSignUpForm
from accounts.decorators import has_clinical_access
from accounts.models import CommunityMember, MedicalPersonel
from accounts.tokens import account_activation_token


logger = logging.getLogger(__name__)
LOGIN_ATTEMPT_LIMIT = 10
LOGIN_ATTEMPT_TIMEOUT = 15 * 60
RESEND_ATTEMPT_LIMIT = 5
RESEND_ATTEMPT_TIMEOUT = 60 * 60
SIGNUP_ATTEMPT_LIMIT = 5
SIGNUP_ATTEMPT_TIMEOUT = 60 * 60
INVALID_LOGIN_MESSAGE = 'Invalid email or password.'


def _send_activation_email(request, user):
    current_site = get_current_site(request)
    message = render_to_string(
        'acc_active.html',
        {
            'user': user,
            'domain': current_site.domain,
            'protocol': 'https' if request.is_secure() else 'http',
            'uid': urlsafe_base64_encode(force_bytes(user.pk)),
            'token': account_activation_token.make_token(user),
            'medical_account': user.role == 'Medical Personel',
        },
    )
    EmailMessage(
        subject='Verify your Geo Health account',
        body=message,
        to=[user.email],
    ).send()


def _login_cache_key(request, scope, email):
    address = request.META.get('REMOTE_ADDR', 'unknown')
    return f'login-failures:{scope}:{address}:{email.casefold()}'


def _login_throttled(request, scope, email):
    return cache.get(_login_cache_key(request, scope, email), 0) >= LOGIN_ATTEMPT_LIMIT


def _record_login_failure(request, scope, email):
    key = _login_cache_key(request, scope, email)
    cache.set(key, cache.get(key, 0) + 1, LOGIN_ATTEMPT_TIMEOUT)


def _clear_login_failures(request, scope, email):
    cache.delete(_login_cache_key(request, scope, email))


def _signup_throttled(request):
    address = request.META.get('REMOTE_ADDR', 'unknown')
    key = f'signup:{address}'
    attempts = cache.get(key, 0)
    if attempts >= SIGNUP_ATTEMPT_LIMIT:
        return True
    cache.set(key, attempts + 1, SIGNUP_ATTEMPT_TIMEOUT)
    return False


def _safe_next_url(request, next_target):
    if next_target and url_has_allowed_host_and_scheme(
        next_target,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return next_target
    return None


def _login_redirect(request, fallback, next_target=None):
    return redirect(_safe_next_url(request, next_target) or fallback)


def _reject_login(request, login_url, scope, email, next_target=None):
    if _login_throttled(request, scope, email):
        messages.error(request, 'Too many sign-in attempts. Try again in 15 minutes.')
    else:
        _record_login_failure(request, scope, email)
        messages.error(request, INVALID_LOGIN_MESSAGE)
    target = reverse(login_url)
    safe_next = _safe_next_url(request, next_target)
    if safe_next:
        target = f'{target}?{urlencode({"next": safe_next})}'
    return redirect(target)


class MedicalPersonellSignupView(CreateView):
    model = get_user_model()
    form_class = MedicalPersonnelSignUpForm
    template_name = 'accounts/register.html'

    def get_context_data(self, **kwargs):
        kwargs["user_type"] = "Medical Personel"
        return super().get_context_data(**kwargs)

    def form_valid(self, form):
        if _signup_throttled(self.request):
            form.add_error(None, 'Too many signup attempts. Try again later.')
            return self.form_invalid(form)
        with transaction.atomic():
            user = form.save()
        email_error = False
        try:
            _send_activation_email(self.request, user)
        except (OSError, smtplib.SMTPException):
            logger.exception('Medical signup activation email could not be sent')
            email_error = True
        return render(self.request, 'accounts/activation_sent.html', {
            'medical_account': True,
            'email': user.email,
            'email_error': email_error,
        })


class CommunityMemberSignupView(CreateView):
    model = get_user_model()
    form_class = UserSignUpForm
    template_name = 'accounts/register.html'

    def get_context_data(self, **kwargs):
        kwargs["user_type"] = "Community Member"
        return super().get_context_data(**kwargs)

    def form_valid(self, form):
        if _signup_throttled(self.request):
            form.add_error(None, 'Too many signup attempts. Try again later.')
            return self.form_invalid(form)
        with transaction.atomic():
            user = form.save()
            user.role = 'Community Member'
            user.save(update_fields=['role'])
            CommunityMember.objects.create(user=user)
        email_error = False
        try:
            _send_activation_email(self.request, user)
        except (OSError, smtplib.SMTPException):
            logger.exception('Community signup activation email could not be sent')
            email_error = True
        return render(self.request, 'accounts/activation_sent.html', {
            'medical_account': False,
            'email': user.email,
            'email_error': email_error,
        })


def Communitymemberlogin(request):
    next_target = request.POST.get('next') or request.GET.get('next')
    if (
        request.user.is_authenticated
        and request.user.is_active
        and request.user.role == 'Community Member'
    ):
        return _login_redirect(request, 'mainapp:hospital_list', next_target)

    if request.method == 'POST':
        email = (request.POST.get('email') or '').strip()
        password = request.POST.get('password') or ''
        login_url = 'accounts:login-member'
        if _login_throttled(request, 'community', email):
            return _reject_login(request, login_url, 'community', email, next_target)

        account = get_user_model().objects.filter(email__iexact=email).order_by('created_at', 'pk').first()
        user = (
            authenticate(request, email=account.email, password=password)
            if account is not None
            else None
        )
        if (
            user is None
            or user.role != 'Community Member'
            or not CommunityMember.objects.filter(user=user).exists()
        ):
            return _reject_login(request, login_url, 'community', email, next_target)

        _clear_login_failures(request, 'community', email)
        login(request, user)
        messages.success(request, 'Logged in successfully')
        return _login_redirect(request, 'mainapp:hospital_list', next_target)

    return render(request, 'accounts/login.html', {
        'member': 'member',
        'next': request.GET.get('next', ''),
        'demo_accounts': demo_accounts('community'),
    })


def Medicalpersonellogin(request):
    next_target = request.POST.get('next') or request.GET.get('next')
    if has_clinical_access(request.user):
        return _login_redirect(request, 'mainapp:dashboard', next_target)

    if request.method == 'POST':
        kmdb_number = (request.POST.get('kmdb_number') or '').strip()
        email = (request.POST.get('email') or '').strip()
        password = request.POST.get('password') or ''
        login_url = 'accounts:login-medics'
        if _login_throttled(request, 'medical', email):
            return _reject_login(request, login_url, 'medical', email, next_target)

        account = get_user_model().objects.filter(email__iexact=email).order_by('created_at', 'pk').first()
        user = (
            authenticate(request, email=account.email, password=password)
            if account is not None
            else None
        )
        profile = (
            MedicalPersonel.objects.select_related('hospital').filter(
                user=user,
                kmdb_number__iexact=kmdb_number,
                is_approved=True,
                hospital__isnull=False,
            ).first()
            if user is not None and user.role == 'Medical Personel'
            else None
        )
        if user is None or profile is None:
            return _reject_login(request, login_url, 'medical', email, next_target)

        _clear_login_failures(request, 'medical', email)
        login(request, user)
        messages.success(request, 'Logged in successfully')
        return _login_redirect(request, 'mainapp:dashboard', next_target)

    return render(request, 'accounts/login.html', {
        'medics': 'medics',
        'next': request.GET.get('next', ''),
        'demo_accounts': demo_accounts('medical'),
    })


def resend_activation(request):
    if request.method == 'POST':
        email = (request.POST.get('email') or '').strip()
        address = request.META.get('REMOTE_ADDR', 'unknown')
        rate_key = f'activation-resend:{address}'
        attempts = cache.get(rate_key, 0)
        if attempts < RESEND_ATTEMPT_LIMIT:
            cache.set(rate_key, attempts + 1, RESEND_ATTEMPT_TIMEOUT)
            user = get_user_model().objects.filter(
                email__iexact=email,
                is_active=False,
            ).order_by('created_at', 'pk').first()
            if user is not None:
                try:
                    _send_activation_email(request, user)
                except (OSError, smtplib.SMTPException):
                    logger.exception('Activation email resend failed')
        messages.success(
            request,
            'If an inactive account uses that email, a new activation link has been sent.',
        )
        return redirect('accounts:resend-activation')
    return render(request, 'accounts/resend_activation.html')


@require_POST
def log_out(request):
    logout(request)
    return redirect('mainapp:home')


def RequestPasswordReset(request):
    return render(request, "accounts/RequestPasswordReset.html")


def activate(request, uidb64, token):
    user_model = get_user_model()
    try:
        uid = force_str(urlsafe_base64_decode(uidb64))
        user = user_model.objects.get(pk=uid)
    except (TypeError, ValueError, OverflowError, user_model.DoesNotExist):
        user = None

    login_url = (
        'accounts:login-medics'
        if user is not None and user.role == 'Medical Personel'
        else 'accounts:login-member'
    )
    if user is not None and account_activation_token.check_token(user, token):
        user.is_active = True
        user.activation_nonce = None
        user.save(update_fields=['is_active', 'activation_nonce'])
        if user.role == 'Medical Personel':
            messages.success(
                request,
                'Email verified. An administrator must approve your clinical access before you can sign in.',
            )
        else:
            messages.success(request, 'Account was successfully verified. You can now log in.')
        return redirect(login_url)

    messages.error(request, 'Activation link is invalid or has expired.')
    return redirect(login_url)

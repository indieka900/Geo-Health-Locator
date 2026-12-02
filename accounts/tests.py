from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser
from django.contrib.messages import get_messages
from django.core.cache import cache
from django.core import mail
from django.http import HttpResponse
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from accounts.decorators import administrator_required
from accounts.models import CommunityMember, Hospital, MedicalPersonel, User
from accounts.tokens import account_activation_token


PASSWORD = 'Strong-Passphrase-927!'
EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'


@administrator_required
def admin_only_view(request):
    return HttpResponse('Admin only')


@override_settings(EMAIL_BACKEND=EMAIL_BACKEND)
class AccountWorkflowTests(TestCase):
    def setUp(self):
        cache.clear()
        self.hospital = Hospital.objects.create(hospital_name='Alpha Hospital')

    def signup_data(self, **overrides):
        data = {
            'username': 'newuser',
            'first_name': 'New',
            'last_name': 'User',
            'identification': '12345678',
            'gender': 'Female',
            'phone': '+254712345678',
            'email': 'newuser@example.com',
            'password1': PASSWORD,
            'password2': PASSWORD,
            'kmdb_number': 'KMDB-1001',
            'hospital': self.hospital.pk,
        }
        data.update(overrides)
        return data

    def create_user(self, username, role, is_active=True):
        return User.objects.create_user(
            email=f'{username}@example.com',
            username=username,
            password=PASSWORD,
            role=role,
            is_active=is_active,
        )

    def create_medic(self, username='medic', is_active=True, hospital=None, approved=True):
        user = self.create_user(username, 'Medical Personel', is_active=is_active)
        MedicalPersonel.objects.create(
            user=user,
            kmdb_number=f'KMDB-{username}',
            hospital=hospital if hospital is not None else self.hospital,
            is_approved=approved,
        )
        return user

    def assertMessage(self, response, text):
        messages = [
            str(message).lower()
            for message in get_messages(response.wsgi_request)
        ]
        self.assertTrue(any(text.lower() in message for message in messages), messages)

    def test_medical_signup_creates_one_profile_with_hospital_and_sends_email(self):
        response = self.client.post(
            reverse('accounts:register-medical-personell'),
            self.signup_data(),
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'accounts/activation_sent.html')
        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(MedicalPersonel.objects.count(), 1)
        user = User.objects.get(email='newuser@example.com')
        profile = MedicalPersonel.objects.get(user=user)
        self.assertEqual(user.role, 'Medical Personel')
        self.assertFalse(user.is_active)
        self.assertTrue(user.check_password(PASSWORD))
        self.assertEqual(profile.kmdb_number, 'KMDB-1001')
        self.assertEqual(profile.hospital, self.hospital)
        self.assertFalse(profile.is_approved)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['newuser@example.com'])

    def test_medical_signup_requires_kmdb_and_hospital(self):
        data = self.signup_data()
        data.pop('kmdb_number')
        data.pop('hospital')
        response = self.client.post(
            reverse('accounts:register-medical-personell'),
            data,
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn('kmdb_number', response.context['form'].errors)
        self.assertIn('hospital', response.context['form'].errors)
        self.assertFalse(User.objects.exists())
        self.assertFalse(MedicalPersonel.objects.exists())

    def test_duplicate_kmdb_number_is_rejected_case_insensitively(self):
        self.create_medic('existing-medic')
        response = self.client.post(
            reverse('accounts:register-medical-personell'),
            self.signup_data(
                username='another-medic',
                email='another-medic@example.com',
                kmdb_number='kmdb-existing-medic',
            ),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn('kmdb_number', response.context['form'].errors)
        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(MedicalPersonel.objects.count(), 1)

    def test_signup_email_failure_keeps_created_account_and_offers_resend(self):
        for route_name in (
            'accounts:register-medical-personell',
            'accounts:register-community-member',
        ):
            with self.subTest(route=route_name):
                User.objects.all().delete()
                data = self.signup_data()
                if route_name == 'accounts:register-community-member':
                    data.pop('kmdb_number')
                    data.pop('hospital')
                with patch('accounts.views._send_activation_email', side_effect=OSError('offline')):
                    with self.assertLogs('accounts.views', level='ERROR'):
                        response = self.client.post(reverse(route_name), data)
                self.assertEqual(response.status_code, 200)
                self.assertTemplateUsed(response, 'accounts/activation_sent.html')
                self.assertTrue(response.context['email_error'])
                self.assertEqual(User.objects.count(), 1)
                self.assertEqual(
                    MedicalPersonel.objects.count(),
                    1 if route_name == 'accounts:register-medical-personell' else 0,
                )
                self.assertEqual(
                    CommunityMember.objects.count(),
                    1 if route_name == 'accounts:register-community-member' else 0,
                )

    def test_community_signup_still_creates_profile_and_sends_email(self):
        data = self.signup_data(username='member', email='member@example.com')
        data.pop('kmdb_number')
        data.pop('hospital')
        response = self.client.post(
            reverse('accounts:register-community-member'),
            data,
        )

        self.assertEqual(response.status_code, 200)
        user = User.objects.get(email='member@example.com')
        self.assertEqual(user.role, 'Community Member')
        self.assertFalse(user.is_active)
        self.assertEqual(CommunityMember.objects.filter(user=user).count(), 1)
        self.assertEqual(len(mail.outbox), 1)

    def test_duplicate_email_is_rejected_case_insensitively_with_generic_error(self):
        self.create_user('existing-user', 'Community Member')
        response = self.client.post(
            reverse('accounts:register-community-member'),
            self.signup_data(
                username='case-variant',
                email='EXISTING-USER@EXAMPLE.COM',
                phone='+254712345679',
            ),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn('email', response.context['form'].errors)
        self.assertEqual(
            response.context['form'].errors['email'],
            ['We could not create an account with those details.'],
        )
        self.assertEqual(User.objects.count(), 1)

    def test_signup_normalizes_email_case(self):
        response = self.client.post(
            reverse('accounts:register-community-member'),
            self.signup_data(email='NewUser@Example.COM'),
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(User.objects.get().email, 'newuser@example.com')

    def test_signup_uses_django_password_validation(self):
        response = self.client.post(
            reverse('accounts:register-community-member'),
            self.signup_data(password1='password', password2='password'),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn('password2', response.context['form'].errors)
        self.assertFalse(User.objects.exists())

    @patch('accounts.views.SIGNUP_ATTEMPT_LIMIT', 2)
    def test_public_signup_is_throttled_per_ip(self):
        for index in range(2):
            data = self.signup_data(
                username=f'member-{index}',
                email=f'member-{index}@example.com',
                phone=f'+2547123456{index:02d}',
            )
            data.pop('kmdb_number')
            data.pop('hospital')
            response = self.client.post(
                reverse('accounts:register-community-member'),
                data,
            )
            self.assertTemplateUsed(response, 'accounts/activation_sent.html')

        data = self.signup_data(username='member-blocked', email='member-blocked@example.com')
        data.pop('kmdb_number')
        data.pop('hospital')
        response = self.client.post(
            reverse('accounts:register-community-member'),
            data,
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            'Too many signup attempts. Try again later.',
            str(response.context['form'].non_field_errors()),
        )
        self.assertEqual(User.objects.count(), 2)
        self.assertEqual(len(mail.outbox), 2)

    def test_signup_form_associates_password_help_and_errors(self):
        data = self.signup_data(password2='Does-Not-Match-927!')
        data.pop('kmdb_number')
        data.pop('hospital')
        response = self.client.post(
            reverse('accounts:register-community-member'),
            data,
        )

        self.assertContains(
            response,
            'aria-describedby="id_password2_help id_password2_error"',
        )
        self.assertContains(response, 'aria-invalid="true"')
        self.assertContains(response, 'id="id_password2_error"')

    def test_unknown_community_email_does_not_raise_unbound_variable(self):
        response = self.client.post(
            reverse('accounts:login-member'),
            {'email': 'missing@example.com', 'password': PASSWORD},
        )

        self.assertRedirects(
            response,
            reverse('accounts:login-member'),
            fetch_redirect_response=False,
        )
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertMessage(response, 'invalid email or password')

    def test_community_login_accepts_only_community_accounts(self):
        medic = self.create_medic()
        response = self.client.post(
            reverse('accounts:login-member'),
            {'email': medic.email, 'password': PASSWORD},
        )

        self.assertRedirects(
            response,
            reverse('accounts:login-member'),
            fetch_redirect_response=False,
        )
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_demo_accounts_panel_only_in_debug(self):
        from django.test import override_settings as _override
        demo = User.objects.create_user(email='demo.member@demo.geohealth.test', username='demo.member',
                                        password='x-Strong-pass-1', role='Community Member', first_name='Mary')
        CommunityMember.objects.create(user=demo)
        with _override(DEBUG=True):
            page = self.client.get(reverse('accounts:login-member'))
        self.assertContains(page, 'Demo accounts')
        self.assertContains(page, 'demo.member@demo.geohealth.test')
        with _override(DEBUG=False):
            page = self.client.get(reverse('accounts:login-member'))
        self.assertNotContains(page, 'Demo accounts')
        self.assertNotContains(page, 'GeoHealthDemo')

    def test_login_page_preserves_next_in_hidden_field(self):
        target = reverse('mainapp:hospital_list')
        response = self.client.get(
            f"{reverse('accounts:login-member')}?next={target}",
        )

        self.assertContains(response, f'name="next" value="{target}"')

    def test_community_login_redirects_to_safe_next_destination(self):
        member = self.create_user('next-member', 'Community Member')
        CommunityMember.objects.create(user=member)
        target = reverse('mainapp:hospital_list')
        response = self.client.post(
            reverse('accounts:login-member'),
            {'email': member.email, 'password': PASSWORD, 'next': target},
        )

        self.assertRedirects(response, target, fetch_redirect_response=False)

    def test_login_rejects_external_next_destination(self):
        member = self.create_user('external-next-member', 'Community Member')
        CommunityMember.objects.create(user=member)
        response = self.client.post(
            reverse('accounts:login-member'),
            {
                'email': member.email,
                'password': PASSWORD,
                'next': 'https://evil.example/phishing',
            },
        )

        self.assertRedirects(
            response,
            reverse('mainapp:hospital_list'),
            fetch_redirect_response=False,
        )

    def test_medical_login_accepts_matching_active_medic(self):
        medic = self.create_medic()
        profile = MedicalPersonel.objects.get(user=medic)
        response = self.client.post(
            reverse('accounts:login-medics'),
            {
                'email': medic.email,
                'password': PASSWORD,
                'kmdb_number': profile.kmdb_number,
            },
        )

        self.assertRedirects(
            response,
            reverse('mainapp:dashboard'),
            fetch_redirect_response=False,
        )
        self.assertEqual(self.client.session['_auth_user_id'], str(medic.pk))

    def test_medical_login_rejects_another_role(self):
        member = self.create_user('wrongrole', 'Community Member')
        CommunityMember.objects.create(user=member)
        MedicalPersonel.objects.create(
            user=member,
            kmdb_number='KMDB-wrongrole',
            hospital=self.hospital,
        )
        response = self.client.post(
            reverse('accounts:login-medics'),
            {
                'email': member.email,
                'password': PASSWORD,
                'kmdb_number': 'KMDB-wrongrole',
            },
        )

        self.assertRedirects(
            response,
            reverse('accounts:login-medics'),
            fetch_redirect_response=False,
        )
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_inactive_accounts_cannot_log_in(self):
        medic = self.create_medic('inactive-medic', is_active=False)
        profile = MedicalPersonel.objects.get(user=medic)
        response = self.client.post(
            reverse('accounts:login-medics'),
            {
                'email': medic.email,
                'password': PASSWORD,
                'kmdb_number': profile.kmdb_number,
            },
        )
        self.assertRedirects(
            response,
            reverse('accounts:login-medics'),
            fetch_redirect_response=False,
        )
        self.assertMessage(response, 'invalid email or password')
        self.assertNotIn('_auth_user_id', self.client.session)

        member = self.create_user('inactive-member', 'Community Member', is_active=False)
        CommunityMember.objects.create(user=member)
        response = self.client.post(
            reverse('accounts:login-member'),
            {'email': member.email, 'password': PASSWORD},
        )
        self.assertMessage(response, 'invalid email or password')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_medical_activation_redirects_to_medical_login(self):
        user = self.create_medic('activation-medic', is_active=False)
        uid = urlsafe_base64_encode(force_bytes(user.pk))
        token = account_activation_token.make_token(user)
        response = self.client.get(
            reverse('accounts:activate', kwargs={'uidb64': uid, 'token': token}),
        )

        self.assertRedirects(
            response,
            reverse('accounts:login-medics'),
            fetch_redirect_response=False,
        )
        user.refresh_from_db()
        self.assertTrue(user.is_active)
        self.assertMessage(response, 'administrator must approve')

    def test_activation_link_cannot_reactivate_a_deactivated_account(self):
        user = self.create_medic('one-time-activation', is_active=False)
        user.activation_nonce = 'single-use-nonce'
        user.save(update_fields=['activation_nonce'])
        uid = urlsafe_base64_encode(force_bytes(user.pk))
        token = account_activation_token.make_token(user)
        activation_url = reverse(
            'accounts:activate',
            kwargs={'uidb64': uid, 'token': token},
        )

        self.assertRedirects(
            self.client.get(activation_url),
            reverse('accounts:login-medics'),
            fetch_redirect_response=False,
        )
        user.refresh_from_db()
        self.assertTrue(user.is_active)
        self.assertIsNone(user.activation_nonce)

        user.is_active = False
        user.save(update_fields=['is_active'])
        response = self.client.get(activation_url)
        self.assertRedirects(
            response,
            reverse('accounts:login-medics'),
            fetch_redirect_response=False,
        )
        self.assertMessage(response, 'invalid or has expired')
        user.refresh_from_db()
        self.assertFalse(user.is_active)

    def test_invalid_activation_redirects_with_error(self):
        response = self.client.get(
            reverse(
                'accounts:activate',
                kwargs={'uidb64': 'invalid', 'token': 'invalid'},
            ),
        )

        self.assertRedirects(
            response,
            reverse('accounts:login-member'),
            fetch_redirect_response=False,
        )
        self.assertMessage(response, 'invalid or has expired')

    def test_medical_access_requires_administrator_approval(self):
        medic = self.create_medic('pending-medic', approved=False)
        profile = MedicalPersonel.objects.get(user=medic)
        credentials = {
            'email': medic.email,
            'password': PASSWORD,
            'kmdb_number': profile.kmdb_number,
        }

        response = self.client.post(reverse('accounts:login-medics'), credentials)
        self.assertRedirects(response, reverse('accounts:login-medics'), fetch_redirect_response=False)
        self.assertMessage(response, 'invalid email or password')
        self.assertNotIn('_auth_user_id', self.client.session)

        self.client.force_login(medic)
        response = self.client.get(reverse('mainapp:dashboard'))
        self.assertRedirects(
            response,
            f"{reverse('accounts:login-medics')}?next={reverse('mainapp:dashboard')}",
            fetch_redirect_response=False,
        )

        profile.is_approved = True
        profile.save(update_fields=['is_approved'])
        response = self.client.post(reverse('accounts:login-medics'), credentials)
        self.assertRedirects(response, reverse('mainapp:dashboard'), fetch_redirect_response=False)
        self.assertEqual(self.client.session['_auth_user_id'], str(medic.pk))

    def test_medical_login_rejects_wrong_kmdb_with_generic_error(self):
        medic = self.create_medic('wrong-kmdb')
        response = self.client.post(
            reverse('accounts:login-medics'),
            {'email': medic.email, 'password': PASSWORD, 'kmdb_number': 'KMDB-unknown'},
        )

        self.assertMessage(response, 'invalid email or password')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_repeated_login_failures_are_throttled(self):
        for _ in range(10):
            self.client.post(
                reverse('accounts:login-member'),
                {'email': 'missing@example.com', 'password': 'wrong'},
            )
        response = self.client.post(
            reverse('accounts:login-member'),
            {'email': 'missing@example.com', 'password': 'wrong'},
        )

        self.assertMessage(response, 'too many sign-in attempts')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_activation_email_can_be_resent_without_revealing_accounts(self):
        user = self.create_medic('resend-medic', is_active=False)
        response = self.client.post(
            reverse('accounts:resend-activation'),
            {'email': user.email.upper()},
        )

        self.assertRedirects(response, reverse('accounts:resend-activation'), fetch_redirect_response=False)
        self.assertMessage(response, 'if an inactive account uses that email')
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [user.email])

        response = self.client.post(
            reverse('accounts:resend-activation'),
            {'email': 'unknown@example.com'},
        )
        self.assertMessage(response, 'if an inactive account uses that email')
        self.assertEqual(len(mail.outbox), 1)

        user.is_active = True
        user.save(update_fields=['is_active'])
        self.client.post(reverse('accounts:resend-activation'), {'email': user.email})
        self.assertEqual(len(mail.outbox), 1)

    def test_permissions_are_limited_to_active_staff_or_admins(self):
        ordinary = self.create_user('ordinary', 'Community Member')
        medic = self.create_medic('permission-medic')
        inactive_admin = User.objects.create_user(
            email='inactive-admin@example.com',
            username='inactive-admin',
            password=PASSWORD,
            role='Administrator',
            is_active=False,
            is_admin=True,
            is_staff=True,
        )
        active_admin = User.objects.create_user(
            email='active-admin@example.com',
            username='active-admin',
            password=PASSWORD,
            role='Administrator',
            is_admin=True,
            is_staff=True,
        )

        for user, expected in (
            (ordinary, False),
            (medic, False),
            (inactive_admin, False),
            (active_admin, True),
        ):
            with self.subTest(user=user.username):
                self.assertEqual(user.has_perm('accounts.change_user'), expected)
                self.assertEqual(user.has_module_perms('accounts'), expected)

    def test_administrator_decorator_uses_real_accounts_login_path(self):
        request = RequestFactory().get('/admin-only/')
        request.user = AnonymousUser()
        response = admin_only_view(request)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url.split('?')[0], reverse('accounts:login-medics'))

    def test_logout_requires_post(self):
        user = self.create_user('logout-user', 'Community Member')
        self.client.force_login(user)

        self.assertEqual(self.client.get(reverse('accounts:logout')).status_code, 405)
        self.assertRedirects(
            self.client.post(reverse('accounts:logout')),
            reverse('mainapp:home'),
        )

    @override_settings(DEBUG=False, ALLOWED_HOSTS=['testserver'])
    def test_404_page_renders_with_public_theme_and_recovery_links(self):
        response = self.client.get('/page-that-does-not-exist/')

        self.assertEqual(response.status_code, 404)
        self.assertTemplateUsed(response, '404.html')
        self.assertContains(response, 'We couldn’t find that page', status_code=404)
        self.assertContains(response, reverse('mainapp:hospital_list'), status_code=404)
        self.assertContains(response, '/static/images/teal-ocean/geo-health-map-contours.svg', status_code=404)

from unittest.mock import patch
from urllib.parse import urlencode

from django.db import IntegrityError, transaction
from django.http import Http404
from django.test import RequestFactory, TestCase, override_settings
from django.urls import resolve, reverse

from accounts.models import CommunityMember, Hospital, MedicalPersonel, User
from geo_health_app.forms import OrderAmbulanceForm, ReportDiseaseForm, TreatPatientForm
from geo_health_app.models import Disease, Patient, TreatPatient


PASSWORD = 'Strong-Passphrase-927!'
EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'


@override_settings(EMAIL_BACKEND=EMAIL_BACKEND)
class ClinicalWorkflowTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.hospital_a = Hospital.objects.create(hospital_name='Alpha Hospital')
        self.hospital_b = Hospital.objects.create(hospital_name='Beta Hospital')
        self.member = self.create_user('member', 'Community Member')
        CommunityMember.objects.create(user=self.member)
        self.medic_a = self.create_medic('medic-a', self.hospital_a)
        self.medic_b = self.create_medic('medic-b', self.hospital_b)
        self.medic_without_hospital = self.create_medic('medic-no-hospital', None)

    def create_user(self, username, role):
        return User.objects.create_user(
            email=f'{username}@example.com',
            username=username,
            password=PASSWORD,
            role=role,
        )

    def create_medic(self, username, hospital):
        user = self.create_user(username, 'Medical Personel')
        MedicalPersonel.objects.create(
            user=user,
            kmdb_number=f'KMDB-{username}',
            hospital=hospital,
            is_approved=True,
        )
        return user

    def treatment_data(self, **overrides):
        data = {
            'full_name': 'New Patient',
            'ip_op_number': '1001',
            'age': '34',
            'height': '170',
            'bp_reading': '120',
            'glucose_level': '90',
            'weight_reading': '70',
            'temperature_reading': '37',
            'symptoms': 'Fever and headache',
            'prescribe_lab_test': 'Full blood count',
            'treatment_status': 'Not Treated',
        }
        data.update(overrides)
        return data

    def create_treatment(self, full_name, op_number, hospital, reported_to):
        return TreatPatient.objects.create(
            full_name=full_name,
            ip_op_number=op_number,
            hospital=hospital,
            reported_to=reported_to,
            reported_to_hospital=hospital,
            type_l='Disease',
            height=170,
            bp_reading=120,
            glucose_level=90,
            weight_reading=70,
            temperature_reading=37,
        )

    def test_disease_report_requires_login(self):
        url = reverse('mainapp:report_disease', args=[self.hospital_a.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith(reverse('accounts:login-member')))

        response = self.client.post(
            url,
            {'symptoms': 'Cough', 'latitude': '-3.4', 'longitude': '38.5'},
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Disease.objects.exists())

    def test_community_submissions_reject_non_community_roles(self):
        for route_name, data in (
            ('mainapp:report_disease', {'symptoms': 'Cough'}),
            ('mainapp:order-ambulance', self.treatment_data(full_name='Blocked Patient')),
        ):
            with self.subTest(route=route_name):
                self.client.force_login(self.medic_a)
                submission_url = reverse(route_name, args=[self.hospital_a.pk])
                response = self.client.post(submission_url, data)
                self.assertRedirects(
                    response,
                    f"{reverse('accounts:login-member')}?{urlencode({'next': submission_url})}",
                    fetch_redirect_response=False,
                )
        self.assertFalse(Disease.objects.exists())
        self.assertFalse(Patient.objects.exists())

        member_without_profile = self.create_user('missing-profile', 'Community Member')
        self.client.force_login(member_without_profile)
        submission_url = reverse('mainapp:report_disease', args=[self.hospital_a.pk])
        response = self.client.post(submission_url, {'symptoms': 'Cough'})
        self.assertRedirects(
            response,
            f"{reverse('accounts:login-member')}?{urlencode({'next': submission_url})}",
            fetch_redirect_response=False,
        )
        self.assertFalse(Disease.objects.exists())

    def test_disease_report_stores_selected_hospital_and_reporter(self):
        self.client.force_login(self.member)
        response = self.client.post(
            reverse('mainapp:report_disease', args=[self.hospital_b.pk]),
            {'symptoms': 'Cough', 'latitude': '-3.4', 'longitude': '38.5'},
        )

        self.assertRedirects(
            response,
            reverse('mainapp:hospital_list'),
            fetch_redirect_response=False,
        )
        disease = Disease.objects.get()
        self.assertEqual(disease.reported_to, self.hospital_b.hospital_name)
        self.assertEqual(disease.reported_to_hospital, self.hospital_b)
        self.assertEqual(list(disease.reporter.all()), [self.member])

    def test_disease_report_returns_404_for_unknown_hospital(self):
        url = reverse('mainapp:report_disease', args=[999999])
        request = self.factory.post(url, {'symptoms': 'Cough'})
        request.user = self.member
        with self.assertRaises(Http404):
            resolve(url).func(request, id=999999)

    def test_ambulance_requires_login(self):
        url = reverse('mainapp:order-ambulance', args=[self.hospital_a.pk])
        response = self.client.post(
            url,
            self.treatment_data(full_name='Ambulance Patient'),
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith(reverse('accounts:login-member')))
        self.assertFalse(Patient.objects.exists())

    def test_ambulance_stores_selected_hospital_type_and_reporter(self):
        self.client.force_login(self.member)
        response = self.client.post(
            reverse('mainapp:order-ambulance', args=[self.hospital_b.pk]),
            {
                'full_name': 'Ambulance Patient',
                'type_l': 'Disease',
                'age': '40',
                'health_situation': 'Breathing difficulty',
                'symptoms': 'Shortness of breath',
                'latitude': '-3.4',
                'longitude': '38.5',
            },
        )

        patient = Patient.objects.get(full_name='Ambulance Patient')
        self.assertRedirects(
            response,
            reverse('mainapp:track_ambulance', args=[patient.pk]),
            fetch_redirect_response=False,
        )
        self.assertEqual(patient.type_l, 'Ambulance')
        self.assertEqual(patient.reported_to, self.hospital_b.hospital_name)
        self.assertEqual(patient.reported_to_hospital, self.hospital_b)
        self.assertNotEqual(patient.reported_to, 'Mwatate Sub-County Hospital')
        self.assertEqual(list(patient.reporter.all()), [self.member])

    def test_treatment_stores_ip_op_number_hospital_and_reporter(self):
        self.client.force_login(self.medic_a)
        response = self.client.post(
            reverse('mainapp:treat_patient'),
            self.treatment_data(),
        )

        self.assertRedirects(
            response,
            reverse('mainapp:dashboard'),
            fetch_redirect_response=False,
        )
        treatment = TreatPatient.objects.get()
        self.assertEqual(treatment.ip_op_number, 1001)
        self.assertEqual(treatment.hospital, self.hospital_a)
        self.assertEqual(treatment.reported_to, self.hospital_a.hospital_name)
        self.assertEqual(treatment.treatment_status, 'Not Treated')
        self.assertEqual(list(treatment.reporter.all()), [self.medic_a])

    def test_treatment_status_can_be_registered(self):
        self.client.force_login(self.medic_a)
        response = self.client.post(
            reverse('mainapp:treat_patient'),
            self.treatment_data(ip_op_number='1002', treatment_status='In Progress'),
        )

        self.assertRedirects(
            response,
            reverse('mainapp:dashboard'),
            fetch_redirect_response=False,
        )
        self.assertEqual(TreatPatient.objects.get().treatment_status, 'In Progress')

    def test_op_ip_number_is_unique_only_within_a_hospital(self):
        self.client.force_login(self.medic_a)
        response = self.client.post(
            reverse('mainapp:treat_patient'),
            self.treatment_data(ip_op_number='1001'),
        )
        self.assertRedirects(response, reverse('mainapp:dashboard'), fetch_redirect_response=False)

        response = self.client.post(
            reverse('mainapp:treat_patient'),
            self.treatment_data(ip_op_number='1001', full_name='Duplicate Number'),
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn('ip_op_number', response.context['form'].errors)
        self.assertEqual(TreatPatient.objects.count(), 1)

        self.client.force_login(self.medic_b)
        response = self.client.post(
            reverse('mainapp:treat_patient'),
            self.treatment_data(ip_op_number='1001', full_name='Other Hospital Patient'),
        )
        self.assertRedirects(response, reverse('mainapp:dashboard'), fetch_redirect_response=False)
        self.assertEqual(TreatPatient.objects.count(), 2)

    def test_database_enforces_hospital_scoped_op_ip_number(self):
        self.create_treatment('Unique Patient', 1001, self.hospital_a, self.hospital_a.hospital_name)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.create_treatment('Duplicate Patient', 1001, self.hospital_a, self.hospital_a.hospital_name)

    @patch(
        'geo_health_app.models.TreatPatient.save',
        side_effect=IntegrityError('UNIQUE constraint failed: ip_op_number'),
    )
    def test_treatment_database_conflict_returns_field_error(self, mocked_save):
        self.client.force_login(self.medic_a)
        response = self.client.post(
            reverse('mainapp:treat_patient'),
            self.treatment_data(),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn('ip_op_number', response.context['form'].errors)
        self.assertEqual(TreatPatient.objects.count(), 0)
        mocked_save.assert_called_once()

    def test_medic_without_hospital_cannot_submit_treatment(self):
        self.client.force_login(self.medic_without_hospital)
        for method in ('get', 'post'):
            with self.subTest(method=method):
                response = getattr(self.client, method)(
                    reverse('mainapp:treat_patient'),
                    self.treatment_data() if method == 'post' else {},
                )
                self.assertRedirects(
                    response,
                    f"{reverse('accounts:login-medics')}?{urlencode({'next': reverse('mainapp:treat_patient')})}",
                    fetch_redirect_response=False,
                )
        self.assertFalse(TreatPatient.objects.exists())

    def test_dashboard_and_lab_lists_use_stable_hospital_scope(self):
        modern = self.create_treatment(
            'Modern Patient', 2001, self.hospital_a, 'A different recorded name',
        )
        pending = self.create_treatment(
            'Pending Patient', 2002, self.hospital_a, self.hospital_a.hospital_name,
        )
        pending.prescribe_lab_test = 'Full blood count'
        pending.save(update_fields=['prescribe_lab_test'])
        legacy = self.create_treatment(
            'Unlinked Patient', 2003, None, self.hospital_a.hospital_name,
        )
        foreign = self.create_treatment(
            'Foreign Patient', 2004, self.hospital_b, self.hospital_a.hospital_name,
        )
        modern.lab_test_results = 'Normal blood count'
        modern.save(update_fields=['lab_test_results'])
        self.client.force_login(self.medic_a)

        dashboard = self.client.get(reverse('mainapp:dashboard'))
        self.assertEqual(
            set(dashboard.context['patients'].values_list('pk', flat=True)),
            {modern.pk, pending.pk},
        )

        pending_tests = self.client.get(reverse('mainapp:tests'))
        self.assertEqual(
            set(pending_tests.context['tests'].values_list('pk', flat=True)),
            {pending.pk},
        )

        completed = self.client.get(reverse('mainapp:lists'))
        self.assertEqual(
            set(completed.context['tests'].values_list('pk', flat=True)),
            {modern.pk},
        )
        self.assertNotIn(legacy.pk, dashboard.context['patients'].values_list('pk', flat=True))
        self.assertNotIn(foreign.pk, dashboard.context['patients'].values_list('pk', flat=True))

    def test_pending_lab_queue_only_includes_prescribed_tests(self):
        prescribed = self.create_treatment(
            'Prescribed Lab', 2101, self.hospital_a, self.hospital_a.hospital_name,
        )
        prescribed.prescribe_lab_test = 'Full blood count'
        prescribed.save(update_fields=['prescribe_lab_test'])
        self.create_treatment(
            'No Lab', 2102, self.hospital_a, self.hospital_a.hospital_name,
        )
        self.client.force_login(self.medic_a)

        response = self.client.get(reverse('mainapp:tests'))

        self.assertEqual(
            list(response.context['tests'].values_list('pk', flat=True)),
            [prescribed.pk],
        )

    def test_results_and_prescriptions_require_post_to_update(self):
        treatment = self.create_treatment(
            'Own Patient', 3001, self.hospital_a, self.hospital_a.hospital_name,
        )
        self.client.force_login(self.medic_a)

        for route_name, post_data, field, value in (
            ('mainapp:results', {'results': 'Positive'}, 'lab_test_results', 'Positive'),
            ('mainapp:prescribe', {'drugs': 'Amoxicillin'}, 'drug_prescription', 'Amoxicillin'),
        ):
            with self.subTest(route=route_name):
                url = reverse(route_name, args=[treatment.pk])
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                treatment.refresh_from_db()
                self.assertIsNone(getattr(treatment, field))

                response = self.client.put(url, post_data)
                self.assertEqual(response.status_code, 405)
                treatment.refresh_from_db()
                self.assertIsNone(getattr(treatment, field))

                response = self.client.post(url, post_data)
                self.assertRedirects(
                    response,
                    reverse('mainapp:lists'),
                    fetch_redirect_response=False,
                )
                treatment.refresh_from_db()
                self.assertEqual(getattr(treatment, field), value)

    def test_another_hospital_cannot_read_or_update_results_or_prescriptions(self):
        modern = self.create_treatment(
            'Other Hospital Patient', 4001, self.hospital_a, self.hospital_a.hospital_name,
        )
        legacy = self.create_treatment(
            'Other Hospital Legacy', 4002, None, self.hospital_a.hospital_name,
        )
        for treatment in (modern, legacy):
            for route_name, post_data, field in (
                ('mainapp:results', {'results': 'Confidential'}, 'lab_test_results'),
                ('mainapp:prescribe', {'drugs': 'Confidential'}, 'drug_prescription'),
            ):
                with self.subTest(treatment=treatment.pk, route=route_name):
                    url = reverse(route_name, args=[treatment.pk])
                    for method in ('get', 'post'):
                        request = getattr(self.factory, method)(url, post_data)
                        request.user = self.medic_b
                        with self.assertRaises(Http404):
                            resolve(url).func(request, treatment.pk)
                    treatment.refresh_from_db()
                    self.assertIsNone(getattr(treatment, field))

    def test_unlinked_treatment_cannot_be_claimed_by_matching_name(self):
        treatment = self.create_treatment(
            'Unlinked Patient', 5001, None, self.hospital_a.hospital_name,
        )
        self.client.force_login(self.medic_a)
        response = self.client.post(
            reverse('mainapp:results', args=[treatment.pk]),
            {'results': 'Unsafe result'},
        )

        self.assertEqual(response.status_code, 404)
        treatment.refresh_from_db()
        self.assertIsNone(treatment.lab_test_results)

    def test_repeat_patient_name_is_allowed_for_separate_visits(self):
        self.create_treatment('Repeat Patient', 7001, self.hospital_a, self.hospital_a.hospital_name)
        self.create_treatment('Repeat Patient', 7002, self.hospital_a, self.hospital_a.hospital_name)

        self.assertEqual(TreatPatient.objects.filter(full_name='Repeat Patient').count(), 2)

    def test_deleting_hospital_preserves_treatment_records(self):
        treatment = self.create_treatment(
            'Preserved Patient', 7003, self.hospital_a, self.hospital_a.hospital_name,
        )
        self.hospital_a.delete()

        treatment.refresh_from_db()
        self.assertIsNone(treatment.hospital)
        self.assertTrue(TreatPatient.objects.filter(pk=treatment.pk).exists())

    def test_reused_hospital_name_does_not_expose_historical_submissions(self):
        Disease.objects.create(
            reported_to=self.hospital_a.hospital_name,
            reported_to_hospital=self.hospital_a,
            symptoms='Historical symptoms',
        )
        Patient.objects.create(
            reported_to=self.hospital_a.hospital_name,
            reported_to_hospital=self.hospital_a,
            type_l='Ambulance',
            full_name='Historical Ambulance Patient',
        )
        self.create_treatment(
            'Historical Treatment', 7005, self.hospital_a, self.hospital_a.hospital_name,
        )
        self.hospital_a.delete()
        replacement = Hospital.objects.create(hospital_name='Alpha Hospital')
        replacement_medic = self.create_medic('medic-replacement', replacement)
        self.client.force_login(replacement_medic)

        dashboard = self.client.get(reverse('mainapp:dashboard'))
        self.assertEqual(dashboard.context['dis'], 0)
        self.assertEqual(dashboard.context['ambulance_count'], 0)
        self.assertEqual(dashboard.context['patient_count'], 0)
        self.assertFalse(self.client.get(reverse('mainapp:diseases')).context['diseases'].exists())
        self.assertFalse(self.client.get(reverse('mainapp:ambulances-lists')).context['diseases'].exists())

    def test_symptom_reports_exclude_inherited_patient_records(self):
        Disease.objects.create(
            reported_to=self.hospital_a.hospital_name,
            reported_to_hospital=self.hospital_a,
            symptoms='Migraine and light sensitivity',
        )
        Patient.objects.create(
            reported_to=self.hospital_a.hospital_name,
            reported_to_hospital=self.hospital_a,
            type_l='Ambulance',
            full_name='Ambulance Patient',
        )
        self.create_treatment(
            'Treatment Patient', 7006, self.hospital_a, self.hospital_a.hospital_name,
        )
        self.client.force_login(self.medic_a)

        response = self.client.get(reverse('mainapp:diseases'))
        dashboard = self.client.get(reverse('mainapp:dashboard'))

        self.assertEqual(response.context['diseases'].count(), 1)
        self.assertEqual(dashboard.context['dis'], 1)
        self.assertContains(response, 'Migraine and light sensitivity')
        self.assertNotContains(response, 'Ambulance Patient')
        self.assertNotContains(response, 'Treatment Patient')
        self.assertTemplateUsed(response, 'clinical/reports.html')

    def test_hospital_directory_provides_serializable_map_data(self):
        self.hospital_a.latitude = -3.4
        self.hospital_a.longitude = 38.5
        self.hospital_a.save(update_fields=['latitude', 'longitude'])

        response = self.client.get(reverse('mainapp:hospital_list'))

        self.assertIsInstance(response.context['hospitals'], list)
        self.assertTrue(response.context['has_mappable_hospitals'])
        self.assertEqual(response.context['hospitals'][0]['hospital_name'], 'Alpha Hospital')
        self.assertTemplateUsed(response, 'public/hospitals.html')

    def test_invalid_coordinates_do_not_enable_the_map(self):
        self.hospital_a.latitude = 91
        self.hospital_a.longitude = 38.5
        self.hospital_a.save(update_fields=['latitude', 'longitude'])
        self.hospital_b.latitude = None
        self.hospital_b.longitude = None
        self.hospital_b.save(update_fields=['latitude', 'longitude'])

        response = self.client.get(reverse('mainapp:hospital_list'))

        self.assertFalse(response.context['has_mappable_hospitals'])
        self.assertContains(response, 'The hospital map will appear')

    def test_informational_pages_render(self):
        for route_name, template_name in (
            ('mainapp:how_it_works', 'public/how_it_works.html'),
            ('mainapp:about', 'public/about.html'),
            ('mainapp:privacy', 'public/privacy.html'),
            ('mainapp:help', 'public/help.html'),
        ):
            with self.subTest(route=route_name):
                response = self.client.get(reverse(route_name))
                self.assertEqual(response.status_code, 200)
                self.assertTemplateUsed(response, template_name)

    def test_blank_results_and_prescriptions_are_not_saved(self):
        treatment = self.create_treatment(
            'Blank Result Patient', 7004, self.hospital_a, self.hospital_a.hospital_name,
        )
        self.client.force_login(self.medic_a)

        for route_name, field_name, post_data in (
            ('mainapp:results', 'lab_test_results', {'results': '   '}),
            ('mainapp:prescribe', 'drug_prescription', {'drugs': '   '}),
        ):
            with self.subTest(route=route_name):
                response = self.client.post(reverse(route_name, args=[treatment.pk]), post_data)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, 'before saving')
                treatment.refresh_from_db()
                self.assertIsNone(getattr(treatment, field_name))
                self.assertEqual(response.context['patient'], treatment)

    # --- Report tracker, review status, insights, PWA ---

    def submit_report(self, reporter, hospital, symptoms='Cough'):
        report = Disease.objects.create(symptoms=symptoms, reported_to_hospital=hospital, reported_to=hospital.hospital_name)
        report.reporter.add(reporter)
        return report

    def test_my_reports_lists_only_the_members_own_submissions(self):
        other = self.create_user('other-member', 'Community Member')
        CommunityMember.objects.create(user=other)
        mine = self.submit_report(self.member, self.hospital_a, 'My fever')
        self.submit_report(other, self.hospital_a, 'Someone else')
        self.client.force_login(self.member)
        response = self.client.get(reverse('mainapp:my_reports'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['reports'], [mine])
        self.assertContains(response, 'My fever')
        self.assertNotContains(response, 'Someone else')

    def test_my_reports_requires_community_login(self):
        self.client.force_login(self.medic_a)
        response = self.client.get(reverse('mainapp:my_reports'))
        self.assertEqual(response.status_code, 302)

    def test_medic_can_update_status_only_for_their_hospital(self):
        own = self.submit_report(self.member, self.hospital_a)
        foreign = self.submit_report(self.member, self.hospital_b)
        self.client.force_login(self.medic_a)
        response = self.client.post(
            reverse('mainapp:update_report_status', args=[own.pk]),
            {'status': 'Reviewing', 'note': 'Please visit the clinic', 'next': 'https://evil.example/'},
        )
        self.assertRedirects(response, reverse('mainapp:diseases'), fetch_redirect_response=False)
        own.refresh_from_db()
        self.assertEqual((own.status, own.status_note), ('Reviewing', 'Please visit the clinic'))
        self.assertIsNotNone(own.status_updated_at)
        response = self.client.post(reverse('mainapp:update_report_status', args=[foreign.pk]), {'status': 'Resolved'})
        self.assertEqual(response.status_code, 404)
        foreign.refresh_from_db()
        self.assertEqual(foreign.status, 'Received')

    def test_status_update_rejects_unknown_status(self):
        own = self.submit_report(self.member, self.hospital_a)
        self.client.force_login(self.medic_a)
        self.client.post(reverse('mainapp:update_report_status', args=[own.pk]), {'status': 'Hacked'})
        own.refresh_from_db()
        self.assertEqual(own.status, 'Received')

    def test_insights_counts_only_own_hospital(self):
        self.submit_report(self.member, self.hospital_a)
        self.submit_report(self.member, self.hospital_b)
        self.client.force_login(self.medic_a)
        response = self.client.get(reverse('mainapp:insights'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['period_total'], 1)

    def test_manifest_and_service_worker_are_served(self):
        manifest = self.client.get(reverse('mainapp:manifest'))
        self.assertEqual(manifest.json()['short_name'], 'Geo Health')
        worker = self.client.get('/sw.js')
        self.assertEqual(worker['Content-Type'], 'application/javascript')
        self.assertEqual(worker['Service-Worker-Allowed'], '/')
        self.assertContains(worker, reverse('mainapp:offline'))


    # --- Ambulance dispatch + live tracking ---

    def ambulance_for(self, reporter, hospital, lat=-3.39, lng=38.55):
        item = Patient.objects.create(type_l='Ambulance', full_name='Tracked Patient', reported_to_hospital=hospital,
                                      reported_to=hospital.hospital_name, latitude=lat, longitude=lng)
        item.reporter.add(reporter)
        return item

    def test_medic_dispatch_sets_eta_and_member_sees_it(self):
        self.hospital_a.latitude, self.hospital_a.longitude = -3.40, 38.56
        self.hospital_a.save()
        item = self.ambulance_for(self.member, self.hospital_a)
        self.client.force_login(self.medic_a)
        self.client.post(reverse('mainapp:dispatch_ambulance', args=[item.pk]), {'action': 'dispatch', 'eta_minutes': '12'})
        item.refresh_from_db()
        self.assertEqual((item.dispatch_status, item.eta_minutes), ('Dispatched', 12))
        self.assertIsNotNone(item.dispatched_at)
        self.client.force_login(self.member)
        data = self.client.get(reverse('mainapp:ambulance_status', args=[item.pk])).json()
        self.assertEqual(data['status'], 'Dispatched')
        self.assertEqual(data['eta_minutes'], 12)
        self.assertEqual(data['hospital']['lat'], -3.40)
        page = self.client.get(reverse('mainapp:track_ambulance', args=[item.pk]))
        self.assertContains(page, 'data-tracker')

    def test_dispatch_rejects_bad_eta_and_other_hospitals(self):
        item = self.ambulance_for(self.member, self.hospital_a)
        self.client.force_login(self.medic_a)
        self.client.post(reverse('mainapp:dispatch_ambulance', args=[item.pk]), {'action': 'dispatch', 'eta_minutes': '0'})
        item.refresh_from_db()
        self.assertEqual(item.dispatch_status, 'Requested')
        self.client.force_login(self.medic_b)
        response = self.client.post(reverse('mainapp:dispatch_ambulance', args=[item.pk]), {'action': 'dispatch', 'eta_minutes': '5'})
        self.assertEqual(response.status_code, 404)

    def test_member_cannot_track_someone_elses_ambulance(self):
        other = self.create_user('other-tracker', 'Community Member')
        CommunityMember.objects.create(user=other)
        item = self.ambulance_for(other, self.hospital_a)
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(reverse('mainapp:track_ambulance', args=[item.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('mainapp:ambulance_status', args=[item.pk])).status_code, 404)

    def test_seed_demo_is_idempotent_and_only_touches_demo_rows(self):
        from django.core.management import call_command
        with override_settings(DEBUG=True):
            call_command('seed_demo', stdout=__import__('io').StringIO())
            call_command('seed_demo', stdout=__import__('io').StringIO())
        demo = Hospital.objects.filter(hospital_name__endswith='(Demo)')
        self.assertEqual(demo.count(), 2)
        self.assertEqual(Patient.objects.filter(reported_to_hospital__in=demo, type_l='Ambulance', treatpatient__isnull=True).count(), 5)
        self.assertEqual(Disease.objects.filter(reported_to_hospital__in=demo, patient__isnull=True).count(), 32)
        self.assertTrue(Hospital.objects.filter(pk=self.hospital_a.pk, hospital_name='Alpha Hospital').exists())
        self.assertTrue(User.objects.get(email='demo.member@demo.geohealth.test').check_password('GeoHealthDemo#2026'))

    # --- Crew GPS + road routing ---

    def dispatched_ambulance(self):
        self.hospital_a.latitude, self.hospital_a.longitude = -3.40, 38.56
        self.hospital_a.save()
        item = self.ambulance_for(self.member, self.hospital_a)
        item.dispatch_status, item.eta_minutes = 'Dispatched', 10
        from django.utils import timezone as tz
        item.dispatched_at = tz.now()
        item.save()
        return item

    def post_fix(self, item, **body):
        import json as _json
        return self.client.post(reverse('mainapp:post_location', args=[item.pk]), _json.dumps(body), content_type='application/json')

    def test_crew_gps_fix_is_stored_and_shown_live(self):
        item = self.dispatched_ambulance()
        self.client.force_login(self.medic_a)
        self.assertEqual(self.post_fix(item, lat=-3.401, lng=38.555, accuracy=9, heading=120, speed=11).json()['ok'], True)
        item.refresh_from_db()
        self.assertEqual(item.driver, self.medic_a)
        self.client.force_login(self.member)
        live = self.client.get(reverse('mainapp:ambulance_status', args=[item.pk])).json()['live']
        self.assertTrue(live['fresh'])
        self.assertAlmostEqual(live['lat'], -3.401)

    def test_gps_fix_validation_scoping_and_rate_limit(self):
        item = self.dispatched_ambulance()
        self.client.force_login(self.medic_a)
        self.assertEqual(self.post_fix(item, lat=200, lng=38.5).status_code, 400)
        self.post_fix(item, lat=-3.401, lng=38.555)
        self.assertEqual(self.post_fix(item, lat=-3.402, lng=38.556).json().get('skipped'), 'rate-limited')
        self.client.force_login(self.medic_b)
        self.assertEqual(self.post_fix(item, lat=-3.401, lng=38.555).status_code, 404)
        self.client.force_login(self.member)
        self.assertEqual(self.post_fix(item, lat=-3.401, lng=38.555).status_code, 302)

    def test_stale_gps_is_not_live(self):
        from datetime import timedelta
        from django.utils import timezone as tz
        from geo_health_app.models import AmbulanceLocation
        item = self.dispatched_ambulance()
        AmbulanceLocation.objects.create(request=item, latitude=-3.4, longitude=38.55, recorded_at=tz.now() - timedelta(minutes=5))
        self.client.force_login(self.member)
        live = self.client.get(reverse('mainapp:ambulance_status', args=[item.pk])).json()['live']
        self.assertFalse(live['fresh'])

    def test_route_endpoint_uses_road_routing_and_gps_origin(self):
        item = self.dispatched_ambulance()
        fake = {'coordinates': [[-3.40, 38.56], [-3.39, 38.55]], 'distance_m': 1500.0, 'duration_s': 180.0, 'source': 'osrm'}
        self.client.force_login(self.medic_a)
        self.post_fix(item, lat=-3.395, lng=38.557)
        self.client.force_login(self.member)
        with patch('geo_health_app.views.road_route', return_value=fake) as mocked:
            data = self.client.get(reverse('mainapp:ambulance_route', args=[item.pk])).json()
        self.assertEqual(data['origin'], 'gps')
        self.assertEqual(data['full']['distance_m'], 1500.0)
        self.assertEqual(mocked.call_count, 2)
        other = self.create_user('route-snoop', 'Community Member')
        CommunityMember.objects.create(user=other)
        self.client.force_login(other)
        self.assertEqual(self.client.get(reverse('mainapp:ambulance_route', args=[item.pk])).status_code, 404)

    def test_route_falls_back_when_routing_fails(self):
        item = self.dispatched_ambulance()
        self.client.force_login(self.member)
        with patch('geo_health_app.views.road_route', return_value=None):
            data = self.client.get(reverse('mainapp:ambulance_route', args=[item.pk])).json()
        self.assertIsNone(data['full'])
        self.assertEqual(data['origin'], 'hospital')

    def test_driver_mode_requires_dispatch_and_own_hospital(self):
        item = self.ambulance_for(self.member, self.hospital_a)
        self.client.force_login(self.medic_a)
        self.assertEqual(self.client.get(reverse('mainapp:driver_mode', args=[item.pk])).status_code, 302)
        item = self.dispatched_ambulance()
        self.assertContains(self.client.get(reverse('mainapp:driver_mode', args=[item.pk])), 'data-driver')
        self.client.force_login(self.medic_b)
        self.assertEqual(self.client.get(reverse('mainapp:driver_mode', args=[item.pk])).status_code, 404)

@override_settings(EMAIL_BACKEND=EMAIL_BACKEND)
class ClinicalFormTests(TestCase):
    def test_geolocation_fields_expose_javascript_hooks(self):
        for form_class in (ReportDiseaseForm, OrderAmbulanceForm):
            with self.subTest(form=form_class.__name__):
                form = form_class()
                self.assertEqual(form.fields['latitude'].widget.attrs['data-latitude'], '')
                self.assertEqual(form.fields['longitude'].widget.attrs['data-longitude'], '')
                self.assertTrue(form.fields['latitude'].widget.attrs['readonly'])
                self.assertTrue(form.fields['longitude'].widget.attrs['readonly'])

    def test_treatment_form_accepts_sensible_vitals(self):
        form = TreatPatientForm(data={
            'full_name': 'Valid Patient',
            'ip_op_number': '6001',
            'age': '30',
            'height': '175',
            'bp_reading': '120',
            'glucose_level': '90',
            'weight_reading': '70',
            'temperature_reading': '37',
            'symptoms': 'None',
            'prescribe_lab_test': 'None',
            'treatment_status': 'In Progress',
        })
        self.assertTrue(form.is_valid(), form.errors)

    def test_treatment_form_rejects_out_of_range_clinical_values(self):
        valid_data = {
            'full_name': 'Invalid Vitals Patient',
            'ip_op_number': '6002',
            'age': '30',
            'height': '175',
            'bp_reading': '120',
            'glucose_level': '90',
            'weight_reading': '70',
            'temperature_reading': '37',
            'symptoms': 'None',
            'prescribe_lab_test': 'None',
            'treatment_status': 'Not Treated',
        }
        for field, value in (
            ('ip_op_number', '0'),
            ('age', '121'),
            ('height', '10'),
            ('bp_reading', '500'),
            ('glucose_level', '-1'),
            ('weight_reading', '0'),
            ('temperature_reading', '60'),
        ):
            with self.subTest(field=field):
                data = dict(valid_data, **{field: value})
                form = TreatPatientForm(data=data)
                self.assertFalse(form.is_valid())
                self.assertIn(field, form.errors)

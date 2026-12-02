import json
from datetime import timedelta
from math import isfinite

from django.contrib import messages
from django.db import IntegrityError, transaction
from django.db.models import Count
from django.conf import settings
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.templatetags.static import static
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.decorators import method_decorator
from django.views.decorators.http import require_http_methods
from django.views.generic import CreateView, ListView

from accounts.decorators import community_member_required, medical_personell_required
from accounts.models import Hospital, MedicalPersonel
from geo_health_app.forms import OrderAmbulanceForm, ReportDiseaseForm, TreatPatientForm
from geo_health_app.models import AmbulanceLocation, Disease, Patient, TreatPatient
from geo_health_app.routing import road_route


def home(request):
    return render(request, 'public/home.html', {'hospital_count': Hospital.objects.count()})


@community_member_required
def my_reports(request):
    """Every symptom report and ambulance request the signed-in member sent."""
    submissions = (
        Disease.objects.filter(reporter=request.user, patient__treatpatient__isnull=True)
        .select_related('reported_to_hospital', 'patient')
        .order_by('-reported_at')
        .distinct()
    )
    all_items = list(submissions)
    kind = request.GET.get('type', '')
    status = request.GET.get('status', '')
    items = [
        item for item in all_items
        if (kind != 'ambulance' or item.is_ambulance)
        and (kind != 'symptom' or not item.is_ambulance)
        and (not status or item.status == status)
    ]
    context = {
        'reports': items,
        'total': len(all_items),
        'open_count': sum(1 for i in all_items if i.status != Disease.STATUS_RESOLVED),
        'ambulance_count': sum(1 for i in all_items if i.is_ambulance),
        'kind': kind,
        'status': status,
        'status_choices': Disease.status_choices,
    }
    return render(request, 'public/my_reports.html', context)


@medical_personell_required
@require_http_methods(['POST'])
def update_report_status(request, id):
    hospital = _medic_hospital(request.user)
    submission = get_object_or_404(
        Disease.objects.filter(reported_to_hospital=hospital, patient__treatpatient__isnull=True),
        pk=id,
    )
    status = request.POST.get('status', '')
    if status not in dict(Disease.status_choices):
        messages.error(request, 'Choose a valid status.')
    else:
        submission.status = status
        submission.status_note = request.POST.get('note', '').strip()[:280]
        submission.status_updated_at = timezone.now()
        submission.save(update_fields=['status', 'status_note', 'status_updated_at'])
        messages.success(request, 'Status updated. The reporter can now see it in My reports.')
    next_url = request.POST.get('next', '')
    if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        next_url = reverse('mainapp:diseases')
    return redirect(next_url)


@medical_personell_required
def insights(request):
    hospital = _medic_hospital(request.user)
    days = 14
    today = timezone.localdate()
    start = today - timedelta(days=days - 1)
    submissions = list(
        Disease.objects.filter(reported_to_hospital=hospital, patient__treatpatient__isnull=True)
        .select_related('patient')
        if hospital is not None else Disease.objects.none()
    )
    recent = [s for s in submissions if timezone.localdate(s.reported_at) >= start]
    series = []
    for offset in range(days):
        day = start + timedelta(days=offset)
        on_day = [s for s in recent if timezone.localdate(s.reported_at) == day]
        ambulance = sum(1 for s in on_day if s.is_ambulance)
        series.append({'day': day, 'symptom': len(on_day) - ambulance, 'ambulance': ambulance, 'total': len(on_day)})
    peak = max([d['total'] for d in series] + [1])
    for d in series:
        d['symptom_pct'] = round(d['symptom'] / peak * 100)
        d['ambulance_pct'] = round(d['ambulance'] / peak * 100)

    treatments = hospital_scoped_treatments(request.user)
    status_counts = {label: 0 for label, _ in TreatPatient.treament_status_choices}
    for row in treatments.values('treatment_status').annotate(n=Count('id')):
        status_counts[row['treatment_status']] = row['n']
    treated_total = sum(status_counts.values())
    colours = {'Treated': '#0fa3a8', 'In Progress': '#ff808a', 'Not Treated': '#82ece4'}
    donut, cursor = [], 0.0
    for label, count in status_counts.items():
        share = (count / treated_total * 100) if treated_total else 0
        donut.append({'label': label, 'count': count, 'colour': colours.get(label, '#9cc0bd'), 'start': cursor, 'end': cursor + share})
        cursor += share
    gradient = (
        ', '.join(f"{d['colour']} {d['start']:.2f}% {d['end']:.2f}%" for d in donut)
        if treated_total else 'var(--line) 0 100%'
    )

    review_counts = {key: 0 for key, _ in Disease.status_choices}
    for s in submissions:
        review_counts[s.status] = review_counts.get(s.status, 0) + 1

    points = [
        {'lat': s.latitude, 'lng': s.longitude, 'ambulance': s.is_ambulance}
        for s in submissions
        if s.latitude is not None and s.longitude is not None
        and -90 <= s.latitude <= 90 and -180 <= s.longitude <= 180
    ]
    hospital_point = None
    if hospital is not None and hospital.latitude is not None and hospital.longitude is not None:
        hospital_point = {'lat': hospital.latitude, 'lng': hospital.longitude, 'name': hospital.hospital_name}
    context = {
        'nav': 'insights',
        'hospital': hospital,
        'series': series,
        'bar_count': days,
        'period_total': len(recent),
        'period_ambulance': sum(d['ambulance'] for d in series),
        'donut': donut,
        'donut_gradient': gradient,
        'treated_total': treated_total,
        'treated_pct': round(status_counts.get('Treated', 0) / treated_total * 100) if treated_total else 0,
        'review_counts': review_counts,
        'open_reviews': review_counts.get(Disease.STATUS_RECEIVED, 0) + review_counts.get(Disease.STATUS_REVIEWING, 0),
        'points': points,
        'hospital_point': hospital_point,
    }
    return render(request, 'clinical/insights.html', context)


def manifest(request):
    icons = [
        {'src': static(f'images/teal-ocean/{name}'), 'sizes': size, 'type': 'image/png', 'purpose': 'any'}
        for name, size in (('geo-health-icon-192.png', '192x192'), ('geo-health-icon-512.png', '512x512'))
    ]
    data = {
        'name': 'Geo Health Locator',
        'short_name': 'Geo Health',
        'description': 'Find participating hospitals and share health concerns in Taita Taveta County.',
        'start_url': '/',
        'scope': '/',
        'display': 'standalone',
        'background_color': '#f3faf9',
        'theme_color': '#062c30',
        'icons': icons,
        'shortcuts': [
            {'name': 'Find a hospital', 'url': reverse('mainapp:hospital_list')},
            {'name': 'My reports', 'url': reverse('mainapp:my_reports')},
        ],
    }
    return JsonResponse(data, content_type='application/manifest+json')


def service_worker(request):
    response = render(request, 'public/sw.js', {
        'offline_url': reverse('mainapp:offline'),
        'precache': [
            reverse('mainapp:offline'),
            static('css/geo-health.css'),
            static('js/geo-health.js'),
            static('images/teal-ocean/geo-health-offline.svg'),
            static('images/teal-ocean/geo-health-icon.svg'),
        ],
    }, content_type='application/javascript')
    response['Service-Worker-Allowed'] = '/'
    response['Cache-Control'] = 'no-cache'
    return response


def offline(request):
    return render(request, 'public/offline.html')


def _medic_hospital(user):
    medic = MedicalPersonel.objects.select_related('hospital').filter(user=user).first()
    return medic.hospital if medic is not None else None


def hospital_scoped_treatments(user):
    hospital = _medic_hospital(user)
    if hospital is None:
        return TreatPatient.objects.none()

    return TreatPatient.objects.select_related('hospital').filter(hospital=hospital)


def _has_valid_coordinates(hospital):
    latitude = hospital['latitude']
    longitude = hospital['longitude']
    return (
        isinstance(latitude, (int, float))
        and isinstance(longitude, (int, float))
        and isfinite(latitude)
        and isfinite(longitude)
        and -90 <= latitude <= 90
        and -180 <= longitude <= 180
    )


@method_decorator(community_member_required, name='dispatch')
class ReportDiseaseView(CreateView):
    model = Disease
    form_class = ReportDiseaseForm
    template_name = 'public/report_symptoms.html'

    def dispatch(self, request, *args, **kwargs):
        self.hospital = get_object_or_404(Hospital, pk=kwargs['id'])
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['hospital'] = self.hospital
        return context

    def form_valid(self, form):
        disease = form.save(commit=False)
        disease.reported_to = self.hospital.hospital_name
        disease.reported_to_hospital = self.hospital
        disease.save()
        disease.reporter.add(self.request.user)
        messages.success(self.request, f'Your symptom report was shared with {self.hospital.hospital_name}.')
        return redirect('mainapp:hospital_list')


class HospitalListView(ListView):
    model = Hospital
    template_name = 'public/hospitals.html'
    context_object_name = 'hospitals'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['hospitals'] = list(
            self.get_queryset().values('id', 'hospital_name', 'latitude', 'longitude')
        )
        context['has_mappable_hospitals'] = any(
            _has_valid_coordinates(hospital)
            for hospital in context['hospitals']
        )
        return context


@method_decorator(community_member_required, name='dispatch')
class OrderAmbulanceView(CreateView):
    model = Patient
    form_class = OrderAmbulanceForm
    template_name = 'public/ambulance_request.html'

    def dispatch(self, request, *args, **kwargs):
        self.hospital = get_object_or_404(Hospital, pk=kwargs['id'])
        return super().dispatch(request, *args, **kwargs)

    def get_initial(self):
        initial = super().get_initial()
        initial['type_l'] = 'Ambulance'
        return initial

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['hospital'] = self.hospital
        return context

    def form_valid(self, form):
        patient = form.save(commit=False)
        patient.type_l = 'Ambulance'
        patient.reported_to = self.hospital.hospital_name
        patient.reported_to_hospital = self.hospital
        patient.save()
        patient.reporter.add(self.request.user)
        messages.success(
            self.request,
            f'Your request was recorded for {self.hospital.hospital_name}. '
            'This is not confirmation that an ambulance has been dispatched. '
            'Follow it below; the map goes live when the hospital confirms dispatch.',
        )
        return redirect('mainapp:track_ambulance', id=patient.pk)


@medical_personell_required
def hospital_dash(request):
    hospital = _medic_hospital(request.user)
    if hospital is None:
        doctors = MedicalPersonel.objects.none()
        diseases = Disease.objects.none()
        ambu = Patient.objects.none()
    else:
        doctors = MedicalPersonel.objects.filter(hospital=hospital)
        diseases = Disease.objects.filter(
            patient__isnull=True,
            reported_to_hospital=hospital,
        )
        ambu = Patient.objects.filter(
            treatpatient__isnull=True,
            reported_to_hospital=hospital,
            type_l='Ambulance',
        )
    patients = hospital_scoped_treatments(request.user).order_by('-reported_at')

    context = {
        'nav': 'dash',
        'doctors': doctors,
        'ambu': ambu,
        'patients': patients,
        'recent_patients': patients[:8],
        'patient_count': patients.count(),
        'ambulance_count': ambu.count(),
        'dis': diseases.count(),
    }
    return render(request, 'clinical/dashboard.html', context)


@medical_personell_required
def lab_test(request):
    tests = hospital_scoped_treatments(request.user).filter(
        lab_test_results__isnull=True,
        prescribe_lab_test__isnull=False,
    ).exclude(prescribe_lab_test='').order_by('-reported_at')
    context = {
        'nav': 'Lab',
        'tests': tests,
    }
    return render(request, 'clinical/labs.html', context)


@medical_personell_required
def tests(request):
    tests = hospital_scoped_treatments(request.user).filter(
        lab_test_results__isnull=False,
    ).order_by('-reported_at')
    context = {
        'nav': 'test',
        'tests': tests,
        'doc': 'doc',
    }
    return render(request, 'clinical/labs.html', context)


@medical_personell_required
@require_http_methods(['GET', 'POST'])
def result(request, id):
    patient = get_object_or_404(hospital_scoped_treatments(request.user), pk=id)
    if request.method == 'POST':
        lab_result = request.POST.get('results', '').strip()
        if not lab_result:
            messages.error(request, 'Enter a laboratory result before saving.')
        else:
            patient.lab_test_results = lab_result
            patient.save(update_fields=['lab_test_results'])
            messages.success(request, 'Laboratory result saved.')
            return redirect('mainapp:lists')
    return render(request, 'clinical/result_form.html', {
        'action': 'lab',
        'id': patient.pk,
        'patient': patient,
        'nav': 'test',
    })


@medical_personell_required
@require_http_methods(['GET', 'POST'])
def result_D(request, id):
    patient = get_object_or_404(hospital_scoped_treatments(request.user), pk=id)
    if request.method == 'POST':
        prescription = request.POST.get('drugs', '').strip()
        if not prescription:
            messages.error(request, 'Enter a prescription before saving.')
        else:
            patient.drug_prescription = prescription
            patient.save(update_fields=['drug_prescription'])
            messages.success(request, 'Prescription saved.')
            return redirect('mainapp:lists')
    return render(request, 'clinical/result_form.html', {
        'action': 'drug',
        'id': patient.pk,
        'patient': patient,
        'nav': 'test',
    })


@medical_personell_required
def reported_diseases(request):
    hospital = _medic_hospital(request.user)
    diseases = (
        Disease.objects.filter(
            patient__isnull=True,
            reported_to_hospital=hospital,
        ).order_by('-reported_at')
        if hospital is not None
        else Disease.objects.none()
    )
    context = {
        'diseases': diseases,
        'nav': 'report',
    }
    return render(request, 'clinical/reports.html', context)


@medical_personell_required
def ambulances(request):
    hospital = _medic_hospital(request.user)
    diseases = (
        Patient.objects.filter(
            treatpatient__isnull=True,
            reported_to_hospital=hospital,
            type_l='Ambulance',
        ).order_by('-reported_at')
        if hospital is not None
        else Patient.objects.none()
    )
    context = {
        'diseases': diseases,
        'nav': 'ambu',
    }
    return render(request, 'clinical/reports.html', context)


@method_decorator(medical_personell_required, name='dispatch')
class TreatPatientView(CreateView):
    model = TreatPatient
    form_class = TreatPatientForm
    template_name = 'clinical/treat_patient.html'

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['hospital'] = _medic_hospital(self.request.user)
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['nav'] = 'treat_p'
        context['hospital'] = _medic_hospital(self.request.user)
        return context

    def form_valid(self, form):
        hospital = _medic_hospital(self.request.user)
        if hospital is None:
            form.add_error(
                None,
                'Your medical personnel account is not assigned to a hospital.',
            )
            return self.form_invalid(form)

        treatment = form.save(commit=False)
        treatment.hospital = hospital
        treatment.reported_to = hospital.hospital_name
        try:
            with transaction.atomic():
                treatment.save()
                treatment.reporter.add(self.request.user)
        except IntegrityError as error:
            if 'ip_op_number' not in str(error) and 'unique_hospital_ip_op_number' not in str(error):
                raise
            form.add_error(
                'ip_op_number',
                'This OP / IP number is already used at your hospital.',
            )
            return self.form_invalid(form)
        messages.success(self.request, 'Patient record saved.')
        return redirect('mainapp:dashboard')


# ---------------------------------------------------------------------------
# Ambulance dispatch + live tracking
# ---------------------------------------------------------------------------

def _hospital_ambulances(user):
    hospital = _medic_hospital(user)
    if hospital is None:
        return Patient.objects.none()
    return Patient.objects.filter(reported_to_hospital=hospital, type_l='Ambulance', treatpatient__isnull=True)


@medical_personell_required
@require_http_methods(['POST'])
def dispatch_ambulance(request, id):
    request_obj = get_object_or_404(_hospital_ambulances(request.user), pk=id)
    action = request.POST.get('action', '')
    now = timezone.now()
    if action == 'dispatch':
        try:
            eta = int(request.POST.get('eta_minutes', ''))
        except ValueError:
            eta = 0
        if not 1 <= eta <= 240:
            messages.error(request, 'Enter an ETA between 1 and 240 minutes.')
            return redirect('mainapp:ambulances-lists')
        request_obj.dispatch_status = Patient.DISPATCH_DISPATCHED
        request_obj.dispatched_at = now
        request_obj.eta_minutes = eta
        request_obj.arrived_at = None
        request_obj.status = Disease.STATUS_REVIEWING
        request_obj.status_note = request_obj.status_note or f'Ambulance dispatched, estimated arrival in {eta} minutes.'
        messages.success(request, f'Ambulance marked as dispatched. The requester now sees a live ETA of {eta} minutes.')
    elif action == 'arrived':
        request_obj.dispatch_status = Patient.DISPATCH_ARRIVED
        request_obj.arrived_at = now
        request_obj.status = Disease.STATUS_RESOLVED
        messages.success(request, 'Ambulance marked as arrived.')
    elif action == 'cancel':
        request_obj.dispatch_status = Patient.DISPATCH_CANCELLED
        request_obj.status = Disease.STATUS_RESOLVED
        messages.success(request, 'Ambulance request closed without dispatch.')
    else:
        messages.error(request, 'Unknown dispatch action.')
        return redirect('mainapp:ambulances-lists')
    request_obj.status_updated_at = now
    request_obj.save(update_fields=['dispatch_status', 'dispatched_at', 'eta_minutes', 'arrived_at', 'status', 'status_note', 'status_updated_at'])
    return redirect('mainapp:ambulances-lists')


def _member_ambulance(user, id):
    return get_object_or_404(
        Patient.objects.select_related('reported_to_hospital').filter(reporter=user, type_l='Ambulance', treatpatient__isnull=True),
        pk=id,
    )


def _live_fix(item):
    """The crew's latest GPS fix, or None. Includes its age so the UI can mark it stale."""
    fix = item.latest_fix()
    if fix is None:
        return None
    age = (timezone.now() - fix.recorded_at).total_seconds()
    return {
        'lat': fix.latitude, 'lng': fix.longitude, 'heading': fix.heading, 'speed_mps': fix.speed_mps,
        'accuracy_m': fix.accuracy_m, 'recorded_at': fix.recorded_at.isoformat(), 'age_s': round(age),
        'fresh': age <= settings.AMBULANCE_GPS_STALE_SECONDS and item.dispatch_status == Patient.DISPATCH_DISPATCHED,
    }


def _tracking_payload(item):
    hospital = item.reported_to_hospital
    def point(lat, lng):
        if lat is None or lng is None or not (-90 <= lat <= 90 and -180 <= lng <= 180):
            return None
        return {'lat': lat, 'lng': lng}
    return {
        'id': item.pk,
        'status': item.dispatch_status,
        'status_label': item.get_dispatch_status_display(),
        'requested_at': item.reported_at.isoformat(),
        'dispatched_at': item.dispatched_at.isoformat() if item.dispatched_at else None,
        'arrived_at': item.arrived_at.isoformat() if item.arrived_at else None,
        'eta_minutes': item.eta_minutes,
        'server_now': timezone.now().isoformat(),
        'note': item.status_note,
        'hospital': {'name': hospital.hospital_name if hospital else item.reported_to, **(point(hospital.latitude, hospital.longitude) or {})} if hospital else None,
        'pickup': point(item.latitude, item.longitude),
        'live': _live_fix(item),
    }


@community_member_required
def track_ambulance(request, id):
    item = _member_ambulance(request.user, id)
    return render(request, 'public/track_ambulance.html', {'item': item, 'payload': _tracking_payload(item)})


@community_member_required
def ambulance_status(request, id):
    response = JsonResponse(_tracking_payload(_member_ambulance(request.user, id)))
    response['Cache-Control'] = 'no-store'
    return response



# ---------------------------------------------------------------------------
# Road routes + crew GPS (driver mode)
# ---------------------------------------------------------------------------

def _ambulance_for_viewer(user, id):
    """The requester may view their own request; medics may view their hospital's."""
    if not user.is_authenticated:
        raise Http404
    base = Patient.objects.select_related('reported_to_hospital').filter(type_l='Ambulance', treatpatient__isnull=True)
    item = base.filter(pk=id, reporter=user).first()
    if item is None and user.role == 'Medical Personel':
        item = _hospital_ambulances(user).select_related('reported_to_hospital').filter(pk=id).first()
    if item is None:
        raise Http404
    return item


def ambulance_route(request, id):
    """Road route to the pickup: from the crew's live GPS when fresh, otherwise from the hospital."""
    item = _ambulance_for_viewer(request.user, id)
    payload = _tracking_payload(item)
    pickup, hospital, live = payload['pickup'], payload['hospital'], payload['live']
    if not pickup:
        return JsonResponse({'route': None, 'reason': 'no-pickup'})
    full = road_route(hospital, pickup) if hospital and 'lat' in hospital else None
    remaining = road_route(live, pickup) if live and live['fresh'] else None
    response = JsonResponse({
        'full': full,                    # hospital -> pickup, for drawing the planned road
        'remaining': remaining,          # crew position -> pickup, for live ETA
        'origin': 'gps' if remaining else 'hospital',
        'provider': 'OSRM' if (full or remaining) else None,
    })
    response['Cache-Control'] = 'no-store'
    return response


@medical_personell_required
def driver_mode(request, id):
    item = get_object_or_404(_hospital_ambulances(request.user).select_related('reported_to_hospital'), pk=id)
    if item.dispatch_status != Patient.DISPATCH_DISPATCHED:
        messages.error(request, 'Driver mode is available once the ambulance is dispatched.')
        return redirect('mainapp:ambulances-lists')
    return render(request, 'clinical/driver_mode.html', {'item': item, 'payload': _tracking_payload(item), 'nav': 'ambu'})


@medical_personell_required
@require_http_methods(['POST'])
def post_location(request, id):
    item = get_object_or_404(_hospital_ambulances(request.user), pk=id)
    if item.dispatch_status != Patient.DISPATCH_DISPATCHED:
        return JsonResponse({'ok': False, 'error': 'not-dispatched'}, status=409)
    try:
        body = json.loads(request.body or b'{}')
        lat, lng = float(body['lat']), float(body['lng'])
        if not (-90 <= lat <= 90 and -180 <= lng <= 180) or not (isfinite(lat) and isfinite(lng)):
            raise ValueError
        def opt(name, lo, hi):
            value = body.get(name)
            if value is None:
                return None
            value = float(value)
            return value if isfinite(value) and lo <= value <= hi else None
        accuracy, heading, speed = opt('accuracy', 0, 100000), opt('heading', 0, 360), opt('speed', 0, 120)
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        return JsonResponse({'ok': False, 'error': 'invalid-fix'}, status=400)
    last = item.latest_fix()
    now = timezone.now()
    if last and (now - last.recorded_at).total_seconds() < 2:
        return JsonResponse({'ok': True, 'skipped': 'rate-limited'})
    AmbulanceLocation.objects.create(request=item, latitude=lat, longitude=lng, accuracy_m=accuracy,
                                     heading=heading, speed_mps=speed, recorded_at=now, shared_by=request.user)
    if item.driver_id != request.user.pk:
        Patient.objects.filter(pk=item.pk).update(driver=request.user)
    return JsonResponse({'ok': True})

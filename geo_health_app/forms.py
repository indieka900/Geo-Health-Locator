from django import forms

from accounts.forms import AccessibleFormMixin
from geo_health_app.models import Disease, Patient, TreatPatient


class ReportDiseaseForm(AccessibleFormMixin, forms.ModelForm):
    latitude = forms.FloatField(
        label='Latitude', required=False, min_value=-90, max_value=90,
    )
    longitude = forms.FloatField(
        label='Longitude', required=False, min_value=-180, max_value=180,
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['latitude'].widget.attrs.update({'readonly': True, 'id': 'latitude', 'data-latitude': ''})
        self.fields['longitude'].widget.attrs.update({'readonly': True, 'id': 'longitude', 'data-longitude': ''})

        for field in self.fields:
            self.fields[field].widget.attrs.update({'class': 'form-control'})

    class Meta:
        model = Disease
        fields = ("symptoms", "latitude", "longitude")


class OrderAmbulanceForm(AccessibleFormMixin, forms.ModelForm):
    age = forms.IntegerField(
        label='Age', required=False, min_value=0, max_value=120,
        help_text='Patient age in years.',
    )
    latitude = forms.FloatField(
        label='Latitude', required=False, min_value=-90, max_value=90,
    )
    longitude = forms.FloatField(
        label='Longitude', required=False, min_value=-180, max_value=180,
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['latitude'].widget.attrs.update({'readonly': True, 'id': 'latitude', 'data-latitude': ''})
        self.fields['longitude'].widget.attrs.update({'readonly': True, 'id': 'longitude', 'data-longitude': ''})
        self.fields['type_l'].widget = forms.HiddenInput()
        for field in self.fields:
            self.fields[field].widget.attrs.update({'class': 'form-control pl-2'})

    class Meta:
        model = Patient
        exclude = ["reporter", "reported_to", "reported_to_hospital", "status", "status_note", "status_updated_at",
                   "dispatch_status", "dispatched_at", "eta_minutes", "arrived_at"]


class TreatPatientForm(AccessibleFormMixin, forms.ModelForm):
    ip_op_number = forms.IntegerField(
        label='OP / IP Number', min_value=1,
        help_text='Enter the patient outpatient or inpatient number.',
    )
    age = forms.IntegerField(
        label='Age', required=False, min_value=0, max_value=120,
        help_text='Patient age in years.',
    )
    height = forms.FloatField(
        label='Height (cm)', min_value=20, max_value=300,
    )
    bp_reading = forms.FloatField(
        label='Systolic blood pressure (mmHg)', min_value=30, max_value=400,
    )
    glucose_level = forms.FloatField(
        label='Blood glucose (mg/dL)', min_value=10, max_value=1000,
    )
    weight_reading = forms.FloatField(
        label='Weight (kg)', min_value=0.5, max_value=500,
    )
    temperature_reading = forms.FloatField(
        label='Temperature (°C)', min_value=20, max_value=50,
    )

    def __init__(self, *args, hospital=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.hospital = hospital
        if hospital is not None:
            self.instance.hospital = hospital
        for field in self.fields:
            self.fields[field].widget.attrs.update({"class": 'form-control'})

    def clean_ip_op_number(self):
        ip_op_number = self.cleaned_data['ip_op_number']
        if self.hospital is not None:
            matching_numbers = TreatPatient.objects.filter(
                hospital=self.hospital,
                ip_op_number=ip_op_number,
            )
            if self.instance.pk is not None:
                matching_numbers = matching_numbers.exclude(pk=self.instance.pk)
            if matching_numbers.exists():
                raise forms.ValidationError(
                    'This OP / IP number is already used at your hospital.',
                )
        return ip_op_number

    class Meta:
        model = TreatPatient
        fields = (
            "full_name", "ip_op_number", "age", "height",
            "bp_reading", "glucose_level", "weight_reading",
            "temperature_reading", "symptoms", "prescribe_lab_test",
            "treatment_status",
        )

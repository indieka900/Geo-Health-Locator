import uuid

from django import forms
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction

from .models import User, MedicalPersonel, Hospital


class AccessibleFormMixin:
    def full_clean(self):
        super().full_clean()
        for name, field in self.fields.items():
            field_id = self[name].id_for_label
            described_by = []
            if field.help_text:
                described_by.append(f'{field_id}_help')
            if name in self.errors:
                described_by.append(f'{field_id}_error')
                field.widget.attrs['aria-invalid'] = 'true'
            else:
                field.widget.attrs.pop('aria-invalid', None)
            if described_by:
                field.widget.attrs['aria-describedby'] = ' '.join(described_by)
            else:
                field.widget.attrs.pop('aria-describedby', None)


class UserSignUpForm(AccessibleFormMixin, forms.ModelForm):
    email = forms.EmailField(max_length=156, required=True)
    phone = forms.CharField(max_length=20, required=True)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields:
            self.fields[field].widget.attrs.update({'class': 'form-control'})
    class Meta:
        model = User
        fields = ("username", "first_name", "middle_name", "last_name", "identification",
                  "gender", "phone", "email", "county", "sub_county", "ward", "location",
                  "sub_location", "village")

    password1 = forms.CharField(
        label="Password",
        widget=forms.PasswordInput,
        help_text="Use a strong password with at least 8 characters.",
    )
    password2 = forms.CharField(
        label="Password Confirmation",
        widget=forms.PasswordInput,
        help_text="Enter the same password again.",
    )

    

    

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError('We could not create an account with those details.')
        return email

    def clean_password2(self):
        password1 = self.cleaned_data.get('password1')
        password2 = self.cleaned_data.get('password2')

        if password1 and password2 and password1 != password2:
            raise forms.ValidationError("Passwords don't match!")

        return password2

    def _post_clean(self):
        super()._post_clean()
        password = self.cleaned_data.get('password2')
        if password:
            try:
                validate_password(password, self.instance)
            except ValidationError as error:
                self.add_error('password2', error)

    def save(self, commit=True):
        user = super().save(commit=False)
        user.is_active = False
        user.activation_nonce = uuid.uuid4().hex
        user.set_password(self.cleaned_data["password1"])
        if commit:
            user.save()

        return user

class MedicalPersonnelSignUpForm(UserSignUpForm):
    kmdb_number = forms.CharField(
        label="KMDB Number",
        max_length=100,
        required=True,
        help_text="Enter your medical personnel registration number.",
        widget=forms.TextInput(attrs={'placeholder': 'Enter KMDB Number', 'class': 'form-control'}),
    )

    hospital = forms.ModelChoiceField(
        label="Hospital",
        queryset=Hospital.objects.all(),
        required=True,
        help_text="Select the hospital where you practise.",
        widget=forms.Select(attrs={'class': 'form-control'}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields:
            self.fields[field].widget.attrs.update({'class': 'form-control'})

    def clean_kmdb_number(self):
        kmdb_number = self.cleaned_data['kmdb_number'].strip()
        if MedicalPersonel.objects.filter(kmdb_number__iexact=kmdb_number).exists():
            raise forms.ValidationError('We could not create an account with those details.')
        return kmdb_number

    class Meta:
        model = User
        fields = ("username", "first_name", "middle_name", "last_name", "identification",
                  "gender", "phone", "email", "county", "sub_county", "ward", "location",
                  "sub_location", "village")

    def save(self, commit=True):
        user = super().save(commit=False)
        user.role = "Medical Personel"
        user.is_active = False
        user.set_password(self.cleaned_data["password1"])

        medical_personnel = MedicalPersonel(
            user=user,
            kmdb_number=self.cleaned_data["kmdb_number"],
            hospital=self.cleaned_data["hospital"],
        )
        if commit:
            with transaction.atomic():
                user.save()
                medical_personnel.save()

        return user


from django.contrib.auth import REDIRECT_FIELD_NAME
from django.contrib.auth.decorators import user_passes_test

from accounts.models import CommunityMember, MedicalPersonel


def has_clinical_access(user):
    if not (
        user.is_authenticated
        and user.is_active
        and user.role == "Medical Personel"
    ):
        return False
    return MedicalPersonel.objects.filter(
        user=user,
        is_approved=True,
        hospital__isnull=False,
    ).exists()


def administrator_required(function=None,
                           redirect_field_name=REDIRECT_FIELD_NAME,
                           login_url="/accounts/medics-login/"):
    actual_decorator = user_passes_test(
        lambda u: u.is_active and (
            u.role == "Administrator" or u.is_admin or u.is_staff
        ),
        login_url=login_url,
        redirect_field_name=redirect_field_name
    )

    if function:
        return actual_decorator(function)

    return actual_decorator


def community_member_required(function=None,
                      redirect_field_name=REDIRECT_FIELD_NAME,
                      login_url="/accounts/member-login/"):
    actual_decorator = user_passes_test(
        lambda u: u.is_authenticated and u.is_active and u.role == "Community Member"
        and CommunityMember.objects.filter(user=u).exists(),
        login_url=login_url,
        redirect_field_name=redirect_field_name
    )

    if function:
        return actual_decorator(function)

    return actual_decorator

def medical_personell_required(function=None,
                      redirect_field_name=REDIRECT_FIELD_NAME,
                      login_url="/accounts/medics-login/"):
    actual_decorator = user_passes_test(
        has_clinical_access,
        login_url=login_url,
        redirect_field_name=redirect_field_name
    )

    if function:
        return actual_decorator(function)

    return actual_decorator
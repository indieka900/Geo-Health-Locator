from django.db import models
from accounts.models import User, Hospital
from django.utils.translation import gettext as _

class Disease(models.Model):
    reported_to = models.CharField(_("Reported to"), max_length=100, blank=True, default='')
    reported_to_hospital = models.ForeignKey(
        Hospital,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='community_submissions',
    )
    reporter = models.ManyToManyField(User)
    symptoms = models.TextField( _("Symptoms"), blank=True, null=True)
    latitude = models.FloatField(_("latitude"),
                                 blank=True, null=True)
    longitude = models.FloatField(_("longitude"),
                                  blank=True, null=True)
    reported_at = models.DateTimeField(auto_now_add=True)

    STATUS_RECEIVED = 'Received'
    STATUS_REVIEWING = 'Reviewing'
    STATUS_RESOLVED = 'Resolved'
    status_choices = (
        (STATUS_RECEIVED, 'Received'),
        (STATUS_REVIEWING, 'Under review'),
        (STATUS_RESOLVED, 'Resolved'),
    )
    status = models.CharField(_("review status"), max_length=20, choices=status_choices, default=STATUS_RECEIVED)
    status_note = models.CharField(_("note to reporter"), max_length=280, blank=True, default='')
    status_updated_at = models.DateTimeField(_("status updated at"), blank=True, null=True)

    @property
    def is_ambulance(self):
        patient = getattr(self, 'patient', None)
        return patient is not None and patient.type_l == 'Ambulance'


class Patient(Disease):
    type_choices = (
            ("Ambulance", "Ambulance"),
            ("Disease", "Disease"),
        )
    type_l = models.CharField(_("Submision type"), max_length=20, choices=type_choices, default='Disease')
    full_name = models.CharField(_("full name"), max_length=100)
    
    age = models.IntegerField(_("age"), blank=True, null=True)
    health_situation = models.TextField(_("health situation"), max_length=1000,
                                        blank=True, null=True)

    # Ambulance dispatch, set by the hospital. There is no GPS on the vehicle:
    # the tracker interpolates an *estimated* position from dispatched_at + eta_minutes.
    DISPATCH_REQUESTED = 'Requested'
    DISPATCH_DISPATCHED = 'Dispatched'
    DISPATCH_ARRIVED = 'Arrived'
    DISPATCH_CANCELLED = 'Cancelled'
    dispatch_choices = (
        (DISPATCH_REQUESTED, 'Waiting for hospital'),
        (DISPATCH_DISPATCHED, 'Ambulance on the way'),
        (DISPATCH_ARRIVED, 'Arrived'),
        (DISPATCH_CANCELLED, 'Cancelled'),
    )
    dispatch_status = models.CharField(_("dispatch status"), max_length=20, choices=dispatch_choices, default=DISPATCH_REQUESTED)
    dispatched_at = models.DateTimeField(_("dispatched at"), blank=True, null=True)
    eta_minutes = models.PositiveSmallIntegerField(_("ETA (minutes)"), blank=True, null=True)
    arrived_at = models.DateTimeField(_("arrived at"), blank=True, null=True)
    driver = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True,
                               related_name='driven_ambulances', verbose_name=_("crew sharing GPS"))

    def latest_fix(self):
        return self.locations.order_by('-recorded_at').first()

class TreatPatient(Patient):
    treament_status_choices = (("Not Treated", "Not Treated"),
                                ("Treated", "Treated"),
                                ("In Progress", "In Progress"))
    ip_op_number = models.IntegerField(_("OP Number"))
    hospital = models.ForeignKey(Hospital, on_delete=models.SET_NULL, null=True, blank=True)
    height = models.FloatField(_("height"), max_length=500, blank=False, null=False)
    bp_reading = models.FloatField(_("BP Reading"), max_length=1000, blank=False, null=False)
    glucose_level = models.FloatField(_("glucose level"), max_length=1000, blank=False, null=False)
    weight_reading = models.FloatField(_("weight reading (kg)"), max_length=1000, blank=False, null=False)
    temperature_reading = models.FloatField(_("temperature reading (degree celcius)"), max_length=1000, blank=False, null=False)
    prescribe_lab_test = models.TextField(_("prescribe lab test"), blank=True, null=True)
    lab_test_results = models.TextField(_("lab test results"), blank=True, null=True)
    drug_prescription = models.TextField(_("drug prescription"), blank=True, null=True)
    treatment_status = models.CharField(_("treatment status"), max_length=50, choices=treament_status_choices, default="Not Treated")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['hospital', 'ip_op_number'],
                name='unique_hospital_ip_op_number',
            ),
        ]


class AmbulanceLocation(models.Model):
    """A GPS fix shared by the ambulance crew's phone (driver mode)."""
    request = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name='locations')
    latitude = models.FloatField()
    longitude = models.FloatField()
    accuracy_m = models.FloatField(blank=True, null=True)
    heading = models.FloatField(blank=True, null=True)
    speed_mps = models.FloatField(blank=True, null=True)
    recorded_at = models.DateTimeField(db_index=True)
    shared_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        ordering = ['-recorded_at']
        indexes = [models.Index(fields=['request', '-recorded_at'])]

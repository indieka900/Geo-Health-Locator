from django.urls import path
from django.views.generic import TemplateView
from . import views

app_name = 'mainapp'

urlpatterns = [
    path('',views.home, name='home'),
    path('order-ambulance/<int:id>/',views.OrderAmbulanceView.as_view(), name='order-ambulance'),
    path('hospitals/', views.HospitalListView.as_view(), name='hospital_list'),
    path('how-it-works/', TemplateView.as_view(template_name='public/how_it_works.html'), name='how_it_works'),
    path('about/', TemplateView.as_view(template_name='public/about.html'), name='about'),
    path('privacy/', TemplateView.as_view(template_name='public/privacy.html'), name='privacy'),
    path('help/', TemplateView.as_view(template_name='public/help.html'), name='help'),
    path('report-disease/<int:id>/', views.ReportDiseaseView.as_view(), name='report_disease'),
    path('dashboard/', views.hospital_dash, name='dashboard'),
    path('tests/', views.lab_test, name='tests'),
    path('lists/', views.tests, name='lists'),
    path('diseases/', views.reported_diseases, name='diseases'),
    path('ambulances-lists/', views.ambulances, name='ambulances-lists'),
    path('treat-patient/', views.TreatPatientView.as_view(), name="treat_patient"),
    path('results/<int:id>/', views.result, name='results'),
    path('prescribe/<int:id>/', views.result_D, name='prescribe'),
    path('my-reports/', views.my_reports, name='my_reports'),
    path('submissions/<int:id>/status/', views.update_report_status, name='update_report_status'),
    path('insights/', views.insights, name='insights'),
    path('manifest.webmanifest', views.manifest, name='manifest'),
    path('sw.js', views.service_worker, name='service_worker'),
    path('offline/', views.offline, name='offline'),
    path('ambulances/<int:id>/dispatch/', views.dispatch_ambulance, name='dispatch_ambulance'),
    path('ambulance/<int:id>/track/', views.track_ambulance, name='track_ambulance'),
    path('ambulance/<int:id>/status.json', views.ambulance_status, name='ambulance_status'),
    path('ambulance/<int:id>/route.json', views.ambulance_route, name='ambulance_route'),
    path('ambulances/<int:id>/drive/', views.driver_mode, name='driver_mode'),
    path('ambulances/<int:id>/location/', views.post_location, name='post_location'),
    
]

from django.urls import path
from papers import views

urlpatterns = [
    path("", views.home, name="home"),
    path("status/<str:job_id>/", views.job_status, name="job_status"),
]

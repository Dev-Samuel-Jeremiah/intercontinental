from django.urls import path

from . import views

app_name = 'mobileapp'

urlpatterns = [
    path('', views.start, name='start'),
    path('config/', views.config, name='config'),
    path('device/', views.register_device, name='register_device'),
]

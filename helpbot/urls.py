from django.urls import path

from . import views

app_name = 'helpbot'

urlpatterns = [
    path('start/', views.start, name='start'),
    path('ask/', views.ask, name='ask'),
    path('feedback/<int:pk>/', views.feedback, name='feedback'),
    path('questions/', views.insights, name='insights'),
]

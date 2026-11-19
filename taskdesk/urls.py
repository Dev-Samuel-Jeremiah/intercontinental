from django.urls import path

from . import views

app_name = 'taskdesk'

urlpatterns = [
    path('', views.desk, name='desk'),
    path('<int:pk>/', views.task, name='task'),
    path('mine/', views.mine, name='mine'),
    path('mine/<int:pk>/', views.my_task, name='my_task'),
    path('file/<str:kind>/<int:pk>/', views.file, name='file'),
]

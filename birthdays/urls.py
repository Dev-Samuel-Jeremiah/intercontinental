from django.urls import path

from . import views

app_name = 'birthdays'

urlpatterns = [
    path('', views.board, name='board'),
    path('<str:kind>/<int:pk>/', views.wall, name='wall'),
]

from django.urls import path

from . import views

app_name = 'vault'

urlpatterns = [
    path('', views.home, name='home'),
    path('class/<int:pk>/', views.class_view, name='class'),
    path('class/<int:cid>/subject/<int:sid>/', views.subject_view, name='subject'),
    path('new/', views.new, name='new'),
    path('item/<int:pk>/', views.item, name='item'),
    path('item/<int:pk>/file/', views.file, name='file'),
    path('item/<int:pk>/edit/', views.edit, name='edit'),
    path('item/<int:pk>/delete/', views.delete, name='delete'),
]

from django.urls import path

from . import views

app_name = 'blog'

urlpatterns = [
    path('', views.blog_list, name='list'),
    path('manage/', views.manage, name='manage'),
    path('manage/new/', views.edit, name='new'),
    path('manage/<int:pk>/', views.edit, name='edit'),
    path('manage/<int:pk>/delete/', views.delete, name='delete'),
    path('manage/preview/', views.preview, name='preview'),
    path('feed/', views.feed, name='feed'),
    path('feed/<slug:slug>/', views.read, name='read'),
    path('<slug:slug>/', views.blog_post, name='post'),
    path('<slug:slug>/like/', views.like, name='like'),
]

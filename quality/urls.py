from django.urls import path

from . import views

app_name = 'quality'

urlpatterns = [
    path('', views.dashboard, name='dashboard'),
    path('planning/', views.planning, name='planning'),
    path('teachers/', views.teachers, name='teachers'),
    path('teachers/<int:pk>/', views.teacher, name='teacher'),
    path('books/', views.books, name='books'),
    path('books/new/', views.book_new, name='book_new'),
    path('books/<int:pk>/', views.book, name='book'),
    path('hods/', views.hods, name='hods'),
    path('hods/review/', views.hod_review_new, name='hod_review_new'),
    path('hods/review/<int:pk>/', views.hod_review, name='hod_review'),
    path('development/', views.development, name='development'),
    path('development/plans/new/', views.plan_new, name='plan_new'),
    path('development/plans/<int:pk>/', views.plan, name='plan'),
    path('development/training/new/', views.training_new, name='training_new'),
    path('development/training/<int:pk>/', views.training, name='training'),
    path('settings/', views.qa_settings, name='settings'),
    path('hod/', views.hod_desk, name='hod_desk'),
    path('mine/', views.mine, name='mine'),
]

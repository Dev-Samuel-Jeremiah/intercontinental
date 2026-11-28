from django.urls import path

from . import views, views_progress as vp, views_reports as vr

app_name = 'quality'

urlpatterns = [
    path('', views.dashboard, name='dashboard'),
    path('planning/', views.planning, name='planning'),
    path('teachers/', views.teachers, name='teachers'),
    path('teachers/<int:pk>/', views.teacher, name='teacher'),
    path('books/', views.books, name='books'),
    path('books/new/', views.book_new, name='book_new'),
    path('books/<int:pk>/', views.book, name='book'),
    path('books/evidence/<int:pk>/', views.book_evidence, name='book_evidence'),
    path('hods/', views.hods, name='hods'),
    path('hods/review/', views.hod_review_new, name='hod_review_new'),
    path('hods/review/<int:pk>/', views.hod_review, name='hod_review'),
    path('development/', views.development, name='development'),
    path('development/plans/new/', views.plan_new, name='plan_new'),
    path('development/plans/<int:pk>/', views.plan, name='plan'),
    path('development/training/new/', views.training_new, name='training_new'),
    path('development/training/<int:pk>/', views.training, name='training'),
    path('settings/', views.qa_settings, name='settings'),
    path('reports/', vr.reports, name='reports'),
    path('reports/new/', vr.report_new, name='report_new'),
    path('reports/compile/', vr.report_compile, name='report_compile'),
    path('reports/<int:pk>/', vr.report, name='report'),
    path('reports/<int:pk>/edit/', vr.report_edit, name='report_edit'),
    path('reports/<int:pk>/attachment/', vr.report_attachment, name='report_attachment'),
    path('progress/', vp.mine, name='progress'),
    path('progress/write/', vp.write, name='progress_write'),
    path('progress/tracker/', vp.tracker, name='progress_tracker'),
    path('progress/<int:pk>/', vp.view_report, name='progress_view'),
    path('open-day/', vp.open_day, name='open_day'),
    path('open-day/print/', vp.open_day_print, name='open_day_print'),
    path('open-day/my-child/', vp.open_day_family, name='open_day_family'),
    path('open-day/<int:pk>/', vp.open_day_student, name='open_day_student'),
    path('kpis/', views.kpis, name='kpis'),
    path('kpis/document/', views.kpi_document, name='kpi_document'),
    path('hod/', views.hod_desk, name='hod_desk'),
    path('mine/', views.mine, name='mine'),
]

from django.urls import path

from . import views, views_myclass

app_name = 'teaching'

urlpatterns = [
    path('', views.home, name='home'),
    path('my-classes/', views.my_classes, name='my_classes'),
    path('my-classes/<int:class_id>/', views.my_class, name='my_class'),
    path('class/', views.class_dashboard, name='class_dashboard'),
    path('class/<int:class_id>/', views.class_dashboard, name='class_dashboard_for'),
    # My Class: shortcuts to each page for the form teacher's own class
    path('my-class/register/', views_myclass.go, {'where': 'register'}, name='mc_register'),
    path('my-class/attendance/', views_myclass.go, {'where': 'attendance'}, name='mc_attendance'),
    path('my-class/students/', views_myclass.go, {'where': 'students'}, name='mc_students'),
    path('my-class/results/', views_myclass.go, {'where': 'results'}, name='mc_results'),
    path('my-class/remarks/', views_myclass.go, {'where': 'remarks'}, name='mc_remarks'),
    path('my-class/behaviour/', views_myclass.go, {'where': 'behaviour'}, name='mc_behaviour'),
    path('my-class/homework/', views_myclass.go, {'where': 'homework'}, name='mc_homework'),
    path('my-class/timetable/', views_myclass.go, {'where': 'timetable'}, name='mc_timetable'),
    path('my-class/print/', views_myclass.go, {'where': 'print'}, name='mc_print'),
    path('my-class/message/', views_myclass.message_parents, name='mc_message'),
    path('my-class/choose/<int:class_id>/', views_myclass.choose, name='mc_choose'),
    path('gradebook/', views.gradebooks, name='gradebooks'),
    path('gradebook/<int:pk>/', views.gradebook, name='gradebook'),
    path('gradebook/item/<int:pk>/', views.grade_item, name='grade_item'),
    path('behaviour/', views.behaviour, name='behaviour'),
    path('comments/', views.comments, name='comments'),
    path('comments/remarks/', views.remarks, name='remarks'),
    path('resources/', views.resources, name='resources'),
    path('resources/<int:pk>/file/', views.resource_file, name='resource_file'),
    path('picker/', views.picker, name='picker'),
    path('tasks/', views.tasks, name='tasks'),
    path('duties/', views.duties, name='duties'),
    path('handovers/', views.handovers, name='handovers'),
    path('handovers/<int:pk>/', views.handover, name='handover'),
]

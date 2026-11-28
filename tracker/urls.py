from django.urls import path
from . import views
urlpatterns = [
    path('', views.dashboard, name='dashboard'),
    path('applications/', views.application_list, name='application_list'),
    path('applications/board/', views.board, name='board'),
    path('applications/new/', views.application_form, name='application_create'),
    path('applications/<int:pk>/', views.application_detail, name='application_detail'),
    path('applications/<int:pk>/edit/', views.application_form, name='application_edit'),
    path('applications/<int:pk>/status/', views.application_status, name='application_status'),
    path('applications/<int:pk>/followup/done/', views.followup_done, name='followup_done'),
    path('applications/<int:pk>/followup/snooze/', views.followup_snooze, name='followup_snooze'),
    path('applications/<int:pk>/delete/', views.application_delete, name='application_delete'),
]

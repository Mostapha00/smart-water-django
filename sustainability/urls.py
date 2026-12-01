from django.urls import path
from . import views

app_name = "sustainability"
urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("targets/", views.TargetList.as_view(), name="target_list"),
    path("targets/new/", views.TargetCreate.as_view(), name="target_create"),
    path("targets/<int:pk>/", views.TargetDetail.as_view(), name="target_detail"),
    path("targets/<int:pk>/edit/", views.TargetUpdate.as_view(), name="target_update"),
    path("targets/<int:pk>/delete/", views.TargetDelete.as_view(), name="target_delete"),
    path("projects/", views.ProjectList.as_view(), name="project_list"),
    path("projects/new/", views.ProjectCreate.as_view(), name="project_create"),
    path("projects/<int:pk>/", views.ProjectDetail.as_view(), name="project_detail"),
    path("projects/<int:pk>/edit/", views.ProjectUpdate.as_view(), name="project_update"),
    path("projects/<int:pk>/delete/", views.ProjectDelete.as_view(), name="project_delete"),
    path("benefits/", views.BenefitList.as_view(), name="benefit_list"),
    path("benefits/new/", views.BenefitCreate.as_view(), name="benefit_create"),
    path("benefits/<int:pk>/", views.BenefitDetail.as_view(), name="benefit_detail"),
    path("benefits/<int:pk>/edit/", views.BenefitUpdate.as_view(), name="benefit_update"),
    path("benefits/<int:pk>/delete/", views.BenefitDelete.as_view(), name="benefit_delete"),
    path("optimization/", views.optimize, name="optimize"),
    path("optimization/<int:pk>/", views.OptimizationDetail.as_view(), name="optimization_detail"),
    path("audit/", views.audit_report, name="audit_report"),
    path("audits/", views.audit_list, name="audit_list"),
    path("audit/<int:pk>/pdf/", views.audit_pdf, name="audit_pdf"),
]

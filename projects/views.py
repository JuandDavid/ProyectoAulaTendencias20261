from django.db.models import Avg, ExpressionWrapper, F, DurationField
from django.utils import timezone
from rest_framework import viewsets, permissions
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied

from .models import Project, ProjectMembership
from .serializers import ProjectSerializer, ProjectMembershipSerializer
from .permissions import IsProjectMember, IsProjectEditorOrOwner
from tasks.models import Task


class ProjectViewSet(viewsets.ModelViewSet):

    serializer_class = ProjectSerializer
    permission_classes = [permissions.IsAuthenticated, IsProjectEditorOrOwner]

    def get_queryset(self):
        user = self.request.user

        if user.is_admin:
            return Project.objects.all()

        member_projects = ProjectMembership.objects.filter(
            user=user
        ).values_list('project_id', flat=True)

        return Project.objects.filter(id__in=member_projects)

    def perform_create(self, serializer):
        project = serializer.save(owner=self.request.user)

        ProjectMembership.objects.create(
            project=project,
            user=self.request.user,
            role=ProjectMembership.Role.OWNER
        )

    def get_object(self):
        obj = super().get_object()
        user = self.request.user

        if user.is_admin:
            return obj

        if not ProjectMembership.objects.filter(user=user, project=obj).exists():
            raise PermissionDenied("No eres miembro de este proyecto.")

        return obj

    @action(detail=True, methods=['get'], url_path='metrics')
    def metrics(self, request, pk=None):
        project = self.get_object()

        tasks = Task.objects.filter(
            project=project,
            is_active=True
        )

        total_tasks = tasks.count()
        completed = tasks.filter(status=Task.Status.COMPLETED).count()
        in_progress = tasks.filter(status=Task.Status.IN_PROGRESS).count()
        in_review = tasks.filter(status=Task.Status.IN_REVIEW).count()
        pending = tasks.filter(status=Task.Status.PENDING).count()
        cancelled = tasks.filter(status=Task.Status.CANCELLED).count()

        overdue = tasks.filter(
            due_date__lt=timezone.now()
        ).exclude(
            status__in=[
                Task.Status.COMPLETED,
                Task.Status.CANCELLED
            ]
        ).count()

        completed_tasks = tasks.filter(
            status=Task.Status.COMPLETED,
            completed_at__isnull=False
        ).annotate(
            resolution_time=ExpressionWrapper(
                F('completed_at') - F('created_at'),
                output_field=DurationField()
            )
        )

        avg_resolution = completed_tasks.aggregate(
            avg_resolution_time=Avg('resolution_time')
        )['avg_resolution_time']

        avg_resolution_hours = (
            round(avg_resolution.total_seconds() / 3600, 2)
            if avg_resolution
            else None
        )

        completion_rate_percent = (
            round((completed / total_tasks) * 100, 2)
            if total_tasks > 0
            else 0
        )

        return Response({
            'project_id': str(project.id),
            'project_name': project.name,
            'total_tasks': total_tasks,
            'completed': completed,
            'in_progress': in_progress,
            'in_review': in_review,
            'pending': pending,
            'cancelled': cancelled,
            'overdue': overdue,
            'avg_resolution_hours': avg_resolution_hours,
            'completion_rate_percent': completion_rate_percent,
        })


class ProjectMembershipViewSet(viewsets.ModelViewSet):

    serializer_class = ProjectMembershipSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        user = self.request.user

        if user.is_admin:
            return ProjectMembership.objects.all()

        member_projects = ProjectMembership.objects.filter(
            user=user
        ).values_list('project_id', flat=True)

        return ProjectMembership.objects.filter(project_id__in=member_projects)

    def perform_create(self, serializer):
        project = serializer.validated_data.get('project')
        user = self.request.user

        membership = ProjectMembership.objects.filter(
            user=user,
            project=project,
            role=ProjectMembership.Role.OWNER
        ).first()

        if not membership and not user.is_admin:
            raise PermissionDenied("Solo el propietario del proyecto puede agregar miembros.")

        serializer.save()

    def perform_update(self, serializer):
        project = serializer.instance.project
        user = self.request.user

        membership = ProjectMembership.objects.filter(
            user=user,
            project=project,
            role=ProjectMembership.Role.OWNER
        ).first()

        if not membership and not user.is_admin:
            raise PermissionDenied("Solo el propietario puede modificar roles.")

        serializer.save()
from django.contrib import admin

from .models import Challenge, Participant


class ParticipantInline(admin.TabularInline):
    model = Participant
    extra = 0
    raw_id_fields = ["user", "habit"]
    readonly_fields = ["joined_at", "completed", "days_done", "decided_at"]


@admin.register(Challenge)
class ChallengeAdmin(admin.ModelAdmin):
    list_display = ["name", "squad", "start_date", "days", "goal_days", "finished_at"]
    search_fields = ["name", "squad__name"]
    raw_id_fields = ["squad", "created_by"]
    list_select_related = ["squad"]
    inlines = [ParticipantInline]

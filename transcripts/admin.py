from django.contrib import admin

from .models import MinuteTransaction, Speaker, Transcript, TranscriptSegment


class SpeakerInline(admin.TabularInline):
    model = Speaker
    extra = 1


class TranscriptSegmentInline(admin.TabularInline):
    model = TranscriptSegment
    extra = 0
    fields = ("speaker", "start_seconds", "end_seconds", "text")
    readonly_fields = ("start_seconds", "end_seconds")


class MinuteTransactionInline(admin.TabularInline):
    model = MinuteTransaction
    extra = 0
    fields = ("user", "amount", "status", "created_at")
    readonly_fields = ("user", "amount", "status", "created_at")


@admin.register(Transcript)
class TranscriptAdmin(admin.ModelAdmin):
    list_display = ("name", "user", "s3_key", "status", "created_at", "updated_at")
    list_filter = ("status", "created_at")
    list_display_links = ("name",)
    search_fields = ("name", "s3_key", "user__email")
    readonly_fields = ("id", "created_at", "updated_at")
    inlines = [SpeakerInline, MinuteTransactionInline]


@admin.register(Speaker)
class SpeakerAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "transcript")
    search_fields = ("name", "transcript__s3_key")
    readonly_fields = ("id",)
    inlines = [TranscriptSegmentInline]


@admin.register(TranscriptSegment)
class TranscriptSegmentAdmin(admin.ModelAdmin):
    list_display = ("id", "speaker", "start_seconds", "end_seconds", "text_preview")
    search_fields = ("text", "speaker__name")
    readonly_fields = ("id",)

    def text_preview(self, obj):
        return obj.text[:50] + "..." if len(obj.text) > 50 else obj.text

    text_preview.short_description = "Text"


@admin.register(MinuteTransaction)
class MinuteTransactionAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "transcript", "amount", "status", "created_at")
    list_filter = ("status", "created_at")
    list_display_links = ("id",)
    search_fields = ("user__email", "transcript__name")
    readonly_fields = ("id", "created_at", "updated_at")

    def get_readonly_fields(self, request, obj=None):
        if obj:  # Если объект уже существует
            return self.readonly_fields + ("user", "transcript", "amount")
        return self.readonly_fields

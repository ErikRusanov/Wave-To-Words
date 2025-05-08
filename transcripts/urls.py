from django.urls import path

from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("upload/", views.upload_file, name="upload_file"),
    path(
        "upload-progress/<str:upload_id>/",
        views.upload_progress,
        name="upload_progress",
    ),
    path("<uuid:transcript_id>/", views.transcript_detail, name="transcript_detail"),
    path(
        "<uuid:transcript_id>/delete/",
        views.delete_transcript,
        name="delete_transcript",
    ),
    path(
        "<uuid:transcript_id>/update/",
        views.update_transcript,
        name="update_transcript",
    ),
    path(
        "speakers/<uuid:speaker_id>/update/",
        views.update_speaker,
        name="update_speaker",
    ),
    path(
        "segments/<uuid:segment_id>/update/",
        views.update_segment,
        name="update_segment",
    ),
    path(
        "<uuid:transcript_id>/export/docx/",
        views.export_transcript_docx,
        name="export_transcript_docx",
    ),
]

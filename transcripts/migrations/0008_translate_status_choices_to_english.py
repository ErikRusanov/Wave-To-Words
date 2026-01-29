# Generated migration for translating status choices to English

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("transcripts", "0007_alter_transcript_status"),
    ]

    operations = [
        migrations.AlterField(
            model_name="transcript",
            name="status",
            field=models.CharField(
                choices=[
                    ("uploading", "Uploading"),
                    ("queued", "Queued"),
                    ("processing", "Processing"),
                    ("completed", "Completed"),
                    ("waiting_for_transcription", "Awaiting Transcription"),
                    ("error", "Error"),
                ],
                default="uploading",
                max_length=255,
            ),
        ),
        migrations.AlterField(
            model_name="minutetransaction",
            name="status",
            field=models.CharField(
                choices=[
                    ("deducted", "Deducted"),
                    ("refunded", "Refunded"),
                ],
                default="deducted",
                max_length=20,
            ),
        ),
        migrations.AlterField(
            model_name="minutetransaction",
            name="amount",
            field=models.IntegerField(help_text="Number of minutes"),
        ),
    ]

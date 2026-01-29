import logging

from django.db.models.signals import pre_delete
from django.dispatch import receiver

from .models import Transcript
from .utils.storage import delete_file_from_s3, delete_multiple_files_from_s3

# Configure logging
logger = logging.getLogger(__name__)


@receiver(pre_delete, sender=Transcript)
def delete_transcript_file_from_s3(sender, instance, **kwargs):
    """
    Signal to delete file from S3 when transcript record is deleted.
    """
    if instance.s3_key:
        logger.info(
            f"Initiated deletion of S3 file with key: {instance.s3_key} for transcript: {instance.id}"
        )
        success = delete_file_from_s3(instance.s3_key)
        if success:
            logger.info(f"File with key {instance.s3_key} successfully deleted from S3")
        else:
            logger.warning(f"Failed to delete file with key {instance.s3_key} from S3")
    else:
        logger.warning(f"Transcript {instance.id} has no S3 key to delete")


def delete_s3_files_for_transcripts(transcript_ids):
    """
    Function for batch deletion of files from S3 by transcript identifiers.

    Args:
        transcript_ids: List of transcript IDs whose files should be deleted

    Returns:
        tuple: (success, errors) - Deletion status and list of errors
    """
    if not transcript_ids:
        logger.warning("Empty list of transcript IDs for file deletion")
        return True, []

    try:
        # Get all S3 keys for the specified transcripts
        transcripts = Transcript.objects.filter(id__in=transcript_ids)
        s3_keys = [t.s3_key for t in transcripts if t.s3_key]

        if not s3_keys:
            logger.warning("No S3 keys found for file deletion")
            return True, []

        logger.info(
            f"Starting batch deletion of {len(s3_keys)} files from S3 for {len(transcript_ids)} transcripts"
        )
        success, errors = delete_multiple_files_from_s3(s3_keys)

        if success:
            logger.info(f"All files for transcripts successfully deleted from S3")
        else:
            logger.warning(
                f"Errors occurred during deletion of some files from S3: {errors}"
            )

        return success, errors

    except Exception as e:
        error_msg = f"Error during batch deletion of files from S3: {str(e)}"
        logger.error(error_msg, exc_info=True)
        return False, [{"Message": error_msg}]

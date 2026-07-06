import json
import logging
from datetime import datetime, timedelta
from google.cloud import storage
from google.auth import default

logger = logging.getLogger(__name__)

class GCSStorage:
    BUCKET_NAME = "observermodel-telemetry-466602"
    _client = None

    @classmethod
    def client(cls):
        if cls._client is None:
            cls._client = storage.Client()
        return cls._client

    @classmethod
    def upload_audit_report(cls, session_id: str, report_markdown: str) -> str:
        """
        Uploads the generated Markdown audit report directly to Google Cloud Storage.
        Returns the GCS object path stored inside BigQuery.
        """
        try:
            if not report_markdown:
                logger.warning(f"⚠️ Empty Markdown report provided for session {session_id}")
                return ""

            bucket = cls.client().bucket(cls.BUCKET_NAME)

            now = datetime.now()
            blob_name = (
                f"reports/year={now.year}/month={now.month:02d}/"
                f"audit_report_{session_id}.md"
            )

            blob = bucket.blob(blob_name)

            logger.info(f"📤 Uploading Markdown audit report for session {session_id}...")
            blob.upload_from_string(
                report_markdown,
                content_type="text/markdown"
            )

            logger.info(f"✅ Markdown report uploaded to GCS: {blob_name}")

            return blob_name

        except Exception:
            logger.exception(f"🚨 GCS Markdown upload failed for session {session_id}")
            return ""

    @classmethod
    def upload_raw_telemetry(cls, session_id: str, raw_logs: list) -> str:
        """
        Translates the internal active memory session buffer into a production-standard
        newline-delimited JSON format (.jsonl) and streams it straight to the 'telemetry/' folder.
        """
        try:
            if not raw_logs:
                logger.warning(f"⚠️ Empty raw telemetry logs provided for session {session_id}")
                return ""   
            
            bucket = cls.client().bucket(cls.BUCKET_NAME)

            now = datetime.now()
            blob_name = f"telemetry/year={now.year}/month={now.month:02d}/raw_traces_{session_id}.jsonl"
            blob = bucket.blob(blob_name)

            lines = []
            for log in raw_logs:
                # Ensure each log entry is a valid JSON object
                if isinstance(log, str):
                    lines.append(log)
                else:
                    lines.append(json.dumps(log))

            jsonl_string = "\n".join(lines)

            logger.info(f"📤 Streaming raw .jsonl telemetry for session {session_id} to GCS...")
            blob.upload_from_string(jsonl_string, content_type="application/x-ndjson")
            logger.info(f"✅ Telemetry log trace safely archived in cloud storage as: {blob_name}")
            
            return blob_name
        except Exception as e:
            logger.exception(f"🚨 GCS Telemetry Upload failed for session {session_id}")
            return ""

    @classmethod
    def generate_secure_download_url(cls, blob_name: str) -> str:
        """
        Generates a secure, time-limited cryptographic token link to read 
        a private file from the dashboard UI without making the bucket public.
        Falls back to direct network mapping if local private keys are missing.
        """
        try:
            if not blob_name:
                return ""
                
            bucket = cls.client().bucket(cls.BUCKET_NAME)
            blob = bucket.blob(blob_name)

            # 1. Attempt standard local programmatic client signing context
            try:
                return blob.generate_signed_url(
                    version="v4",
                    expiration=timedelta(minutes=15),
                    method="GET"
                )
            except AttributeError as ae:
                # Catch the 'private key' token error gracefully
                if "private key" in str(ae):
                    # 2. Attempt IAM-delegated cloud signing signature (Cloud Run Environment optimization)
                    credentials, project = default()
                    service_account_email = getattr(credentials, 'service_account_email', None)
                    
                    if service_account_email:
                        return blob.generate_signed_url(
                            version="v4",
                            expiration=timedelta(minutes=15),
                            method="GET",
                            service_account_email=service_account_email
                        )
                # Re-raise if it's an unmanaged attribute issue
                raise ae

        except Exception as e:
            # 3. Hackathon Demo Fallback Vector: Prevents a 500 error if signing fails entirely
            logger.warning(
                f"⚠️ Local signing credential constraint hit. Falling back to direct operational routing pass. Detail: {str(e)}"
            )
            # Returns a clean public/authenticated direct path resolution string
            return f"https://storage.googleapis.com/{cls.BUCKET_NAME}/{blob_name}"
import json
import logging
import time  # 🟢 Added for free tier throttle pacing
from datetime import datetime
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed

# 🪐 Core Production Engine Integrations
from app import _compile_execution_analysis
from storage.bigquery_storage import BigQueryStorage
from storage.gcs_storage import GCSStorage
from views.markdown_view import MarkdownViewGenerator

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

class ProductionPipelineReplayer:
    # 🟢 Set to 1 to force clean sequential pacing through the rate-limit window
    MAX_WORKERS = 1

    @classmethod
    def replay_session_worker(cls, session_id: str, string_buffer: list, tier_label: str) -> bool:
        """
        Plays back a structured session buffer through the shared production pipeline,
        asserting structural sanity checks prior to storage persistence.
        """
        try:
            # 🟢 Free Tier Rate Ceiling Safeguard: Forces sequential 12-second spacing (5 RPM max)
            logger.info(f"⏳ Pacing Free Tier API budget. Cooldown active for Session: {session_id}...")
            time.sleep(12)

            canonical_analysis_object = _compile_execution_analysis(session_id, string_buffer)
            if canonical_analysis_object.get("status") != "completed":
                logger.error(f"Compilation failed for {session_id}")
                return False
            canonical_analysis_object["dataset_tier"] = tier_label
            
            logger.info(
                f"🔬 Session ID: {session_id} Compiled Context | "
                f"Behaviors Indexed: {len(canonical_analysis_object.get('behaviors', []))} | "
                f"Root Causes: {len(canonical_analysis_object.get('root_causes', []))} | "
                f"Recommendations: {len(canonical_analysis_object.get('recommendations', []))}"
            )
            
            # Extracting report text content cleanly 
            report_markdown = MarkdownViewGenerator.render(canonical_analysis_object)
            
            telemetry_gcs_blob = GCSStorage.upload_raw_telemetry(session_id, string_buffer)
            if not telemetry_gcs_blob:
                logger.error(f"❌ Telemetry storage upload transaction failed for Session ID: {session_id}")
                return False
            
            # Step 4: Upload executive summary document to GCS
            report_gcs_blob = GCSStorage.upload_audit_report(session_id, report_markdown)
            if not report_gcs_blob:
                logger.error(f"❌ Executive summary report upload transaction failed for Session ID: {session_id}")
                return False
            
            saved = BigQueryStorage.save(
                canonical_analysis_object=canonical_analysis_object,
                report_path=report_gcs_blob,
                telemetry_path=telemetry_gcs_blob
            )
            if not saved:
                logger.error(f"❌ Warehouse indexing failed in BigQuery storage for Session ID: {session_id}")
                return False
            
            return True

        except Exception as e:
            logger.exception(f"💥 Pipeline execution crashed for Session ID: {session_id}")
            return False

    @classmethod
    def execute_replay_sequence(cls, file_path: str, tier_label: str):
        """Orchestrates multi-threaded conversation reconstruction and automated re-hydration loops."""
        start_time = datetime.now()
        logger.info(f"⚡ Initializing Production Pipeline Replay Loop Strategy for: {file_path}")
        
        sessions_map = defaultdict(list)
        current_session_id = None  
        
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                for line in f:
                    line_str = line.strip()
                    if not line_str:
                        continue
                    try:
                        event_dict = json.loads(line_str)
                        found_sid = event_dict.get("sessionId") or event_dict.get("session_id")
                        
                        if found_sid:
                            current_session_id = found_sid
                        
                        if current_session_id:
                            sessions_map[current_session_id].append(line_str)
                    except json.JSONDecodeError:
                        continue
        except FileNotFoundError:
            logger.error(f"❌ Source file configuration path not discovered inside this context: {file_path}")
            return

        total_sessions = len(sessions_map)
        if total_sessions == 0:
            logger.error("❌ Session map construction yielded 0 sessions. Verify input .jsonl file structure.")
            return

        first_session_key = next(iter(sessions_map))
        logger.info(f"🧱 Reconstructed {total_sessions} conversations across logs file context.")
        logger.info(f"🔍 Session Grouping Sanity Check -> First Session [{first_session_key}] contains: {len(sessions_map[first_session_key])} lines.")

        succeeded_count = 0
        failed_count = 0
        processed_count = 0

        with ThreadPoolExecutor(max_workers=cls.MAX_WORKERS) as executor:
            futures = {
                executor.submit(cls.replay_session_worker, sid, buf, tier_label): sid 
                for sid, buf in sessions_map.items()
            }
            
            for future in as_completed(futures):
                if future.result():
                    succeeded_count += 1
                else:
                    failed_count += 1
                
                processed_count += 1
                if processed_count % 10 == 0 or processed_count == total_sessions:
                    logger.info(f" 📈 Progress Monitor: [{processed_count}/{total_sessions}] tracking pipelines completed.")

        elapsed_time = round((datetime.now() - start_time).total_seconds(), 1)

        print("\n" + "="*50)
        print(f"📊 SYSTEM SEED COMPLETION METRICS PROFILE SUMMARY")
        print("="*50)
        print(f"Dataset Target : {tier_label}")
        print(f"Total Sessions : {total_sessions}")
        print(f"Succeeded      : {succeeded_count}")
        print(f"Failed         : {failed_count}")
        print(f"Elapsed Time   : {elapsed_time} sec")
        print("="*50 + "\n")

if __name__ == "__main__":
    target_dataset_path = "data/claude/level1_functional_100.jsonl"
    target_tier_label = "level1"
    
    ProductionPipelineReplayer.execute_replay_sequence(target_dataset_path, target_tier_label)
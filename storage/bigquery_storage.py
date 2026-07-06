import json
import logging
from typing import Optional
from google.cloud import bigquery
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor

logger = logging.getLogger(__name__)

class BigQueryStorage:
    PROJECT_ID = "smart-spark-466602-p8"
    DATASET_ID = "observermodel"
    TABLE_ID = "execution_analysis"
    TABLE_PATH = f"{PROJECT_ID}.{DATASET_ID}.{TABLE_ID}"
    _client = None  # Global BigQuery client instance

    @classmethod
    def client(cls):
        if cls._client is None:
            cls._client = bigquery.Client(project=cls.PROJECT_ID)
        return cls._client

    @classmethod
    def save(cls, canonical_analysis_object: dict, report_path: str = "", telemetry_path: str = "") -> bool:
        """
        Streams a finalized execution analysis object directly into BigQuery.
        Maps root indexing parameters and dumps the payload into the JSON column.
        """
        try:
            client = cls.client()
            session_id = canonical_analysis_object.get("session_id", "unknown_session")
            generated_at_raw = canonical_analysis_object.get("generated_at", "")
            
            try:
                clean_time = generated_at_raw.replace(" UTC", "")
                dt = datetime.strptime(clean_time, "%Y-%m-%d %H:%M:%S")
                generated_at = dt.isoformat()
            except Exception:
                generated_at = datetime.utcnow().isoformat()

            canonical_analysis_object["report_gcs_path"] = report_path
            canonical_analysis_object["telemetry_gcs_path"] = telemetry_path

            row_to_insert = {
                "session_id": session_id,
                "generated_at": generated_at,
                "analysis": json.dumps(canonical_analysis_object) 
            }

            errors = client.insert_rows_json(cls.TABLE_PATH, [row_to_insert])
            
            if errors:
                logger.error(f"⚠️ BigQuery Streaming Insertion Failures: {errors}")
                return False
                
            print(f"🚀 [BigQuery Persistence] Successfully stored analysis row for session: {session_id}")
            return True

        except Exception as e:
            logger.error(f"🚨 Failed to establish persistence channel to BigQuery: {str(e)}")
            return False
        
    @classmethod
    def get_all_executions(cls, tier: str = None) -> list:
        """
        Retrieves a chronological list of all execution sessions, optionally filtered by tier.
        """
        try:
            client = cls.client()
            
            if tier:
                query = f"""
                    SELECT session_id, generated_at 
                    FROM `{cls.TABLE_PATH}` 
                    WHERE JSON_VALUE(analysis, '$.dataset_tier') = @tier
                    ORDER BY generated_at DESC
                """
                job_config = bigquery.QueryJobConfig(
                    query_parameters=[bigquery.ScalarQueryParameter("tier", "STRING", tier)]
                )
            else:
                query = f"""
                    SELECT session_id, generated_at 
                    FROM `{cls.TABLE_PATH}` 
                    ORDER BY generated_at DESC
                """
                job_config = None

            query_job = client.query(query, job_config=job_config)
            results = query_job.result()
            
            executions = []
            for row in results:
                executions.append({
                    "session_id": row.session_id,
                    "generated_at": row.generated_at.strftime("%Y-%m-%d %H:%M:%S UTC") if row.generated_at else None
                })
            return executions
        except Exception as e:
            logger.error(f"🚨 Failed to fetch executions from BigQuery: {str(e)}")
            return []

    @classmethod
    def get_execution_by_id(cls, session_id: str) -> dict | None:
        """
        Pulls a specific canonical analysis payload using its session_id index.
        """
        try:
            client = cls.client()
            
            query = f"""
                SELECT analysis 
                FROM `{cls.TABLE_PATH}` 
                WHERE session_id = @session_id
                LIMIT 1
            """
            job_config = bigquery.QueryJobConfig(
                query_parameters=[
                    bigquery.ScalarQueryParameter("session_id", "STRING", session_id)
                ]
            )
            query_job = client.query(query, job_config=job_config)
            results = query_job.result()
            
            for row in results:
                if isinstance(row.analysis, str):
                    import json
                    return json.loads(row.analysis)
                return row.analysis  
                
            return None
        except Exception as e:
            logger.error(f"🚨 Failed to fetch single session {session_id} from BigQuery: {str(e)}")
            return None
        
    @classmethod
    def get_dashboard_overview(cls, tier: str = None) -> dict:
        """
        Executes cloud aggregations to calculate global operational metrics by dataset tier.
        """
        try:
            client = cls.client()
            
            where_clause = "WHERE JSON_VALUE(analysis, '$.dataset_tier') = @tier" if tier else ""
            query = f"""
                SELECT 
                    COUNT(*) as total_executions,
                    ROUND(AVG(CAST(JSON_VALUE(analysis, '$.execution_summary.efficiency_score') AS INT64)), 1) as avg_efficiency,
                    ROUND(SUM(CAST(JSON_VALUE(analysis, '$.execution_summary.total_cost') AS FLOAT64)), 4) as total_cost,
                    ROUND(SUM(CAST(JSON_VALUE(analysis, '$.execution_summary.wasted_cost') AS FLOAT64)), 4) as total_waste
                FROM `{cls.TABLE_PATH}`
                {where_clause}
            """
            job_config = bigquery.QueryJobConfig(
                query_parameters=[bigquery.ScalarQueryParameter("tier", "STRING", tier)]
            ) if tier else None

            query_job = client.query(query, job_config=job_config)
            results = list(query_job.result())
            
            if results and results[0].total_executions > 0:
                row = results[0]
                return {
                    "total_executions": row.total_executions,
                    "avg_efficiency": row.avg_efficiency,
                    "total_cost": row.total_cost,
                    "total_waste": row.total_waste
                }
            
            return {"total_executions": 0, "avg_efficiency": 100.0, "total_cost": 0.0, "total_waste": 0.0}
        except Exception as e:
            logger.error(f"🚨 Dashboard overview query failed: {str(e)}")
            logger.exception(f"Stack trace: {e}")
            return {"total_executions": 0, "avg_efficiency": 100.0, "total_cost": 0.0, "total_waste": 0.0}
        
    @classmethod
    def get_dashboard_recent(cls, limit: int = 5, tier: str = None) -> list:
        """
        Pulls the most recent executions filtered by tier.
        """
        try:
            client = cls.client()
            
            where_clause = "WHERE JSON_VALUE(analysis, '$.dataset_tier') = @tier" if tier else ""
            query = f"""
                SELECT 
                    session_id,
                    generated_at,
                    JSON_VALUE(analysis, '$.execution_summary.health_status') as health_status,
                    CAST(JSON_VALUE(analysis, '$.execution_summary.efficiency_score') AS INT64) as efficiency_score
                FROM `{cls.TABLE_PATH}`
                {where_clause}
                ORDER BY generated_at DESC
                LIMIT {limit}
            """
            job_config = bigquery.QueryJobConfig(
                query_parameters=[bigquery.ScalarQueryParameter("tier", "STRING", tier)]
            ) if tier else None

            query_job = client.query(query, job_config=job_config)
            
            recent_runs = []
            for row in query_job.result():
                recent_runs.append({
                    "session_id": row.session_id,
                    "generated_at": row.generated_at.strftime("%Y-%m-%d %H:%M:%S UTC") if row.generated_at else None,
                    "health_status": row.health_status,
                    "efficiency_score": row.efficiency_score
                })
            return recent_runs
        except Exception as e:
            logger.error(f"🚨 Failed fetching recent dashboard runs: {str(e)}")
            return []

    @classmethod
    def get_behavior_analytics(cls, tier: str = None) -> list:
        """
        Flattens and aggregates cross-session anomaly frequencies by tier.
        """
        try:
            client = cls.client()

            where_clause = "WHERE JSON_VALUE(analysis, '$.dataset_tier') = @tier" if tier else ""
            query = f"""
                SELECT 
                    JSON_VALUE(behavior.type) as anomaly_type,
                    SUM(CAST(JSON_VALUE(behavior.count) AS INT64)) as total_frequency
                FROM `{cls.TABLE_PATH}`,
                UNNEST(JSON_QUERY_ARRAY(analysis.behaviors)) as behavior
                {where_clause}
                GROUP BY anomaly_type
                ORDER BY total_frequency DESC
            """
            job_config = bigquery.QueryJobConfig(
                query_parameters=[bigquery.ScalarQueryParameter("tier", "STRING", tier)]
            ) if tier else None

            query_job = client.query(query, job_config=job_config)
            
            chart_data = []
            for row in query_job.result():
                if row.anomaly_type:
                    chart_data.append({
                        "type": row.anomaly_type,
                        "count": row.total_frequency
                    })
            return chart_data
        except Exception as e:
            logger.error(f"🚨 Cross-session behavior unnesting failed: {str(e)}")
            return []
        
    @classmethod
    def get_historical_trends(cls, tier: str = None) -> list:
        """
        Groups metrics into daily timelines to track trajectories, isolated by tier.
        """
        try:
            client = cls.client()

            where_clause = "WHERE JSON_VALUE(analysis, '$.dataset_tier') = @tier" if tier else ""
            query = f"""
                SELECT 
                    EXTRACT(DATE FROM generated_at) as log_date,
                    COUNT(*) as execution_count,
                    ROUND(AVG(CAST(JSON_VALUE(analysis, '$.execution_summary.efficiency_score') AS INT64)), 1) as avg_efficiency,
                    ROUND(SUM(CAST(JSON_VALUE(analysis, '$.execution_summary.total_cost') AS FLOAT64)), 4) as total_cost,
                    ROUND(SUM(CAST(JSON_VALUE(analysis, '$.execution_summary.wasted_cost') AS FLOAT64)), 4) as total_waste,
                    SUM(ARRAY_LENGTH(JSON_QUERY_ARRAY(analysis.recommendations))) as total_recommendations
                FROM `{cls.TABLE_PATH}`
                {where_clause}
                GROUP BY log_date
                ORDER BY log_date ASC
            """
            job_config = bigquery.QueryJobConfig(
                query_parameters=[bigquery.ScalarQueryParameter("tier", "STRING", tier)]
            ) if tier else None

            query_job = client.query(query, job_config=job_config)
            
            trends = []
            for row in query_job.result():
                trends.append({
                    "date": str(row.log_date),
                    "execution_count": row.execution_count,
                    "avg_efficiency": row.avg_efficiency,
                    "total_cost": row.total_cost,
                    "total_waste": row.total_waste,
                    "recommendation_count": row.total_recommendations
                })
            return trends
        except Exception as e:
            logger.error(f"🚨 Historical trends extraction failed: {str(e)}")
            return []

    @classmethod
    def get_combined_dashboard_data(cls, limit: int = 10, tier: Optional[str] = None) -> dict:
        """
        Executes analytical aggregations concurrently via background threads, passing the target tier tag.
        """
        with ThreadPoolExecutor(max_workers=6) as executor: # Bumped to 6 since you have 6 tasks
            future_overview = executor.submit(cls.get_dashboard_overview, tier)
            future_behaviors = executor.submit(cls.get_behavior_analytics, tier)
            # 🟢 FIXED: Replaced hardcoded 5 with the dynamic limit variable passed from app.py
            future_recent = executor.submit(cls.get_dashboard_recent, limit, tier) 
            future_trends = executor.submit(cls.get_historical_trends, tier)
            future_cost_drivers = executor.submit(cls.get_top_cost_causing_behaviors, tier) 
            future_dataset_stats = executor.submit(cls.get_dataset_statistics)

            return {
                "overview": future_overview.result(),
                "behaviors": future_behaviors.result(),
                "recent": future_recent.result(),
                "trends": future_trends.result(),
                "cost_drivers": future_cost_drivers.result(),
                "dataset_statistics": future_dataset_stats.result()
            }
    
    @classmethod
    def get_top_cost_causing_behaviors(cls, tier: str = None) -> list:
        """
        Advanced Analytic: Groups behavior anomalies with un-optimized waste profiles by tier parameter.
        """
        try:
            client = cls.client()

            where_clause = "WHERE JSON_VALUE(analysis, '$.dataset_tier') = @tier" if tier else ""
            query = f"""
                SELECT 
                    JSON_VALUE(behavior.type) as anomaly_name,
                    COUNT(*) as occurrence_count,
                    ROUND(SUM(CAST(JSON_VALUE(analysis, '$.execution_summary.wasted_cost') AS FLOAT64)), 4) as total_wasted_cost
                FROM `{cls.TABLE_PATH}`,
                UNNEST(JSON_QUERY_ARRAY(analysis.behaviors)) as behavior
                {where_clause}
                GROUP BY anomaly_name
                ORDER BY total_wasted_cost DESC
                LIMIT 5
            """
            job_config = bigquery.QueryJobConfig(
                query_parameters=[bigquery.ScalarQueryParameter("tier", "STRING", tier)]
            ) if tier else None

            query_job = client.query(query, job_config=job_config)
            
            expensive_behaviors = []
            for row in query_job.result():
                if row.anomaly_name:
                    expensive_behaviors.append({
                        "behavior": row.anomaly_name,
                        "count": row.occurrence_count,
                        "wasted_cost": row.total_wasted_cost
                    })
            return expensive_behaviors
        except Exception as e:
            logger.error(f"🚨 Top cost-causing behaviors aggregation failed: {str(e)}")
            return []
        
    @classmethod
    def get_dataset_statistics(cls) -> dict:
        """
        Returns the number of executions available in each benchmark tier.
        Useful for the dataset selector on the dashboard.
        """
        try:
            client = bigquery.Client(project=cls.PROJECT_ID)

            query = f"""
                SELECT
                    JSON_VALUE(analysis, '$.dataset_tier') AS dataset_tier,
                    COUNT(*) AS execution_count
                FROM `{cls.TABLE_PATH}`
                GROUP BY dataset_tier
                ORDER BY dataset_tier
            """

            query_job = client.query(query)

            stats = {
                "level1": 0,
                "level2": 0,
                "level3": 0
            }

            for row in query_job.result():
                if row.dataset_tier:
                    stats[row.dataset_tier] = row.execution_count

            return stats

        except Exception as e:
            logger.error(f"🚨 Dataset statistics query failed: {str(e)}")
            return {
                "level1": 0,
                "level2": 0,
                "level3": 0
            }
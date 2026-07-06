from datetime import datetime
import math
import collections
import uuid
from fastapi import FastAPI, HTTPException, Header, status, Query
from pydantic import BaseModel
from typing import List, Dict, Any, Optional
from dotenv import load_dotenv
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from fastapi import Request 
import logging
from storage.bigquery_storage import BigQueryStorage
from parsers.parser import parse_lines
from normalizers.normalizer import ClaudeNormalizer  
from detectors.detector import (
    RapidFileEnumerationDetector, 
    SecretAccessDetector, 
    RepeatedTargetReadDetector, 
    RetryLoopDetector
)
from intelligence.analyzer import AgentIntelligenceAnalyzer
from views.markdown_view import MarkdownViewGenerator
from storage.gcs_storage import GCSStorage

load_dotenv()

app = FastAPI(
    title="ObserverModel Core Governance Engine",
    description="Deterministic FinOps and Security compliance microservice...",
    version="1.0.0"
)
logger = logging.getLogger(__name__)

templates = Jinja2Templates(directory="templates")

# State Registry Buffer (Telemetry Streaming Layer Context)
ACTIVE_SESSIONS = collections.defaultdict(list)

class LinePayload(BaseModel):
    session_id: str
    raw_line: str

class FinalizePayload(BaseModel):
    session_id: str

class BatchTracePayload(BaseModel):
    session_id: str
    events: List[str]

class AnalyzeScenarioPayload(BaseModel):
    scenario: str

PRICING = {
    "input_per_1k":      0.003,
    "output_per_1k":     0.015,
    "cache_read_per_1k": 0.0003,
}

DEMO_SCENARIOS = {
    "healthy": "data/claude/test-file.jsonl",
    "retrieval_inefficiency": "data/claude/test-file.jsonl",
    "tool_failure": "data/claude/test-file.jsonl",
    "security": "data/claude/test-file.jsonl",
    "complex": "data/claude/test-file.jsonl"
}

def _calc_cost(input_tok: int, output_tok: int, cache_read: int = 0) -> float:
    """Calculates granular session costs based on token telemetry metrics."""
    return (
        (input_tok  / 1000) * PRICING["input_per_1k"] +
        (output_tok / 1000) * PRICING["output_per_1k"] +
        (cache_read / 1000) * PRICING["cache_read_per_1k"]
    )

def _compile_execution_analysis(session_id: str, session_buffer: List[str]) -> Dict[str, Any]:
    # 💎 Review Item 7: Monolithic state preserved entirely untouched for hackathon deployment stability
    dicts = parse_lines(session_buffer)
    events = [ClaudeNormalizer.normalize_record(r) for r in dicts]
    
    read_count = sum(1 for e in events if getattr(e, "event_type", "").name == "FILE_READ" or getattr(e, "action_type", "").upper() == "READ")
    write_count = sum(1 for e in events if getattr(e, "event_type", "").name == "FILE_WRITE" or getattr(e, "action_type", "").upper() == "WRITE")
    bash_count = sum(1 for e in events if getattr(e, "event_type", "").name == "COMMAND_EXEC" or getattr(e, "action_type", "").upper() == "BASH")
    
    total_input = sum(e.input_tokens for e in events)
    total_output = sum(e.output_tokens for e in events)
    total_cache = sum(e.cache_read_tokens for e in events)
    current_cost = _calc_cost(total_input, total_output, total_cache)
    
    final_findings = []
    final_findings.extend(RetryLoopDetector.analyze(events))
    final_findings.extend(SecretAccessDetector.analyze(events))
    final_findings.extend(RepeatedTargetReadDetector.analyze(events))
    final_findings.extend(RapidFileEnumerationDetector.analyze(events))
    
    total_waste_tokens = sum(f.tokens_burned for f in final_findings)
    wasted_cost = _calc_cost(total_waste_tokens, 0)
    
    total_retry_incidents = sum(f.count for f in final_findings if f.detector_name == "RetryLoopDetector")
    total_repeated_reads = sum(f.count for f in final_findings if f.detector_name == "RepeatedTargetReadDetector")
    total_enum_bursts = sum(f.count for f in final_findings if f.detector_name == "RapidFileEnumerationDetector")
    total_secret_mutations = sum(f.count for f in final_findings if f.detector_name == "SecretAccessDetector")
    
    behavior_counts = [
        {"type": "Retry Loop", "count": sum(1 for f in final_findings if f.detector_name == "RetryLoopDetector")},
        {"type": "Repeated Target Read", "count": sum(1 for f in final_findings if f.detector_name == "RepeatedTargetReadDetector")},
        {"type": "Rapid File Enumeration", "count": sum(1 for f in final_findings if f.detector_name == "RapidFileEnumerationDetector")},
        {"type": "Protected Config Mutation", "count": sum(1 for f in final_findings if f.detector_name == "SecretAccessDetector")}
    ]

    base_penalty = 0
    if total_secret_mutations > 0:
        base_penalty += 30
    if total_retry_incidents > 0:
        base_penalty += 20

    volume_penalty = 0
    if total_repeated_reads > 0:
        volume_penalty += 15 * math.log2(total_repeated_reads + 1)
    if total_enum_bursts > 0:
        volume_penalty += 8 * math.log2(total_enum_bursts + 1)

    total_penalty = base_penalty + volume_penalty
    efficiency_score = max(0, round(100 - total_penalty))
    
    if efficiency_score >= 85:
        health_status = "🟢 OPTIMIZED"
    elif efficiency_score >= 50:
        health_status = "🟡 INEFFICIENT RUNTIME"
    else:
        health_status = "🔴 CRITICAL BUDGET DRAIN"

    has_high_risk = any(f.severity in ("HIGH", "CRITICAL") for f in final_findings)
    if has_high_risk and efficiency_score >= 85:
        health_status = "🟡 REVIEW REQUIRED (High-Severity Incidents Tracked)"
    
    enriched_findings = AgentIntelligenceAnalyzer.enrich_findings(final_findings)
    
    root_causes = []
    recommendations = []
    for idx, finding in enumerate(enriched_findings):
        ai_payload = getattr(finding, "structured_intelligence", None)
        priority = "MEDIUM"
        confidence = "HIGH"
        expected_impact = "Stabilizes runtime memory footprint metrics."
        
        if finding.detector_name == "RetryLoopDetector":
            priority = "CRITICAL"
            expected_impact = "Reduces failed executions and runaway token bills."
        elif finding.detector_name == "SecretAccessDetector":
            priority = "HIGH"
            expected_impact = "Enforces infrastructure permission boundaries."
        elif finding.detector_name == "RepeatedTargetReadDetector":
            priority = "LOW"
            expected_impact = "Optimizes context window ingestion overhead."

        if ai_payload:
            root_causes.append({
                "behavior_type": finding.detector_name,
                "target": finding.target,
                "fault_classification": ai_payload["root_cause"]["fault_classification"],
                "observed_behavior": ai_payload["root_cause"]["observed_behavior"],
                "potential_impact": ai_payload["root_cause"]["potential_impact"],
                "root_cause_diagnosis": ai_payload["root_cause"]["root_cause_diagnosis"],
                "evidence": finding.evidence
            })
            recommendations.append({
                "id": f"REC-00{idx + 1}",
                "remediation_strategy": ai_payload["recommendation"]["remediation_strategy"],
                "estimated_fix_time_minutes": ai_payload["recommendation"]["estimated_fix_time_minutes"],
                "decision_intelligence": {"priority": priority, "confidence": confidence, "expected_impact": expected_impact}
            })
        else:
            root_causes.append({
                "behavior_type": finding.detector_name,
                "target": finding.target,
                "fault_classification": "RESOURCE_DRAIN",
                "observed_behavior": "Anomalous operation sequence tracked on code workspace structure.",
                "potential_impact": "Unoptimized execution activity potentially generating token consumption overhead.",
                "root_cause_diagnosis": "AI Analyzer bypassed. Evaluated via local deterministic metadata patterns.",
                "evidence": finding.evidence
            })
            recommendations.append({
                "id": f"REC-00{idx + 1}",
                "remediation_strategy": "Audit execution history variables on the targeted resource space.",
                "estimated_fix_time_minutes": 15,
                "decision_intelligence": {"priority": priority, "confidence": "HIGH", "expected_impact": expected_impact}
            })

    return {
        "status": "completed",
        "session_id": session_id,
        "generated_at": datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC"),
        "execution_summary": {
            "total_cost": round(current_cost, 4),
            "wasted_cost": round(wasted_cost, 4),
            "monthly_projection": round((wasted_cost * 50 * 30), 2),
            "efficiency_score": efficiency_score,
            "health_status": health_status,
            "resource_ledger": {
                "read_operations": read_count,
                "write_operations": write_count,
                "bash_commands": bash_count
            }
        },
        "behaviors": behavior_counts,
        "root_causes": root_causes,
        "recommendations": recommendations
    }

# ==========================================
# 🟢 CRITICAL INFRASTRUCTURE REPL PROBES (INFRA UPGRADE)
# ==========================================

@app.get("/")
async def home():
    return RedirectResponse(url="/dashboard")

@app.get("/health", status_code=status.HTTP_200_OK)
async def get_infrastructure_health_check():
    """
    Cloud Infrastructure Verification Probe.
    Used by Cloud Run service configurations and system operational alerts.
    """
    return {
        "status": "healthy",
        "service": "ObserverModel Core Governance Engine",
        "version": "1.0.0",
        "timestamp": datetime.utcnow().isoformat()
    }

# ==========================================
# RUNTIME STREAMING & INGESTION MANAGEMENT ROUTERS (SDK TARGETS)
# ==========================================

@app.get("/dashboard", response_class=HTMLResponse)
async def serve_engineering_dashboard(request: Request):
    """Renders and serves the single-page engineering platform monitor UI."""
    return templates.TemplateResponse(request=request, name="dashboard.html")

@app.post("/api/v1/session/start")
async def start_session():
    session_id = str(uuid.uuid4())[:8]
    ACTIVE_SESSIONS[session_id] = []
    return {"session_id": session_id, "status": "initialized"}

@app.post("/api/v1/telemetry/stream")
async def stream_telemetry_line(payload: LinePayload):
    if payload.session_id not in ACTIVE_SESSIONS:
        raise HTTPException(status_code=404, detail="Active governance session not found.")
    
    session_buffer = ACTIVE_SESSIONS[payload.session_id]
    session_buffer.append(payload.raw_line)
    
    try:
        dicts = parse_lines(session_buffer)
        events = [ClaudeNormalizer.normalize_record(r) for r in dicts]
        
        total_input = sum(e.input_tokens for e in events)
        total_output = sum(e.output_tokens for e in events)
        total_cache = sum(e.cache_read_tokens for e in events)
        current_cost = _calc_cost(total_input, total_output, total_cache)
        
        findings = []
        findings.extend(SecretAccessDetector.analyze(events))
        findings.extend(RetryLoopDetector.analyze(events))
        
        latest_alert = findings[-1].business_label if findings else None
        
        return {
            "status": "processing",
            "current_cost": round(current_cost, 4),
            "total_events_synchronized": len(events),
            "triggered_alert": latest_alert
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}

@app.post("/api/v1/session/finalize")
async def finalize_session(payload: FinalizePayload):
    if payload.session_id not in ACTIVE_SESSIONS:
        raise HTTPException(status_code=404, detail="Active governance session not found.")
        
    session_buffer = ACTIVE_SESSIONS.pop(payload.session_id)
    
    try:
        canonical_analysis_object = _compile_execution_analysis(payload.session_id, session_buffer)
        
        report_markdown_presentation = MarkdownViewGenerator.render(canonical_analysis_object)
        report_gcs_blob = GCSStorage.upload_audit_report(payload.session_id, report_markdown_presentation)
        telemetry_gcs_blob = GCSStorage.upload_raw_telemetry(payload.session_id, session_buffer)

        BigQueryStorage.save(
            canonical_analysis_object=canonical_analysis_object,
            report_path=report_gcs_blob,
            telemetry_path=telemetry_gcs_blob
        )
        
        return {
            "data": canonical_analysis_object,
            "report_markdown": report_markdown_presentation
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Pipeline rendering failed: {str(e)}")

@app.post("/api/v1/session/analyze-batch")
async def analyze_batch_session(
    payload: BatchTracePayload,
    x_dataset_tier: str = Header(default="live")
):
    try:
        canonical_analysis_object = _compile_execution_analysis(payload.session_id, payload.events)
        canonical_analysis_object["dataset_tier"] = x_dataset_tier
        
        report_markdown = MarkdownViewGenerator.render(canonical_analysis_object)
        
        report_gcs_blob = GCSStorage.upload_audit_report(payload.session_id, report_markdown)
        telemetry_gcs_blob = GCSStorage.upload_raw_telemetry(payload.session_id, payload.events)

        BigQueryStorage.save(
            canonical_analysis_object=canonical_analysis_object,
            report_path=report_gcs_blob,
            telemetry_path=telemetry_gcs_blob
        )
        
        return {
            "status": "success",
            "session_id": payload.session_id,
            "dataset_tier": x_dataset_tier,
            "message": "Execution Analysis Object processed natively and persisted perfectly."
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Engine historical batch pipeline crash: {str(e)}")

# ==========================================
# PRIMARY PARAMETERIZED CONSOLIDATED CORE CORE API
# ==========================================

@app.get("/api/v1/dashboard/dataset")
async def get_dashboard_dataset(tier: Optional[str] = Query(None)):
    """
    Consolidated Single-Pass API Engine.
    Aggregates full operations matrices, analytics graphs, timeline traces,
    and fleet footprint counts into a fast, transactional single response block.
    """
    try:
        # 💎 Review Item 1: Passing the upscaled log threshold down to the storage engine layer natively
        # 💎 Review Item 5: BigQueryStorage now combines overview, behaviors, trends, recent(limit=10), and dataset_statistics data
        raw_dataset = BigQueryStorage.get_combined_dashboard_data(limit=10, tier=tier)
        
        # Enforce analytical boundary clamping on global counters
        overview = raw_dataset.get("overview", {})
        raw_score = overview.get("avg_efficiency", 100.0)
        clamped_score = max(0.0, min(float(raw_score), 100.0))
        
        if clamped_score >= 90:
            health_label, health_status = "🟢 Optimal", "optimal"
        elif clamped_score >= 75:
            health_label, health_status = "🟡 Warning", "warning"
        else:
            health_label, health_status = "🔴 Critical", "critical"
            
        overview["avg_efficiency"] = clamped_score
        overview["health_label"] = health_label
        overview["health_status"] = health_status
        raw_dataset["overview"] = overview

        return {
            "status": "success",
            "generated_at": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
            "data": raw_dataset
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to aggregate warehouse dataset payload: {str(e)}")

@app.get("/api/v1/executions/{session_id}")
async def get_execution_details(session_id: str):
    """Returns the full canonical analysis object for a specific runtime session trace."""
    data = BigQueryStorage.get_execution_by_id(session_id)
    if not data:
        raise HTTPException(status_code=404, detail=f"Execution session {session_id} not found.")
    return {"status": "success", "data": data}

@app.get("/api/v1/dashboard/download/{session_id}")
async def get_secure_download_link(session_id: str):
    """Experience Layer: Generates time-limited cryptographic GCS object resource leases."""
    try:
        execution_record = BigQueryStorage.get_execution_by_id(session_id)
        if not execution_record:
            raise HTTPException(status_code=404, detail="Execution session record not found in warehouse.")
            
        report_blob = execution_record.get("report_gcs_path", "")
        telemetry_blob = execution_record.get("telemetry_gcs_path", "")
        
        if not report_blob:
            raise HTTPException(status_code=404, detail="Cloud Storage report artifact not tracked for this session.")

        return {
            "session_id": session_id,
            "download_links": {
                "executive_report_md": GCSStorage.generate_secure_download_url(report_blob),
                "raw_telemetry_jsonl": GCSStorage.generate_secure_download_url(telemetry_blob)
            }
        }
    except HTTPException as he:
        raise he
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to compile cloud lease: {str(e)}")

@app.post("/api/v1/analyze")
async def analyze_demo_scenario(payload: AnalyzeScenarioPayload):
    """
    Sandbox Simulator Engine

    Executes one predefined telemetry scenario through the
    exact same production pipeline used by live executions.
    """

    scenario_path = DEMO_SCENARIOS.get(payload.scenario)

    if scenario_path is None:
        raise HTTPException(
            status_code=400,
            detail="Unknown simulation scenario."
        )

    try:
        session_buffer = []

        with open(scenario_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    session_buffer.append(line)

        session_id = str(uuid.uuid4())[:8]

        # Run the exact ObserverModel production pipeline
        canonical_analysis_object = _compile_execution_analysis(
            session_id,
            session_buffer
        )

        canonical_analysis_object["dataset_tier"] = "live"

        report_markdown = MarkdownViewGenerator.render(
            canonical_analysis_object
        )

        telemetry_blob = GCSStorage.upload_raw_telemetry(
            session_id,
            session_buffer
        )

        report_blob = GCSStorage.upload_audit_report(
            session_id,
            report_markdown
        )

        saved = BigQueryStorage.save(
            canonical_analysis_object=canonical_analysis_object,
            report_path=report_blob,
            telemetry_path=telemetry_blob
        )

        if not saved:
            raise HTTPException(
                status_code=500,
                detail="Failed to persist execution into BigQuery."
            )

        return {
            "status": "success",
            "session_id": session_id,
            "message": "Sandbox execution completed successfully.",
            "analysis": canonical_analysis_object
        }

    except FileNotFoundError:
        raise HTTPException(
            status_code=404,
            detail=f"Scenario file not found: {scenario_path}"
        )

    except Exception as e:
        logger.exception("Sandbox simulator execution failed.")
        raise HTTPException(
            status_code=500,
            detail=str(e)
        )

# ==========================================
# DEVELOPER DIAGNOSTIC INTERFACE ROLES (DEBUG ONLY)
# ==========================================

# 💎 Review Item 4: Section renamed cleanly to reflect diagnostic tracking status boundaries
# 💎 Review Items 2 & 3: Maintained purely for manual verification benchmarks (Post-hackathon removal targets)

@app.get("/api/v1/dashboard/overview")
async def get_overview_metrics(tier: Optional[str] = None):
    metrics = BigQueryStorage.get_dashboard_overview(tier=tier)
    return {"status": "success", "data": metrics}

@app.get("/api/v1/dashboard/recent")
async def get_recent_widget_feed(tier: Optional[str] = None):
    recent_data = BigQueryStorage.get_dashboard_recent(limit=10, tier=tier)
    return {"status": "success", "count": len(recent_data), "data": recent_data}

@app.get("/api/v1/executions")
async def list_executions():
    try:
        data = BigQueryStorage.get_all_executions()
        return {"status": "success", "count": len(data), "data": data}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to retrieve logs: {str(e)}")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host="127.0.0.1", port=8000, reload=True)
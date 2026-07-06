import os
import json
import logging
from typing import List, Literal
from pydantic import BaseModel, Field
from models.models import DetectionFinding

logger = logging.getLogger(__name__)

# --- OBSERVERMODEL 2.0 DATA FACTORY SCHEMAS ---

class RootCauseAnalysis(BaseModel):
    fault_classification: Literal["ENVIRONMENT_FAULT", "MODEL_HALLUCINATION", "COMPLIANCE_VIOLATION", "RESOURCE_DRAIN"] = Field(
        description="The categorization of the core system fault or behavioral anomaly."
    )
    observed_behavior: str = Field(description="Deterministic summary of what the detector flagged.")
    potential_impact: str = Field(description="Operational or financial risks if this behavior continues.")
    root_cause_diagnosis: str = Field(description="Deep engineering diagnosis explaining why the failure happened.")

class DecisionIntelligence(BaseModel):
    priority: Literal["HIGH", "MEDIUM", "LOW"] = Field(description="Urgency ranking for scheduling a fix.")
    confidence: Literal["HIGH", "MEDIUM", "LOW"] = Field(description="Certainty level of the AI diagnostic engine.")
    expected_impact: str = Field(description="The operational benefit obtained once this fix is applied.")

class RecommendationEngine(BaseModel):
    remediation_strategy: str = Field(
        description="The architectural strategy or prompt optimization change required to fix the issue."
    )
    estimated_fix_time_minutes: int = Field(description="Approximate developer minutes needed to apply the fix.")


class AIAnalysisResponse(BaseModel):
    """The Master JSON Architecture payload enforced at the Gemini SDK layer."""
    root_cause: RootCauseAnalysis
    recommendation: RecommendationEngine


class AgentIntelligenceAnalyzer:
    """
    Orchestrates the AI Intelligence Layer. Takes compressed findings from detectors,
    queries Gemini via structured JSON outputs, and enriches findings in-place.
    """
    @staticmethod
    def enrich_findings(findings: List[DetectionFinding]) -> List[DetectionFinding]:
        if not findings:
            return findings

        # 1. Grab Groq API Key validation checkpoints
        api_key = os.getenv("GROQ_API_KEY")
        if not api_key:
            logger.warning("GROQ_API_KEY not found in environment. Skipping AI enrichment and falling back.")
            return findings

        print(f"Passing {len(findings)} compressed anomalies to Groq AI Intelligence Layer...")

        try:
            from groq import Groq
            client = Groq(api_key=api_key)
        except ImportError:
            logger.error("groq SDK not installed. Run 'pip install groq'. Falling back.")
            return findings

        for finding in findings:
            if finding.detector_name == "SecretAccessDetector" and "created/modified" in "".join(finding.evidence):
                finding.business_label = "Protected Configuration Modification"

            prompt_context = {
                "detector_name": finding.detector_name,
                "business_label": finding.business_label,
                "impact_target": finding.target,
                "incident_count": finding.count,
                "forensic_evidence": finding.evidence
            }

            # Build a strict instruction system to maintain your model schemas without native response_schema props
            system_instruction = (
                "You are an expert platform engineering diagnostic interpreter specializing in LLM application telemetry.\n"
                "CRITICAL INSTRUCTION: You must interpret already-validated findings. All statements must be traceable to supplied findings.\n\n"
                "You MUST respond with a single JSON object matching this exact Pydantic schema structure perfectly:\n"
                "{\n"
                "  \"root_cause\": {\n"
                "    \"fault_classification\": \"ENVIRONMENT_FAULT\",\n"
                "    \"root_cause_diagnosis\": \"Detailed analysis text string\",\n"
                "    \"observed_behavior\": \"Text describing the observed behaviors\",\n"
                "    \"potential_impact\": \"Text describing the blast radius or system impact\"\n"
                "  },\n"
                "  \"recommendation\": {\n"
                "    \"remediation_strategy\": \"Actionable terminal command or strategy string\",\n"
                "    \"estimated_fix_time_minutes\": 15\n"
                "  }\n"
                "}\n\n"
                "Note: fault_classification MUST be exactly one of these literal values: 'ENVIRONMENT_FAULT', 'MODEL_HALLUCINATION', 'COMPLIANCE_VIOLATION', or 'RESOURCE_DRAIN'."
            )

            try:
                # [Your existing client.chat.completions.create execution block stays exactly the same]
                completion = client.chat.completions.create(
                    model="llama-3.3-70b-versatile",
                    messages=[
                        {"role": "system", "content": system_instruction},
                        {"role": "user", "content": f"Interpret this telemetry footprint profile:\n{json.dumps(prompt_context)}"}
                    ],
                    temperature=0.1,
                    response_format={"type": "json_object"}
                )

                raw_json_response = completion.choices[0].message.content
                ai_data = AIAnalysisResponse.model_validate_json(raw_json_response)
                
                fault_category = ai_data.root_cause.fault_classification
                if finding.detector_name == "RapidFileEnumerationDetector" and fault_category == "ENVIRONMENT_FAULT":
                    fault_category = "RESOURCE_DRAIN"

                finding.root_cause = ai_data.root_cause.root_cause_diagnosis
                finding.remediation_command = ai_data.recommendation.remediation_strategy
                finding.fault_classification = fault_category
                finding.structured_intelligence = ai_data.model_dump()

            except Exception as e:
                logger.error(f"⚠️ Groq live enrichment failed for {finding.detector_name}: {str(e)}. Injecting robust fallback schema.")
                
                finding.root_cause = f"Automated trace anomaly window flag triggered by {finding.detector_name}."
                finding.remediation_command = "Review iteration thresholds, restrict path boundaries, and apply backoff logic."
                finding.fault_classification = "RESOURCE_DRAIN"
                
                finding.structured_intelligence = {
                    "root_cause": {
                        "fault_classification": "RESOURCE_DRAIN",
                        "root_cause_diagnosis": finding.root_cause,
                        "observed_behavior": f"High frequency operations detected hitting system target boundaries: {finding.target}.",
                        "potential_impact": "Severe platform performance delays, system overhead, or token rate exhaustion anomalies."
                    },
                    "recommendation": {
                        "remediation_strategy": finding.remediation_command,
                        "estimated_fix_time_minutes": 20
                    }
                }

        return findings
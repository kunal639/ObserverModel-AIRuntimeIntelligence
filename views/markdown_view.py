# views/markdown_view.py

from datetime import datetime


class MarkdownViewGenerator:
    """
    Experience & Delivery Layer:
    Renders the canonical Execution Analysis Object into an executive-ready
    Markdown audit report.
    """

    @staticmethod
    def render(analysis: dict) -> str:
        summary = analysis["execution_summary"]
        ledger = summary["resource_ledger"]
        timestamp = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")

        total_cost = summary["total_cost"]
        wasted_cost = summary["wasted_cost"]
        waste_percent = int((wasted_cost / total_cost) * 100) if total_cost else 0
        efficiency_score = summary["efficiency_score"]
        health_status = summary["health_status"]

        md = [
            "# 💼 AGENT RUNTIME COST & RISK AUDIT REPORT",
            f"**Generated:** `{timestamp}` | **Behavioral Efficiency Score:** `{efficiency_score}/100`",
            "> **📋 Metric Calculation Formula:** Score calculates structural breaches via fixed linear cuts (Config Breach: -30, Retry Loop: -20) combined with logarithmic dampening on volumetric operation footprints.\n",
            "---",
            "## Section 1 — Executive Summary",
            "```text",
            f"Audited session cost:      ${total_cost:.3f}",
            f"Audited waste footprint:   ${wasted_cost:.3f} ({waste_percent}% of session cost)",
            f"Monthly projection:        ${summary['monthly_projection']:.2f} wasted at 50 sessions/day",
            "```",
            "---",
            "## Section 2 — Technical Findings",
            "### 2.1 Budget & Efficiency Telemetry",
            f"### Runtime Health Status: `{health_status}`",
            "",
            "| Observed Anomaly Pattern | Target Count |",
            "| :--- | :---: |"
        ]

        for behavior in analysis["behaviors"]:
            md.append(
                f"| **{behavior['type']}** | `{behavior['count']}` |"
            )

        md.extend([
            "",
            "### 2.2 Resource Allocation Ledger",
            f"* 📥 **Context Gathering (`READ`):** `{ledger['read_operations']}` operations.",
            f"* 💾 **State Modifications (`WRITE`):** `{ledger['write_operations']}` operations.",
            f"* ⚙️ **Runtime Execution (`BASH`):** `{ledger['bash_commands']}` commands.",
            "---",
            "### 2.3 Deep Diagnostic Root Causes"
        ])

        if not analysis["root_causes"]:
            md.append(
                "✅ **No system anomalies identified within this execution window.**"
            )
        else:
            for idx, rc in enumerate(analysis["root_causes"], 1):
                md.append(f"#### [{idx}] Anomaly Detected: `{rc['behavior_type']}`")
                md.append(f"* **Impact Target:** `{rc['target']}`")
                md.append(f"* **Classification:** `{rc['fault_classification']}`")
                md.append(f"* **AI Root Cause Diagnosis:** {rc['root_cause_diagnosis']}")
                md.append("* **Forensic Evidence Gathered:**")

                for line in rc["evidence"]:
                    md.append(f"  - `{line}`")

                md.append("")

        md.append("---")
        md.append("### 2.4 Recommended Action Items & Decision Intelligence")

        if not analysis["recommendations"]:
            md.append(
                "⚡ **No corrective actions required.** Agent runtime is within parameters."
            )
        else:
            for rec in analysis["recommendations"]:
                di = rec["decision_intelligence"]

                md.append(f"#### Recommendation {rec['id']}")
                md.append(f"> **Action Item:** {rec['remediation_strategy']}")
                md.append(
                    f"* **Priority:** `{di['priority']}` | **Engine Confidence:** `{di['confidence']}`"
                )
                md.append(
                    f"* **Expected System Impact:** {di['expected_impact']}"
                )
                md.append(
                    f"* **Estimated Fix Window:** `{rec['estimated_fix_time_minutes']} developer minutes`"
                )
                md.append("")

        final_markdown_text = "\n".join(md)

        return final_markdown_text
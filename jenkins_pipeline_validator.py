#!/usr/bin/env python3
"""
Jenkins Pipeline Validator
--------------------------
Connects to Jenkins via REST API to audit pipeline health:
- Detects stuck, failing, or long-running builds
- Compares build durations against configured thresholds
- Sends Slack alerts and email digests
- Generates CSV and JSON audit reports

Author: Prashansa Srivastava
"""

import argparse
import csv
import json
import logging
import os
import smtplib
import time
from datetime import datetime, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

import requests
import yaml

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler("jenkins_validator.log"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Config loader
# ---------------------------------------------------------------------------
def load_config(config_path: str) -> dict:
    with open(config_path, "r") as f:
        config = yaml.safe_load(f)
    logger.info(f"Config loaded from {config_path}")
    return config


# ---------------------------------------------------------------------------
# Jenkins API client
# ---------------------------------------------------------------------------
class JenkinsClient:
    def __init__(self, config: dict):
        self.base_url = config["jenkins"]["url"].rstrip("/")
        self.user = config["jenkins"]["user"]
        self.token = config["jenkins"]["api_token"]
        self.session = requests.Session()
        self.session.auth = (self.user, self.token)
        self.session.headers.update({"Accept": "application/json"})
        self.timeout = config["jenkins"].get("timeout_seconds", 15)

    def _get(self, path: str) -> dict:
        url = f"{self.base_url}{path}"
        resp = self.session.get(url, timeout=self.timeout)
        resp.raise_for_status()
        return resp.json()

    def get_all_jobs(self) -> list:
        data = self._get("/api/json?tree=jobs[name,url,color]")
        return data.get("jobs", [])

    def get_job_builds(self, job_name: str) -> list:
        path = f"/job/{job_name}/api/json?tree=builds[number,result,duration,timestamp,building,displayName]{{0,10}}"
        try:
            data = self._get(path)
            return data.get("builds", [])
        except Exception as e:
            logger.warning(f"Could not fetch builds for {job_name}: {e}")
            return []

    def get_last_build(self, job_name: str) -> dict:
        try:
            return self._get(f"/job/{job_name}/lastBuild/api/json")
        except Exception:
            return {}


# ---------------------------------------------------------------------------
# Analyser
# ---------------------------------------------------------------------------
class PipelineAnalyser:
    def __init__(self, config: dict, client: JenkinsClient):
        self.config = config
        self.client = client
        self.thresholds = config.get("thresholds", {})
        self.max_duration_minutes = self.thresholds.get("max_duration_minutes", 30)
        self.max_consecutive_failures = self.thresholds.get("max_consecutive_failures", 3)
        self.stuck_build_minutes = self.thresholds.get("stuck_build_minutes", 60)
        self.watched_jobs = config.get("watched_jobs", [])

    def _ms_to_minutes(self, ms: int) -> float:
        return round(ms / 60000, 2)

    def _is_stuck(self, build: dict) -> bool:
        if not build.get("building"):
            return False
        started_ms = build.get("timestamp", 0)
        now_ms = int(time.time() * 1000)
        elapsed_minutes = (now_ms - started_ms) / 60000
        return elapsed_minutes > self.stuck_build_minutes

    def analyse_job(self, job_name: str) -> dict:
        builds = self.client.get_job_builds(job_name)
        last_build = self.client.get_last_build(job_name)

        if not builds:
            return {
                "job": job_name,
                "status": "NO_BUILDS",
                "issues": [],
                "last_build_number": None,
                "last_result": None,
                "last_duration_minutes": None,
                "consecutive_failures": 0,
                "stuck": False,
            }

        issues = []
        consecutive_failures = 0

        for build in builds:
            if build.get("result") == "FAILURE":
                consecutive_failures += 1
            else:
                break

        if consecutive_failures >= self.max_consecutive_failures:
            issues.append(f"CONSECUTIVE_FAILURES:{consecutive_failures}")

        last_duration = self._ms_to_minutes(last_build.get("duration", 0))
        if last_duration > self.max_duration_minutes:
            issues.append(f"SLOW_BUILD:{last_duration}min")

        stuck = self._is_stuck(last_build)
        if stuck:
            issues.append("STUCK_BUILD")

        last_result = last_build.get("result") or ("BUILDING" if last_build.get("building") else "UNKNOWN")

        overall_status = "HEALTHY" if not issues else "UNHEALTHY"

        return {
            "job": job_name,
            "status": overall_status,
            "issues": issues,
            "last_build_number": last_build.get("number"),
            "last_result": last_result,
            "last_duration_minutes": last_duration,
            "consecutive_failures": consecutive_failures,
            "stuck": stuck,
        }

    def run(self) -> list:
        if self.watched_jobs:
            job_names = self.watched_jobs
            logger.info(f"Analysing {len(job_names)} watched jobs")
        else:
            all_jobs = self.client.get_all_jobs()
            job_names = [j["name"] for j in all_jobs]
            logger.info(f"Analysing all {len(job_names)} jobs on Jenkins")

        results = []
        for name in job_names:
            logger.info(f"  → Checking: {name}")
            result = self.analyse_job(name)
            results.append(result)

        return results


# ---------------------------------------------------------------------------
# Reporter
# ---------------------------------------------------------------------------
class Reporter:
    def __init__(self, config: dict, results: list, output_dir: str, dry_run: bool = False):
        self.config = config
        self.results = results
        self.output_dir = Path(output_dir)
        self.dry_run = dry_run
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H-%M-%S")
        self.unhealthy = [r for r in results if r["status"] == "UNHEALTHY"]

    # ---- CSV ---------------------------------------------------------------
    def save_csv(self):
        path = self.output_dir / f"pipeline_report_{self.timestamp}.csv"
        fields = ["job", "status", "last_result", "last_build_number",
                  "last_duration_minutes", "consecutive_failures", "stuck", "issues"]
        with open(path, "w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            for r in self.results:
                row = {k: r.get(k) for k in fields}
                row["issues"] = " | ".join(r.get("issues", []))
                writer.writerow(row)
        logger.info(f"CSV report saved: {path}")
        return path

    # ---- JSON --------------------------------------------------------------
    def save_json(self):
        path = self.output_dir / f"pipeline_report_{self.timestamp}.json"
        payload = {
            "generated_at": self.timestamp,
            "total_jobs": len(self.results),
            "healthy": len(self.results) - len(self.unhealthy),
            "unhealthy": len(self.unhealthy),
            "jobs": self.results,
        }
        with open(path, "w") as f:
            json.dump(payload, f, indent=2)
        logger.info(f"JSON report saved: {path}")
        return path

    # ---- Slack -------------------------------------------------------------
    def send_slack(self):
        webhook = self.config.get("slack", {}).get("webhook_url", "")
        if not webhook:
            logger.warning("Slack webhook not configured — skipping")
            return

        healthy_count = len(self.results) - len(self.unhealthy)
        icon = "✅" if not self.unhealthy else "🚨"

        lines = [
            f"{icon} *Jenkins Pipeline Audit — {self.timestamp} UTC*",
            f"   Total Pipelines : {len(self.results)}",
            f"   Healthy         : {healthy_count}",
            f"   Unhealthy       : {len(self.unhealthy)}",
        ]

        if self.unhealthy:
            lines.append("\n⚠️ *Pipelines Requiring Attention:*")
            for r in self.unhealthy:
                issues_str = " | ".join(r["issues"])
                lines.append(f"   • `{r['job']}` — {issues_str}")

        message = {"text": "\n".join(lines)}

        if self.dry_run:
            logger.info(f"[DRY-RUN] Slack message:\n{json.dumps(message, indent=2)}")
            return

        try:
            resp = requests.post(webhook, json=message, timeout=10)
            resp.raise_for_status()
            logger.info("Slack alert sent successfully")
        except Exception as e:
            logger.error(f"Slack send failed: {e}")

    # ---- Email -------------------------------------------------------------
    def send_email(self):
        email_cfg = self.config.get("email", {})
        if not email_cfg.get("smtp_host"):
            logger.warning("Email not configured — skipping")
            return

        healthy_count = len(self.results) - len(self.unhealthy)

        rows = ""
        for r in self.results:
            colour = "#d4edda" if r["status"] == "HEALTHY" else "#f8d7da"
            issues_str = "<br>".join(r["issues"]) if r["issues"] else "—"
            rows += f"""
            <tr style="background:{colour}">
                <td>{r['job']}</td>
                <td>{r['status']}</td>
                <td>{r['last_result'] or '—'}</td>
                <td>{r['last_duration_minutes']} min</td>
                <td>{r['consecutive_failures']}</td>
                <td>{issues_str}</td>
            </tr>"""

        html = f"""
        <html><body>
        <h2>Jenkins Pipeline Audit — {self.timestamp} UTC</h2>
        <p>Total: <b>{len(self.results)}</b> | Healthy: <b>{healthy_count}</b> | Unhealthy: <b>{len(self.unhealthy)}</b></p>
        <table border="1" cellpadding="6" cellspacing="0" style="border-collapse:collapse;font-family:monospace;font-size:13px">
            <tr style="background:#343a40;color:#fff">
                <th>Job</th><th>Status</th><th>Last Result</th>
                <th>Duration</th><th>Consec. Failures</th><th>Issues</th>
            </tr>
            {rows}
        </table>
        </body></html>"""

        msg = MIMEMultipart("alternative")
        msg["Subject"] = f"Jenkins Pipeline Audit — {self.timestamp}"
        msg["From"] = email_cfg["sender"]
        msg["To"] = email_cfg["recipient"]
        msg.attach(MIMEText(html, "html"))

        if self.dry_run:
            logger.info("[DRY-RUN] Email would be sent to: " + email_cfg["recipient"])
            return

        try:
            with smtplib.SMTP_SSL(email_cfg["smtp_host"], email_cfg.get("smtp_port", 465)) as server:
                server.login(email_cfg["sender"], email_cfg["password"])
                server.sendmail(email_cfg["sender"], email_cfg["recipient"], msg.as_string())
            logger.info("Email report sent successfully")
        except Exception as e:
            logger.error(f"Email send failed: {e}")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
def parse_args():
    parser = argparse.ArgumentParser(description="Jenkins Pipeline Validator")
    parser.add_argument("--config", default="config.yaml", help="Path to config file")
    parser.add_argument("--output", default="reports", help="Output directory for reports")
    parser.add_argument("--slack", action="store_true", help="Send Slack alert")
    parser.add_argument("--email", action="store_true", help="Send email report")
    parser.add_argument("--dry-run", action="store_true", help="Run without sending notifications")
    return parser.parse_args()


def main():
    args = parse_args()
    config = load_config(args.config)

    client = JenkinsClient(config)
    analyser = PipelineAnalyser(config, client)

    logger.info("Starting Jenkins Pipeline Validator...")
    results = analyser.run()

    reporter = Reporter(config, results, args.output, dry_run=args.dry_run)
    reporter.save_csv()
    reporter.save_json()

    if args.slack:
        reporter.send_slack()
    if args.email:
        reporter.send_email()

    unhealthy = [r for r in results if r["status"] == "UNHEALTHY"]
    logger.info(f"Done — {len(results)} jobs checked, {len(unhealthy)} unhealthy")

    if unhealthy:
        logger.warning("Unhealthy pipelines detected:")
        for r in unhealthy:
            logger.warning(f"  {r['job']} → {' | '.join(r['issues'])}")


if __name__ == "__main__":
    main()

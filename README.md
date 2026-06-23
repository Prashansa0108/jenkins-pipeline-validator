# Jenkins Pipeline Validator

A production-grade Python automation tool that audits Jenkins pipeline health across all jobs — detecting stuck builds, consecutive failures, and slow pipelines — and delivers alerts via Slack or email.

Built from real-world experience managing CI/CD pipelines for 50+ microservices across Dev, QA, Staging, and Production environments.

---

## Problem It Solves

In large CI/CD environments, pipeline failures are often noticed too late:

- Stuck builds block release trains for hours before anyone notices
- Consecutive failures go undetected until a release window is missed
- Slow pipelines compound deployment delays across multiple services
- There is no consolidated view of pipeline health across all jobs

This tool automates continuous pipeline auditing — runs as a Jenkins post-build step, standalone cron job, or CI/CD stage — and surfaces issues instantly via Slack or email before they impact releases.

---

## Features

- Connects to Jenkins via REST API using API token authentication
- Detects stuck builds (in-progress builds exceeding a configured time threshold)
- Flags jobs with consecutive failures beyond a configurable threshold
- Identifies slow builds exceeding expected duration baselines
- Supports watching specific jobs or scanning the entire Jenkins instance
- Generates timestamped CSV and JSON audit reports
- Sends formatted Slack alerts with per-job issue detail
- Sends colour-coded HTML email digests
- Dry-run mode for testing without sending notifications
- Fully configurable via `config.yaml`

---

## Tech Stack

| Tool | Purpose |
|------|---------|
| Python 3.9+ | Core scripting |
| `requests` | Jenkins REST API + Slack webhook |
| `pyyaml` | Configuration management |
| `smtplib` | Email delivery |
| `csv` / `json` | Structured report output |
| Jenkins REST API | Pipeline data source |

---

## Project Structure

```
jenkins-pipeline-validator/
├── jenkins_pipeline_validator.py   # Main script
├── config.yaml                     # Jenkins, threshold, and notification config
├── requirements.txt                # Python dependencies
├── reports/                        # Auto-created — stores CSV and JSON reports
└── jenkins_validator.log           # Auto-created — execution log
```

---

## Setup

### Prerequisites

- Python 3.9+
- Jenkins instance accessible via HTTP/HTTPS
- Jenkins API token (Jenkins → Your User → Configure → API Token)

### Installation

```bash
git clone https://github.com/Prashansa0108/jenkins-pipeline-validator.git
cd jenkins-pipeline-validator
pip install -r requirements.txt
```

### Configuration

Edit `config.yaml`:

```yaml
jenkins:
  url: "http://your-jenkins-host:8080"
  user: "your-username"
  api_token: "your-api-token"

watched_jobs:
  - payment-service-pipeline
  - auth-service-pipeline

thresholds:
  max_duration_minutes: 30
  max_consecutive_failures: 3
  stuck_build_minutes: 60

slack:
  webhook_url: "https://hooks.slack.com/services/YOUR/WEBHOOK/URL"

email:
  smtp_host: "smtp.gmail.com"
  smtp_port: 465
  sender: "devops@yourdomain.com"
  password: "your_app_password"
  recipient: "team@yourdomain.com"
```

---

## Usage

### Basic run (reports only)

```bash
python jenkins_pipeline_validator.py
```

### Scan all jobs (not just watched_jobs)

Remove all entries from `watched_jobs` in `config.yaml` — the tool will scan every job on the Jenkins instance.

### With Slack notification

```bash
python jenkins_pipeline_validator.py --slack
```

### With email notification

```bash
python jenkins_pipeline_validator.py --email
```

### Dry run (no notifications sent)

```bash
python jenkins_pipeline_validator.py --dry-run --slack
```

### Custom config and output path

```bash
python jenkins_pipeline_validator.py --config /path/to/config.yaml --output /path/to/reports
```

---

## Sample Output

### Slack Alert

```
🚨 Jenkins Pipeline Audit — 2025-11-14 09:15:42 UTC
   Total Pipelines : 12
   Healthy         : 9
   Unhealthy       : 3

⚠️ Pipelines Requiring Attention:
   • `payment-service-pipeline` — CONSECUTIVE_FAILURES:4
   • `eks-deployment-pipeline` — STUCK_BUILD
   • `auth-service-pipeline` — SLOW_BUILD:47.3min
```

### CSV Report

| job | status | last_result | last_duration_minutes | consecutive_failures | issues |
|-----|--------|-------------|----------------------|---------------------|--------|
| payment-service-pipeline | UNHEALTHY | FAILURE | 12.4 | 4 | CONSECUTIVE_FAILURES:4 |
| eks-deployment-pipeline | UNHEALTHY | BUILDING | 0.0 | 0 | STUCK_BUILD |
| auth-service-pipeline | UNHEALTHY | SUCCESS | 47.3 | 0 | SLOW_BUILD:47.3min |
| notification-service-pipeline | HEALTHY | SUCCESS | 8.2 | 0 | — |

---

## CI/CD Integration

Add as a post-deployment audit stage in a Jenkins pipeline:

```groovy
stage('Pipeline Health Audit') {
    steps {
        sh '''
            pip install -r requirements.txt
            python jenkins_pipeline_validator.py --slack --output reports/
        '''
    }
    post {
        always {
            archiveArtifacts artifacts: 'reports/*.csv', fingerprint: true
        }
    }
}
```

Or schedule as a cron job for continuous monitoring:

```bash
# Run every 15 minutes
*/15 * * * * cd /opt/jenkins-validator && python jenkins_pipeline_validator.py --slack
```

---

## Real-World Use Case

This tool was built to solve a visibility gap across a multi-team CI/CD platform managing 40+ Jenkins pipelines for a payments microservices platform. Prior to automation, stuck builds would block release queues for 2–3 hours before being noticed manually. Continuous automated auditing reduced pipeline-related release delays and gave teams a consistent, timestamped audit trail of pipeline health across every release cycle.

---

## Author

**Prashansa Srivastava**  
Senior DevOps Engineer — 9.5+ years  
[LinkedIn](https://www.linkedin.com/in/prashansa-srivastava-8206b0b2/)

# WireFall MLOps: Automated Model Drift Detection & Retraining Pipeline

## 1. Overview & Architecture

In production web security, user traffic patterns and API schemas evolve constantly. **WireFall** employs a fine-tuned **DistilBERT Masked Language Model (MLM)** to detect zero-day HTTP anomalies by measuring structural reconstruction loss.

When application developers release new endpoints, parameters, or JSON structures, the baseline reconstruction loss on legitimate traffic increases, leading to **Concept Drift** and false positives.

To solve this autonomously, WireFall integrates **Apache Airflow** to orchestrate an end-to-end **Continuous MLOps Feedback Loop**:

```mermaid
graph TD
    A[Step 1: Extract Rolling 7-Day Losses from MongoDB] --> B[Step 2: Statistical Drift Test KS-Test & PSI]
    B --> C{Significant Drift Detected?}
    
    C -->|No Drift: PSI < 0.1| D[Log Stable Metrics to DB & Complete]
    
    C -->|Drift Detected: PSI > 0.2| E[Step 3: Extract Clean Benign Traffic Sample]
    E --> F[Step 4: Automated PyTorch MLM Fine-Tuning Task]
    F --> G[Step 5: Quality Gate: Benchmark Validation Suite]
    G -->|Accuracy > 98% & FP = 0%| H[Step 6: Zero-Downtime Webhook Hot-Swap]
    G -->|Failed Validation| I[Send Alert & Keep Active Model]
    H --> J[FastAPI Reloads Weights in Memory]
```

---

## 2. Statistical Drift Detection Mathematical Mechanics

Instead of blind periodic retraining (which wastes cloud GPU/CPU compute), Airflow calculates statistical drift between **Baseline Training Errors** ($E_{\text{base}}$) and **Recent Production Losses** ($E_{\text{prod}}$):

### 1. Population Stability Index (PSI)
Measures how much the reconstruction loss distribution has shifted across $K=10$ percentile bins:

$$\text{PSI} = \sum_{k=1}^{K} \Big( \text{Actual}_k - \text{Expected}_k \Big) \times \ln\left(\frac{\text{Actual}_k}{\text{Expected}_k}\right)$$

* **$\text{PSI} < 0.10$**: Stable (No drift detected).
* **$0.10 \le \text{PSI} \le 0.20$**: Moderate shift (Warning).
* **$\text{PSI} > 0.20$**: Significant drift (Triggers automated retraining).

### 2. Two-Sample Kolmogorov-Smirnov Test (KS-Test)
Evaluates if production error samples originate from the baseline cumulative distribution function:

$$D = \sup_x |F_{\text{base}}(x) - F_{\text{prod}}(x)|$$

If $p\text{-value} < 0.01$ and $\text{PSI} > 0.10$, the distribution has statistically diverged.

---

## 3. The 5-Stage Airflow DAG Workflow

The DAG is defined in [`pipelines/dags/model_drift_retraining_dag.py`](file:///media/kavinder/hdd/ARSH_ARNABI/wirefall_deploy/pipelines/dags/model_drift_retraining_dag.py):

| Task ID | Operator | Responsibility |
| :--- | :--- | :--- |
| **`check_model_drift`** | `PythonOperator` | Queries MongoDB `waf_db.logs`, extracts recent 500 reconstruction loss scores, and calculates KS-Test and PSI. |
| **`branch_on_drift`** | `BranchPythonOperator` | Evaluates drift metrics: branches to `retrain_and_validate_model` if drift detected, or `log_stable_metrics` if healthy. |
| **`retrain_and_validate_model`**| `PythonOperator` | Gathers clean benign requests (`action_taken == "ALLOW"`), mixes with golden anchor samples, fine-tunes DistilBERT MLM, and evaluates validation benchmarks. |
| **`hot_swap_production_model`** | `PythonOperator` | Dispatches an HTTP `POST` webhook to `wirefall-api:8001/admin/reload-model` to hot-swap model weights in memory with zero downtime. |
| **`log_stable_metrics`** | `PythonOperator` | Emits telemetry confirming loss distribution stability. |

---

## 4. Safety Guardrails & Validation Gate

Before any candidate model checkpoint is promoted to production, it must pass strict safety assertion tests in `validate_candidate_model()`:

1. **Zero False Positives**: Candidate model is evaluated on 500 benign baseline queries (`/search?query=wireless+headphones`, `/api/v1/cart`, etc.). Must achieve **0% False Positive Rate** (Loss $< 15.0$).
2. **High True Positive Recall**: Evaluated against explicit zero-day attack payloads (SQLi, XSS, Path Traversal, RCE). Must achieve **$>98\%$ Detection Rate** (Loss $> 12.0$).
3. **Catastrophic Forgetting Prevention**: Training corpus combines **80% fresh production traffic** with **20% golden anchor samples** to preserve foundational HTTP syntax representations.

---

## 5. Zero-Downtime Hot-Swap API

FastAPI exposes dedicated administrative endpoints in [`api/routes/admin.py`](file:///media/kavinder/hdd/ARSH_ARNABI/wirefall_deploy/api/routes/admin.py):

### 1. Hot-Reload Model Weights
```http
POST /admin/reload-model HTTP/1.1
Host: 20.196.201.53:8001
Content-Type: application/json

{
  "checkpoint_path": "./model/checkpoints/distilbert_http_mlm_drift_20260825_201500"
}
```

**Response (`200 OK`)**:
```json
{
  "status": "success",
  "message": "Model hot-reloaded successfully with zero downtime.",
  "active_model_path": "./model/checkpoints/distilbert_http_mlm_drift_20260825_201500",
  "train_stats": {
    "mean_error": 0.0412,
    "std_error": 0.0195,
    "threshold_percentile": 15.0,
    "active_model_path": "./model/checkpoints/distilbert_http_mlm_drift_20260825_201500"
  }
}
```

### 2. On-Demand Drift Inspection
```http
POST /admin/check-drift HTTP/1.1
Host: 20.196.201.53:8001
```

**Response (`200 OK`)**:
```json
{
  "drift_detected": false,
  "psi": 0.0412,
  "ks_stat": 0.0821,
  "p_value": 0.4215,
  "baseline_mean_loss": 0.0398,
  "current_mean_loss": 0.0425,
  "sample_count": 500,
  "status": "STABLE"
}
```

---

## 6. How to Run and Monitor Airflow

### 1. Launch Services via Docker Compose
```bash
docker compose -f infrastructure/docker-compose.yml up -d
```

### 2. Access Airflow Web UI
* **URL**: `http://localhost:8080` (or `http://20.196.201.53:8080`)
* **Default Login Credentials**: Found in Airflow container startup logs:
  ```bash
  docker logs wirefall-airflow-1 | grep "Admin user"
  ```

### 3. Trigger DAG Manually via CLI
```bash
docker exec -it wirefall-airflow-1 airflow dags trigger mlops_model_drift_and_retrain
```

### 4. Check Task Execution State
```bash
docker exec -it wirefall-airflow-1 airflow tasks states-for-dag-run mlops_model_drift_and_retrain <DAG_RUN_ID>
```

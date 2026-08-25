import logging
import os
import requests
from datetime import datetime, timedelta
from airflow import DAG
from airflow.operators.python import PythonOperator, BranchPythonOperator
from pymongo import MongoClient

from inference.drift_detector import (
    detect_reconstruction_drift,
    fine_tune_distilbert_mlm,
    validate_candidate_model,
)

logger = logging.getLogger("airflow.task")

MONGO_URI = os.getenv("MONGO_URI", "mongodb://mongo:27017/waf_db")
API_BASE_URL = os.getenv("API_BASE_URL", "http://wirefall-api:8001")


def check_for_model_drift(**context):
    """Task 1: Extract rolling reconstruction errors from MongoDB and compute statistical drift."""
    client = MongoClient(MONGO_URI)
    db = client.get_default_database()
    collection = db["logs"]

    cursor = collection.find(
        {"reconstruction_error": {"$exists": True}},
        {"reconstruction_error": 1, "_id": 0},
    ).sort("timestamp", -1).limit(500)

    recent_errors = [doc["reconstruction_error"] for doc in cursor if "reconstruction_error" in doc]
    logger.info(f"Retrieved {len(recent_errors)} recent reconstruction loss samples from MongoDB.")

    drift_report = detect_reconstruction_drift(recent_errors)
    logger.info(f"Drift Analysis Result: {drift_report}")

    ti = context["ti"]
    ti.xcom_push(key="drift_report", value=drift_report)
    ti.xcom_push(key="drift_detected", value=drift_report.get("drift_detected", False))


def branch_on_drift_decision(**context):
    """Task 2: Branch based on statistical drift detection result."""
    ti = context["ti"]
    drift_detected = ti.xcom_pull(key="drift_detected", task_ids="check_model_drift")
    if drift_detected:
        logger.warning("Significant model drift detected! Routing to automated retraining pipeline.")
        return "retrain_and_validate_model"
    else:
        logger.info("Model loss distribution is stable. No retraining required.")
        return "log_stable_metrics"


def retrain_and_validate_model(**context):
    """Task 3: Extract fresh benign logs, fine-tune DistilBERT MLM, and run quality gate validation."""
    client = MongoClient(MONGO_URI)
    db = client.get_default_database()
    collection = db["logs"]

    cursor = collection.find(
        {"action_taken": "ALLOW"},
        {"method": 1, "path": 1, "headers": 1, "body": 1, "_id": 0}
    ).sort("timestamp", -1).limit(300)

    benign_docs = list(cursor)
    training_corpus = []

    for doc in benign_docs:
        m = doc.get("method", "GET")
        p = doc.get("path", "/")
        h = " ".join([f"{k}: {v}" for k, v in doc.get("headers", {}).items()][:3])
        b = str(doc.get("body", ""))[:100]
        sample = f"<request_method> {m} <request_path> {p} <request_headers> {h} <request_body> {b}"
        training_corpus.append(sample)

    anchor_samples = [
        "<request_method> GET <request_path> /api/v1/products <request_headers> Host: localhost <request_body> ",
        "<request_method> POST <request_path> /api/v1/cart <request_headers> Content-Type: application/json <request_body> {\"id\": 1}",
    ]
    training_corpus.extend(anchor_samples * 5)

    timestamp_str = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    output_checkpoint = f"./model/checkpoints/distilbert_http_mlm_drift_{timestamp_str}"

    logger.info(f"Starting automated PyTorch fine-tuning with {len(training_corpus)} samples...")
    checkpoint_dir = fine_tune_distilbert_mlm(
        corpus_texts=training_corpus,
        output_dir=output_checkpoint,
        epochs=2,
        batch_size=4,
        lr=2e-5,
    )

    logger.info(f"Evaluating candidate model at {checkpoint_dir}...")
    validation_report = validate_candidate_model(checkpoint_dir)
    logger.info(f"Validation Report: {validation_report}")

    if not validation_report.get("passed", False):
        raise ValueError(f"Candidate model failed safety validation gate: {validation_report}")

    ti = context["ti"]
    ti.xcom_push(key="new_checkpoint_path", value=checkpoint_dir)


def hot_swap_model_in_production(**context):
    """Task 4: Dispatch webhook to FastAPI to reload weights in-memory with zero downtime."""
    ti = context["ti"]
    new_checkpoint = ti.xcom_pull(key="new_checkpoint_path", task_ids="retrain_and_validate_model")
    if not new_checkpoint:
        raise ValueError("No new checkpoint path provided by upstream retraining task.")

    logger.info(f"Triggering zero-downtime hot-swap webhook at {API_BASE_URL}/admin/reload-model...")
    response = requests.post(
        f"{API_BASE_URL}/admin/reload-model",
        json={"checkpoint_path": new_checkpoint},
        timeout=15,
    )

    if response.status_code != 200:
        raise RuntimeError(f"Hot-swap webhook failed with status {response.status_code}: {response.text}")

    logger.info(f"Successfully hot-reloaded model in production: {response.json()}")


def log_stable_metrics(**context):
    """Task 5: Record healthy drift telemetry."""
    ti = context["ti"]
    report = ti.xcom_pull(key="drift_report", task_ids="check_model_drift")
    logger.info(f"WAF Model Drift Monitor: All distributions stable. Report: {report}")


default_args = {
    "owner": "mlops_security",
    "depends_on_past": False,
    "email_on_failure": False,
    "retries": 1,
    "retry_delay": timedelta(minutes=3),
}

with DAG(
    dag_id="mlops_model_drift_and_retrain",
    default_args=default_args,
    description="Autonomous model drift detection, fine-tuning, validation, and hot-swap pipeline",
    schedule_interval="@daily",
    start_date=datetime(2026, 1, 1),
    catchup=False,
    tags=["mlops", "waf", "distilbert", "retraining"],
) as dag:

    check_drift_task = PythonOperator(
        task_id="check_model_drift",
        python_callable=check_for_model_drift,
        provide_context=True,
    )

    branch_task = BranchPythonOperator(
        task_id="branch_on_drift",
        python_callable=branch_on_drift_decision,
        provide_context=True,
    )

    retrain_task = PythonOperator(
        task_id="retrain_and_validate_model",
        python_callable=retrain_and_validate_model,
        provide_context=True,
    )

    hot_swap_task = PythonOperator(
        task_id="hot_swap_production_model",
        python_callable=hot_swap_model_in_production,
        provide_context=True,
    )

    stable_task = PythonOperator(
        task_id="log_stable_metrics",
        python_callable=log_stable_metrics,
        provide_context=True,
    )

    check_drift_task >> branch_task
    branch_task >> retrain_task >> hot_swap_task
    branch_task >> stable_task

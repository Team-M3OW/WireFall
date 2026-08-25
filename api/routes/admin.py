import logging
from typing import Optional
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from api.services.database import get_db
from inference.drift_detector import detect_reconstruction_drift
from inference.model import model_instance

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/admin", tags=["Admin & MLOps"])


class ReloadModelRequest(BaseModel):
    checkpoint_path: Optional[str] = None


@router.get("/model-info")
async def get_model_info():
    """Retrieve active ML model status, device, and baseline stats."""
    return {
        "loaded": model_instance.loaded,
        "device": str(model_instance.device),
        "train_stats": model_instance.train_stats,
    }


@router.post("/reload-model")
async def reload_model(payload: ReloadModelRequest):
    """Hot-reload model weights in-memory with zero service downtime."""
    target_path = payload.checkpoint_path
    logger.info(f"Admin request to reload model from: {target_path or 'default settings'}")
    
    success = model_instance.load(target_path)
    if not success:
        raise HTTPException(
            status_code=500, detail=f"Failed to load checkpoint from {target_path}"
        )

    return {
        "status": "success",
        "message": "Model hot-reloaded successfully with zero downtime.",
        "active_model_path": model_instance.train_stats.get("active_model_path"),
        "train_stats": model_instance.train_stats,
    }


@router.post("/check-drift")
async def check_drift():
    """Evaluate statistical drift against MongoDB production logs."""
    db = get_db()
    if db is None:
        raise HTTPException(status_code=503, detail="MongoDB not connected")

    cursor = db["logs"].find(
        {"reconstruction_error": {"$exists": True}},
        {"reconstruction_error": 1, "_id": 0},
    ).sort("timestamp", -1).limit(500)

    recent_errors = [doc["reconstruction_error"] for doc in cursor if "reconstruction_error" in doc]

    drift_report = detect_reconstruction_drift(recent_errors)
    return drift_report

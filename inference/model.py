import joblib
import numpy as np
import torch
from transformers import DistilBertForMaskedLM, DistilBertTokenizer

from api.config import settings


class AnomalyModel:
    def __init__(self):
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        self.tokenizer = None
        self.model = None
        self.scaler = None
        self.iforest = None
        self.train_stats = None
        self.loaded = False

    def load(self, checkpoint_path: str | None = None):
        try:
            target_path = checkpoint_path or settings.model_path
            self.tokenizer = DistilBertTokenizer.from_pretrained(target_path)
            self.model = DistilBertForMaskedLM.from_pretrained(target_path)
            if len(self.tokenizer) != self.model.config.vocab_size:
                self.model.resize_token_embeddings(len(self.tokenizer))
            self.model.to(self.device)
            self.model.eval()

            self.scaler = joblib.load(settings.scaler_path)
            self.iforest = joblib.load(settings.iforest_path)
            train_data = np.load(settings.train_features_path, allow_pickle=True).item()
            self.train_stats = {
                "mean_error": float(train_data["errors"].mean()),
                "std_error": float(train_data["errors"].std()),
                "threshold_percentile": float(np.percentile(train_data["errors"], 95)),
                "active_model_path": target_path,
            }
            self.loaded = True
            return True
        except Exception:
            self.loaded = False
            return False

    def to_device(self, tensor):
        return tensor.to(self.device)


model_instance = AnomalyModel()

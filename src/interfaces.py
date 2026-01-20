from abc import ABC, abstractmethod
from typing import Dict, Any, Optional, Tuple

class IDatabase(ABC):
    @abstractmethod
    def save_invoice(self, data: Dict):
        pass
    
    @abstractmethod
    def log_failure(self, mongo_id: str, error_msg: str):
        pass

class IScout(ABC):
    @abstractmethod
    def extract_text(self, file_url_or_path: str) -> Tuple[str, bytes]:
        """Returns (raw_text, file_bytes)"""
        pass

class ILLMClient(ABC):
    @abstractmethod
    def generate_json(self, prompt: str, context: str) -> Dict:
        pass

# --- NEW: Interface for your Repair Agent ---
class IRepairAgent(ABC):
    @abstractmethod
    def repair(self, parsed_json: Dict) -> Dict:
        """Takes raw JSON, validates against Vector DB, and returns fixed JSON"""
        pass
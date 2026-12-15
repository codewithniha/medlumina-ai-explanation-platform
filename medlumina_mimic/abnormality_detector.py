from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass
class DetectedAbnormality:
    """One screened disease's full detection record -- everything
    findings_characterizer.py needs, kept as one object per disease
    rather than several parallel dicts."""
    disease: str
    positive_prob: float
    threshold: float
    method: str
    predicted_positive: bool
    ctr: Optional[float] = None
    regions: List[dict] = field(default_factory=list)  # find_biomarker_regions() output, largest-first
    status: str = ""          # trust.py status: present / possible / not_detected / not_assessed ("" = legacy)
    validated: bool = False

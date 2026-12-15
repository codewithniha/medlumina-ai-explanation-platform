PROB_THRESHOLD = 0.50
REGION_THRESHOLD = 0.50
MIN_REGION_FRACTION = 0.0015
SIZE_BUCKETS = [
    (0.015, "small"),
    (0.06, "moderate"),
    (float("inf"), "large / extensive"),
]
CONFIDENCE_TIERS = [
    (0.65, "borderline"),
    (0.80, "probable"),
    (1.01, "high-confidence"),   # upper bound > 1.0 so a prob of exactly 1.0 still matches
]
URGENT_DISEASES = {"pneumothorax"}
DEFAULT_OUT_DIR = "outputs"

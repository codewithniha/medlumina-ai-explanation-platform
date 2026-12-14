import pandas as pd

NEGATION_CUES = ("no ", "not ", "without ", "free of ", "no evidence of ", "no acute ", "absence of ", "no focal ", "unremarkable for ", "negative for ")

def has_positive_mention(text, keyword):
    text = text.lower()
    sentences = text.split(".")
    for sentence in sentences:
        if keyword in sentence:
            if not any(neg in sentence for neg in NEGATION_CUES):
                return True
    return False

df = pd.read_csv(r"F:\archive\indiana_reports.csv").dropna(subset=["findings"])
df["combined"] = df["findings"] + " " + df["impression"].fillna("")
positive = df[df["combined"].apply(lambda t: has_positive_mention(t, "pneumonia"))]
print(positive[["uid", "findings", "impression"]].head(5).to_string())
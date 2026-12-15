"""Read the official metadata and decode images directly into memory."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from PIL import Image
from sklearn.model_selection import GroupShuffleSplit
from torch.utils.data import DataLoader, Dataset
from torchvision import transforms as T

from .preprocessing import letterbox
from .prompts import ALL_DISEASES


ROOT = Path("/data/mimic-cxr-jpg/physionet.org/files/mimic-cxr-jpg/2.1.0")
KEYS = ["subject_id", "study_id", "dicom_id"]
LABELS = {
    "enlarged_cardiomediastinum": "Enlarged Cardiomediastinum",
    "cardiomegaly": "Cardiomegaly",
    "lung_opacity": "Lung Opacity",
    "lung_lesion": "Lung Lesion",
    "edema": "Edema",
    "consolidation": "Consolidation",
    "pneumonia": "Pneumonia",
    "atelectasis": "Atelectasis",
    "pneumothorax": "Pneumothorax",
    "pleural_effusion": "Pleural Effusion",
    "pleural_other": "Pleural Other",
    "fracture": "Fracture",
    "support_devices": "Support Devices",
}
DISEASES = tuple(ALL_DISEASES)
if set(DISEASES) != set(LABELS):
    raise ValueError("The verified prompt registry and CheXpert mapping must agree.")


def image_path(root, subject_id, study_id, dicom_id):
    subject = str(subject_id)
    return root / "files" / f"p{subject[:2]}" / f"p{subject}" / f"s{study_id}" / f"{dicom_id}.jpg"


def assert_disjoint(partitions):
    seen = set()
    for name, frame in partitions.items():
        patients = set(frame["subject_id"])
        if not patients or seen.intersection(patients):
            raise ValueError(f"Empty or overlapping patient partition: {name}")
        seen.update(patients)


def prepare_partitions(root=ROOT, seed=42, selection_fraction=0.15, limit=None, include_test=False):
    root = Path(root)

    def read(kind, columns):
        return pd.read_csv(root / f"mimic-cxr-2.0.0-{kind}.csv.gz", usecols=columns)

    splits = read("split", KEYS + ["split"])
    official = {"train", "validate", "test"}
    if set(splits["split"]) != official or not splits["dicom_id"].is_unique:
        raise ValueError("Unexpected official split values or duplicate image identifiers")
    assert_disjoint({name: splits[splits["split"].eq(name)] for name in official})
    metadata = read("metadata", KEYS + ["ViewPosition"])
    frontal = metadata[metadata["ViewPosition"].isin(["AP", "PA"])]
    images = splits.merge(frontal, on=KEYS, how="inner", validate="one_to_one")
    if len(images) != len(frontal):
        raise ValueError("Some frontal metadata keys do not match the official split file")
    labels = read("chexpert", KEYS[:2] + list(LABELS.values()))
    images = images.merge(
        labels.rename(columns={value: key for key, value in LABELS.items()}),
        on=KEYS[:2], how="left", validate="many_to_one",
    )
    train = images[images["split"].eq("train")]
    fit, select = next(GroupShuffleSplit(
        n_splits=1, test_size=selection_fraction, random_state=seed
    ).split(train, groups=train["subject_id"]))
    frames = {
        "fit": train.iloc[fit],
        "selection": train.iloc[select],
        "calibration": images[images["split"].eq("validate")],
        "test": images[images["split"].eq("test")],
    }
    assert_disjoint(frames)
    # Limit the diagnostic to development data. Do not open test JPGs.
    if limit is not None or not include_test:
        frames = {name: frame for name, frame in frames.items() if name != "test"}
    partitions, summary = {}, {}
    for name, frame in frames.items():
        ordered = frame.sample(frac=1, random_state=seed) if limit is not None else frame
        keep, paths = [], []
        checked = 0
        for index, subject, study, dicom in ordered[KEYS].itertuples():
            path = image_path(root, subject, study, dicom)
            checked += 1
            if path.is_file():
                keep.append(index)
                paths.append(path)
                if limit is not None and len(keep) == limit:
                    break
        available = frame.loc[keep].copy().reset_index(drop=True)
        available["path"] = paths
        partitions[name] = available
        summary[name] = {
            "frontal_rows": len(frame), "paths_checked": checked,
            "available": len(paths), "missing": checked - len(paths),
            "patients": int(available["subject_id"].nunique()),
        }
    assert_disjoint(partitions)
    return partitions, summary


def decode(image):
    if isinstance(image, Image.Image):
        gray = image.convert("L")
    else:
        with Image.open(image) as source:
            gray = source.convert("L")
    low, high = gray.getextrema()
    if 0 < high - low < 255:
        gray = gray.point([max(0, min(255, int(255 * (v - low) / (high - low)))) for v in range(256)])
    return gray


@dataclass
class Preprocess:
    transform: object
    augment: object = None

    def __call__(self, gray):
        padded = letterbox(gray, fill=0)
        if self.augment is not None:
            padded = self.augment(padded)
        return self.transform(padded)


def preprocessing(augment=False):
    from health_multimodal.image.data.transforms import create_chest_xray_transform_for_inference

    transform = create_chest_xray_transform_for_inference(resize=512, center_crop_size=448)
    # Small geometry changes preserve laterality. Repeatability is limited to the
    # same worker count and execution order.
    affine = T.RandomAffine(
        degrees=4, translate=(0.025, 0.025), scale=(0.97, 1.03),
        interpolation=T.InterpolationMode.BILINEAR, fill=0,
    ) if augment else None
    return Preprocess(transform, affine)


class XrayDataset(Dataset):
    def __init__(self, frame, transform):
        self.paths = frame["path"].tolist()
        self.targets = torch.tensor(frame[list(DISEASES)].to_numpy(dtype=np.float32))
        self.groups = torch.tensor(frame["subject_id"].to_numpy(dtype=np.int64))
        self.transform = transform

    def __len__(self):
        return len(self.paths)

    def __getitem__(self, index):
        try:
            image = decode(self.paths[index])
        except PermissionError:
            raise
        except (OSError, Image.DecompressionBombError):
            return None
        return self.transform(image), self.targets[index], self.groups[index], index


def collate_images(samples):
    valid = [sample for sample in samples if sample is not None]
    if not valid:
        return None, len(samples)
    return torch.utils.data.default_collate(valid), len(samples) - len(valid)


def loader(dataset, *, batch_size, workers, device, shuffle=False, image=True, seed=42):
    return DataLoader(
        dataset, batch_size=batch_size, shuffle=shuffle, num_workers=workers,
        persistent_workers=workers > 0, pin_memory=device.type == "cuda",
        collate_fn=collate_images if image else None,
        generator=torch.Generator().manual_seed(seed),
    )

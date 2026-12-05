import hashlib
import io

import numpy as np
from sklearn.datasets import make_moons
from sklearn.model_selection import train_test_split

from .tree import dump


class Dataset:
    def __init__(self, root, name, splits):
        self.root = root
        self.name = name
        self._data = {}
        manifest = {"name": name, "seed": 1729, "features": ["moon_x", "moon_y", "wide_noise"],
                    "splits": {}}
        root.mkdir(parents=True)
        for split, arrays in splits.items():
            buffer = io.BytesIO()
            np.savez_compressed(buffer, **arrays)
            blob = buffer.getvalue()
            self._data[split] = blob
            manifest["splits"][split] = {
                "rows": len(arrays["y"]), "sha256": hashlib.sha256(blob).hexdigest()
            }
            if split == "train":
                (root / f"{split}.npz").write_bytes(blob)
        dump(root / "dataset_manifest.json", manifest)
        self._remaining = None

    def load(self, split):
        with np.load(io.BytesIO(self._data[split]), allow_pickle=False) as data:
            return dict(data)

    def unlock_test(self, node_ids):
        if self._remaining is not None:
            raise RuntimeError("Test comparison was already opened")
        self._remaining = set(node_ids)

    def evaluation(self, split, node_id):
        if split == "test":
            if self._remaining is None or node_id not in self._remaining:
                raise RuntimeError("Test evaluation requires a frozen, unevaluated finalist")
            self._remaining.remove(node_id)
        return self.load(split)

    def archive_splits(self):
        if self._remaining != set():
            raise RuntimeError("Final comparison is still pending")
        for split in ("diag_dev", "select_dev", "test"):
            (self.root / f"{split}.npz").write_bytes(self._data[split])


def build_dataset(root, name):
    if name != "moons":
        raise ValueError(f"Unknown dataset {name!r}. Available dataset: moons")
    x, y = make_moons(n_samples=3600, noise=0.14, random_state=1729)
    rng = np.random.default_rng(1729)
    x = np.column_stack((x, rng.normal(0, 65, len(y))))
    rows = np.arange(len(y))
    train, dev = train_test_split(rows, test_size=0.6, stratify=y, random_state=21)
    diag, remainder = train_test_split(dev, test_size=2/3, stratify=y[dev], random_state=22)
    select, test = train_test_split(remainder, test_size=0.5, stratify=y[remainder], random_state=23)
    return Dataset(root, name, {
        name: {"x": x[ids], "y": y[ids], "row_id": ids}
        for name, ids in zip(("train", "diag_dev", "select_dev", "test"), (train, diag, select, test))
    })


def slice_masks(x, y):
    return {
        "overlap_x": (x[:, 0] >= 0) & (x[:, 0] <= 1),
        "middle_y": (x[:, 1] >= 0) & (x[:, 1] <= 0.5),
        "wide_noise_tail": np.abs(x[:, 2]) >= 65,
        "class_0": y == 0,
        "class_1": y == 1,
    }

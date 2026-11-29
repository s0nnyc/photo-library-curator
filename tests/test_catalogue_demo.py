import hashlib
import io
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

from catalog_server import catalogue_rows, summary, thumbnail
from setup_demo import prepare_demo


def test_base_catalogue_works_when_all_ai_imports_are_blocked(tmp_path):
    project = Path(__file__).resolve().parents[1]
    code = """
import importlib.abc
import sys
from pathlib import Path
class NoAI(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        if fullname.split('.')[0] in {'torch', 'open_clip', 'numpy'}:
            raise ImportError('AI dependency deliberately unavailable')
sys.meta_path.insert(0, NoAI())
sys.path.insert(0, 'scripts')
from setup_demo import prepare_demo
from catalog_server import catalogue_rows, summary, thumbnail, SemanticSearch
root = prepare_demo(Path(sys.argv[1]))
db = root / 'catalogue.db'
assert summary(db)['total'] == 5
assert len(catalogue_rows(db, '', '', 'coffee', 0)) == 2
assert thumbnail(db, 'cat-original.png').startswith(bytes([255, 216]))
try:
    SemanticSearch(db).search('coffee')
except ValueError as error:
    assert 'uv sync --extra vision' in str(error)
else:
    raise AssertionError('AI should explain how to install the vision extra')
"""
    subprocess.run([sys.executable, "-c", code, str(tmp_path / "base")], cwd=project, check=True, capture_output=True, text=True)


def test_demo_filters_metadata_and_read_only_thumbnails(tmp_path):
    root = prepare_demo(tmp_path / "demo with spaces")
    database = root / "catalogue.db"
    before = {p.name: p.read_bytes() for p in (root / "library").iterdir()}
    assert summary(database) == {"total": 5, "images": 5, "videos": 0, "dated": 4, "years": ["2025", "2024"]}
    assert len(catalogue_rows(database, "2024", "image", "CAT", 0)) == 2
    assert catalogue_rows(database, "", "video", "", 0) == []
    assert len(catalogue_rows(database, "", "", "", 4)) == 1
    with Image.open(io.BytesIO(thumbnail(database, "cat-original.png"))) as preview:
        assert preview.width <= 360 and preview.height <= 260
    with pytest.raises(FileNotFoundError):
        thumbnail(database, "../outside.png")
    assert before == {p.name: p.read_bytes() for p in (root / "library").iterdir()}
    assert hashlib.sha256(before["coffee-copy.jpg"]).digest() == hashlib.sha256(before["coffee-original.jpg"]).digest()
    assert before["cat-original.png"] != before["cat-export.png"]
    with Image.open(root / "library" / "cat-original.png") as first, Image.open(root / "library" / "cat-export.png") as second:
        assert first.tobytes() == second.tobytes()
    with pytest.raises(FileExistsError):
        prepare_demo(root)
    assert before == {p.name: p.read_bytes() for p in (root / "library").iterdir()}


def test_review_actions_only_move_disposable_copies_and_log_recovery(tmp_path):
    from apply_cleanup import apply_actions
    from build_ai_cleanup import actions_for_groups, exact_duplicate_groups

    root = prepare_demo(tmp_path / "review")
    with sqlite3.connect(root / "catalogue.db") as connection:
        groups = exact_duplicate_groups(connection, 1, set())
    assert len(groups) == 1
    plan = {"source_root": str(root / "library"), "plan_id": "demo-test", "groups": groups}
    actions = actions_for_groups(groups)
    assert len(actions) == 1
    recovery = root / "recovery"
    run = apply_actions(plan, actions, recovery, execute=False)
    assert not run.exists()
    assert len(list((root / "library").iterdir())) == 5
    apply_actions(plan, actions, recovery, execute=True)
    log = json.loads((run / "undo_log.json").read_text())
    assert len(log["moves"]) == 1
    assert not Path(log["moves"][0]["source"]).exists()
    assert Path(log["moves"][0]["recovery_path"]).read_bytes() == (root / "library" / Path(groups[0]["recommended_keeper"]).name).read_bytes()


def test_cpu_embedding_batch_uses_full_precision_and_normalises_vectors(tmp_path):
    torch = pytest.importorskip("torch")
    pytest.importorskip("open_clip")
    import numpy as np
    from embed_images import EMBEDDING_SCHEMA, save_batch

    class Model:
        def encode_image(self, batch):
            assert batch.device.type == "cpu"
            assert batch.dtype == torch.float32
            return torch.tensor([[3.0, 4.0]])

    with sqlite3.connect(tmp_path / "embeddings.db") as connection:
        connection.executescript(EMBEDDING_SCHEMA)
        assert save_batch(connection, 1, "test", ["photo.png"], [torch.ones(3, 2, 2)], Model(), torch.device("cpu")) == 1
        vector = np.frombuffer(connection.execute("SELECT embedding FROM image_embeddings").fetchone()[0], dtype=np.float32)
        np.testing.assert_allclose(vector, [0.6, 0.8])


def test_windows_loader_restores_real_weights_and_tagged_transforms(tmp_path, monkeypatch):
    torch = pytest.importorskip("torch")
    open_clip = pytest.importorskip("open_clip")
    from safetensors.torch import save_file
    import open_clip.pretrained
    import vision_model

    checkpoint = tmp_path / "tiny.safetensors"
    expected = {"weight": torch.tensor([[0.25, 0.75]]), "bias": torch.tensor([0.5])}
    save_file(expected, checkpoint)
    model = torch.nn.Linear(2, 1)
    train_transform, inference_transform = object(), object()

    def create(name, **kwargs):
        assert name == "ViT-B-32"
        assert kwargs == {"pretrained": "laion2b_s34b_b79k", "load_weights": False}
        return model, train_transform, inference_transform

    monkeypatch.setattr(vision_model.sys, "platform", "win32")
    monkeypatch.setattr(open_clip, "create_model_and_transforms", create)
    monkeypatch.setattr(open_clip.pretrained, "get_pretrained_cfg", lambda *args: {"file": str(checkpoint)})
    monkeypatch.setattr(open_clip.pretrained, "download_pretrained", lambda config: config["file"])
    loaded, train, inference = vision_model.load_model("ViT-B-32", "laion2b_s34b_b79k")
    assert train is train_transform and inference is inference_transform
    for key, tensor in loaded.state_dict().items():
        torch.testing.assert_close(tensor, expected[key])

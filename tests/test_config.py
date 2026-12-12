import pytest
import yaml
from pydantic import ValidationError

from recon.config import load_config

BASE = {"industry": "t", "inputs": {"expected": {"file": "e.csv", "map": {"record_id": "id"}},
                                    "actual": {"file": "a.csv", "map": {"record_id": "id"}}},
        "match": {"keys": ["party"], "amount_tolerance": {"absolute": "1.00", "percent": "0.01"}}}


def write(tmp_path, data):
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump(data))
    return p


def test_shipped_healthcare_config_loads():
    c = load_config("configs/healthcare.yaml")
    assert c.label("short_pay") == "underpayment"


def test_unknown_key_rejected(tmp_path):
    with pytest.raises(ValidationError):
        load_config(write(tmp_path, {**BASE, "surprise": 1}))


def test_float_tolerance_rejected(tmp_path):
    bad = {**BASE, "match": {"keys": ["party"], "amount_tolerance": {"absolute": 1.0, "percent": "0.01"}}}
    with pytest.raises(ValidationError, match="quoted"):
        load_config(write(tmp_path, bad))


def test_unknown_map_field_rejected(tmp_path):
    bad = {**BASE, "inputs": {**BASE["inputs"], "actual": {"file": "a.csv", "map": {"record_id": "id", "colour": "x"}}}}
    with pytest.raises(ValidationError, match="colour"):
        load_config(write(tmp_path, bad))

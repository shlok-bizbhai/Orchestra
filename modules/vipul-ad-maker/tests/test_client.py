import json
import shutil

import pytest

from pipeline.client import ROOT, ClientError, approved, load_client
from tests._client import CLIENT


def test_loads_client():
    c = load_client(CLIENT)
    assert [s["id"] for s in approved(c)] == ["A", "B", "C", "CH", "D"]
    assert c.brand["phone"]


def test_every_script_claim_is_a_fact():
    c = load_client(CLIENT)
    for s in c.scripts:
        assert set(s["claims"]) <= set(c.facts["claims"])


def test_missing_field_names_it(tmp_path):
    dst = tmp_path / "clients" / "x"
    shutil.copytree(f"{ROOT}/clients/{CLIENT}", dst)
    b = json.loads((dst / "brand.json").read_text(encoding="utf-8"))
    del b["phone"]
    (dst / "brand.json").write_text(json.dumps(b), encoding="utf-8")
    with pytest.raises(ClientError, match="brand.json.*phone"):
        load_client("x", root=str(tmp_path))


def test_relative_brand_paths_resolve_to_client_folder(tmp_path):
    import os
    dst = tmp_path / "clients" / "x"
    shutil.copytree(f"{ROOT}/clients/{CLIENT}", dst)
    b = json.loads((dst / "brand.json").read_text(encoding="utf-8"))
    os.makedirs(dst / "res", exist_ok=True)
    shutil.copy(load_client(CLIENT).brand["logo_teal"], dst / "res" / "logo-teal.png")
    b["logo_teal"] = "res/logo-teal.png"
    (dst / "brand.json").write_text(json.dumps(b), encoding="utf-8")
    c = load_client("x", root=str(tmp_path))
    assert os.path.isabs(c.brand["logo_teal"]) and os.path.exists(c.brand["logo_teal"])


def test_template_is_generic():
    import os
    from pipeline.video import TEMPLATE
    assert TEMPLATE.replace("\\", "/").endswith("templates/hyperframes") and os.path.exists(os.path.join(TEMPLATE, "package.json"))

from PIL import Image

from pipeline.client import load_client
from pipeline.images import make_images
from tests._client import CLIENT


def _s(c, k):
    return [s for s in c.scripts if s["id"] == k][0]


def test_sizes(tmp_path):
    c = load_client(CLIENT)
    files = make_images(c, _s(c, "D"), str(tmp_path))
    assert [Image.open(f).size for f in files] == [(1080, 1080), (1080, 1920)]


def test_no_image(tmp_path):
    c = load_client(CLIENT)
    assert make_images(c, _s(c, "CH"), str(tmp_path)) == []

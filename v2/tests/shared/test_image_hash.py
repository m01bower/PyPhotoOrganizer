"""core.shared.image_hash: copies (C2) and similar (L4) make the same pHash, and sharpness is a number."""
from __future__ import annotations

from PIL import Image

from core.copies._hashing import fingerprint
from core.shared import image_hash
from core.similar._hashing import phash_file
from tests.photo_factory import make_photo


def test_import_and_find_similar_agree(tmp_path):
    path = make_photo(tmp_path / "a.jpg", size=(400, 300))
    at_import = fingerprint(path, is_video=False, want_perceptual=True).perceptual_hash
    with Image.open(path) as img:
        direct = image_hash.phash(img.convert("RGB"))
    assert at_import == direct
    assert phash_file(path) is not None
    assert bin(image_hash.to_unsigned(at_import) ^ image_hash.to_unsigned(phash_file(path))).count("1") <= 4


def test_signed_round_trip_and_sharpness(tmp_path):
    for v in (0, 1, (1 << 63), (1 << 64) - 1):
        assert image_hash.to_unsigned(image_hash.to_signed(v)) == v
    assert -(1 << 63) <= image_hash.to_signed((1 << 64) - 1) < 0
    path = make_photo(tmp_path / "s.jpg", size=(300, 200))
    assert isinstance(image_hash.sharpness(path), float)
    assert image_hash.sharpness(None) is None
    bad = tmp_path / "bad.jpg"
    bad.write_bytes(b"not a picture")
    assert image_hash.sharpness(bad) is None

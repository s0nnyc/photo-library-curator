import pytest

from scan_media import date_from_filename, filename_group, media_kind


def test_media_kind_recognises_supported_types() -> None:
    assert media_kind(".HEIC".lower()) == "image"
    assert media_kind(".mov") == "video"
    assert media_kind(".aae") == "sidecar"
    assert media_kind(".dng") == "image"


def test_filename_group_detects_common_sources() -> None:
    assert filename_group("IMG_1234.JPG", "image") == "camera_generated"
    assert filename_group("signal-2025-11-30.jpg", "image") == "messaging_export"
    assert filename_group("IMG_1234.AAE", "sidecar") == "iphone_edit_sidecar"
    assert filename_group("Snímka obrazovky 2022-01-01.png", "image") == "screenshot"


@pytest.mark.parametrize(("name", "expected"), [
    ("IMG-20230805-WA0012.jpg", "2023-08-05T00:00:00"),
    ("20210704_153000.jpg", "2021-07-04T15:30:00"),
    ("PXL_20210704_153000123.jpg", "2021-07-04T15:30:00"),
    ("WhatsApp Image 2023-08-05 at 10.11.12.jpg", "2023-08-05T10:11:12"),
    ("signal-2025-11-30-101112.jpg", "2025-11-30T10:11:12"),
    ("IMG_1234.jpg", None),
    ("20211399.jpg", None),
    ("20990101.jpg", None),
    ("1202107041.jpg", None),
])
def test_date_from_filename(name: str, expected: str | None) -> None:
    assert date_from_filename(name) == expected

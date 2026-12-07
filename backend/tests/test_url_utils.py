import pytest

from app.enums import SourceType
from app.services.url_utils import detect_source_type, normalize_url


@pytest.mark.parametrize("url,expected", [
    ("https://www.youtube.com/@SSCOfficial", SourceType.youtube),
    ("https://youtube.com/channel/UCabc123", SourceType.youtube),
    ("https://www.youtube.com/c/SomeChannel", SourceType.youtube),
    ("https://youtu.be/abc", SourceType.youtube),
    ("https://example.gov.in/notice.PDF", SourceType.pdf),
    ("https://example.gov.in/files/notice.pdf?download=1", SourceType.pdf),
    ("https://ssc.gov.in/", SourceType.webpage),
    ("https://example.gov.in/recruitment", SourceType.webpage),
])
def test_detect_source_type(url, expected):
    assert detect_source_type(url) == expected


def test_normalize_adds_scheme_lowercases_and_strips_noise():
    assert normalize_url("SSC.gov.in/Jobs/?utm_source=x&page=2#top") == "https://ssc.gov.in/Jobs?page=2"
    assert normalize_url("https://a.gov.in") == "https://a.gov.in/"
    assert normalize_url("https://a.gov.in/x/") == normalize_url("https://a.gov.in/x")


@pytest.mark.parametrize("bad", ["", "   ", "not a url", "ftp://a.gov.in/x", "localhost", "https://"])
def test_normalize_rejects_bad(bad):
    with pytest.raises(ValueError):
        normalize_url(bad)

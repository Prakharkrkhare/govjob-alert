from app.services.bulk import parse_bulk


def test_plain_lines_comments_and_invalid():
    rows = parse_bulk("https://a.gov.in/x\n\n# comment\nb.gov.in/y\nnot a url\n")
    assert [r.url for r in rows] == ["https://a.gov.in/x", "https://b.gov.in/y", None]
    assert rows[2].error


def test_positional_columns_with_keywords():
    (r,) = parse_bulk("https://a.gov.in/x, My Label, Clerk; Engineer|clerk")
    assert r.label == "My Label"
    assert r.keywords == ["clerk", "engineer"]


def test_header_csv_roundtrip_ignores_extra_columns():
    text = "url,label,keywords,type,active\nhttps://a.gov.in/x,Lbl,jr;sr,webpage,True\n"
    (r,) = parse_bulk(text)
    assert (r.url, r.label, r.keywords) == ("https://a.gov.in/x", "Lbl", ["jr", "sr"])

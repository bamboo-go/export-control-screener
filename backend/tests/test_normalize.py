import pytest

from app.screening.normalize import normalize_country, normalize_identifier, normalize_name


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("Example Dynamics Co., Ltd.", "example dynamics"),
        ("EXAMPLE DYNAMICS LIMITED", "example dynamics"),
        ("Example Dynamics Corp.", "example dynamics"),
        ("Bluefin Avionics GmbH", "bluefin avionics"),
        ("Orion Maritime Trading FZE", "orion maritime trading"),
        ("Foo S.A.", "foo"),
        ("Smith & Sons Inc.", "smith and sons"),
        ("Johnson & Co.", "johnson"),
        ("サンプル精密工業株式会社", "サンプル精密工業"),
        ("ｻﾝﾌﾟﾙ精密工業（株）", "サンプル精密工業"),
        ("㈱サンプル精密工業", "サンプル精密工業"),
        ("東西サンプル電子有限公司", "東西サンプル電子"),
        ("ＡＢＣ　Ｔｒａｄｉｎｇ　Ｃｏ．，Ｌｔｄ．", "abc trading"),
        ("Kestrel Petro-Chem Co.", "kestrel petro chem"),
        ("under_score name", "under score name"),
    ],
)
def test_normalize_name(raw, expected):
    assert normalize_name(raw).normalized == expected


def test_compact_ignores_spaces():
    assert normalize_name("Kestrel Petro-Chem Co.").compact == normalize_name("Kestrel Petrochem Company").compact


def test_legal_form_only_name_is_kept():
    assert normalize_name("Company").normalized == "company"
    assert normalize_name("Co. Ltd.").normalized != ""


def test_leading_legal_tokens():
    # 先頭の PT / OOO は法人格なので除去、先頭の "co" は社名の一部として残す
    assert normalize_name("PT Example Indonesia").normalized == "example indonesia"
    assert normalize_name("OOO Volkov").normalized == "volkov"
    assert normalize_name("Co Op Trading").normalized.startswith("co op")


def test_identifier_and_country():
    assert normalize_identifier("5493-001 sample") == "5493001SAMPLE"
    assert normalize_country("Japan") == "JP"
    assert normalize_country("中国") == "CN"
    assert normalize_country(" cn ") == "CN"
    assert normalize_country(None) is None

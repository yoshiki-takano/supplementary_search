from supplementary.numbers import clean_pn, country_of, is_grant, kind_of, normalize_pn


def test_kind_and_grant():
    assert kind_of("US10862129B2") == "B2"
    assert kind_of("JP2020517056A_") == "A"
    assert is_grant("US10862129B2")
    assert is_grant("CN110915049B")
    assert is_grant("USRE45000E")
    assert not is_grant("US20180301707A1")
    assert not is_grant("JP2019518000T")
    assert not is_grant("WO2018191024A1")


def test_normalize_pn_strips_symbols_and_leading_zeros():
    assert normalize_pn("JP07382231B2") == "JP7382231B2"
    assert normalize_pn(" jp-7382231-b2 ") == "JP7382231B2"
    assert normalize_pn("KR02434549B1") == normalize_pn("KR2434549B1")
    assert normalize_pn("CN110915049B_") == "CN110915049B"
    assert normalize_pn("JP2020517056A") == "JP2020517056A"


def test_normalize_pn_handles_empty():
    assert normalize_pn(None) == ""
    assert normalize_pn("") == ""


def test_clean_pn_and_country():
    assert clean_pn("JP2020517056A_") == "JP2020517056A"
    assert country_of("us20180301707a1") == "US"
    assert country_of("123") == ""

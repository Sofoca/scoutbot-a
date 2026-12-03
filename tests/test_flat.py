import pytest
from wbmbot import Flat, User

mock_user_config = {
    'email': 'johndoe@example.com',
    'first_name': 'John',
    'last_name': 'Doe',
    'kw_filter': ['Balkon', 'Aufzug'],
    'loc_filter': ['10', '120', '121', '124', '1419', '140', '133'],
    'max_rent': '1300',
    'min_rooms': '2',
    'min_sqm': '50',
    'net_income': '4400',
    'wbs': 'no'
}

# flat summary attributes from flats.html
mock_attributes = [
    {
        "title": "2-Zimmer-Wohnung in Spandau",
        "total_rent": "1.161,35 €",
        "size": "55,49 m²",
        "rooms": "2",
        "zip_code": "13587",
        "property_attrs": ["Bad mit Wanne", "Aufzug", "Offene Küche", "Balkon", "Abstellraum"],
        "detail_url": "https://www.wbm.de/wohnungen-berlin/angebote/details/2-zimmer-wohnung-in-spandau-1/"
    },
    {
        "title": "4-Zimmer-Wohnung in Spandau",
        "total_rent": "1.693,95 €",
        "size": "96,07 m²",
        "rooms": "4",
        "zip_code": "13587",
        "property_attrs": ["Bad mit Wanne", "Aufzug", "Offene Küche", "Balkon"],
        "detail_url": "https://www.wbm.de/wohnungen-berlin/angebote/details/4-zimmer-wohnung-in-spandau-1/"
    },
    {
        "title": "4-Zimmer-Wohnung in Mitte",
        "total_rent": "1.012,34 €",
        "size": "100,90 m²",
        "rooms": "4",
        "zip_code": "10117",
        "property_attrs": ["Bad mit Wanne", "Aufzug", "barrierearm", "Balkon", "Abstellraum"],
        "detail_url": "https://www.wbm.de/wohnungen-berlin/angebote/details/4-zimmer-wohnung-in-mitte-1/"
    }
]

mock_detail_attributes = [
    {
        "base_rent": "400,45 EUR",
        "detail_url": "https://www.wbm.de/wohnungen-berlin/angebote/details/2-zimmer-wohnung-in-spandau-1/"
    },
    {
        "base_rent": "1.400,17 EUR",
        "detail_url": "https://www.wbm.de/wohnungen-berlin/angebote/details/4-zimmer-wohnung-in-spandau-1/"
    },
    {
        "base_rent": "900,20 EUR",
        "detail_url": "https://www.wbm.de/wohnungen-berlin/angebote/details/4-zimmer-wohnung-in-mitte-1/"
    }
]

@pytest.fixture
def mock_user_config_fixture():
    return mock_user_config

@pytest.fixture
def mock_attributes_fixture():
    return mock_attributes

@pytest.fixture
def user(mock_user_config_fixture):
    return User(attributes=mock_user_config_fixture)

@pytest.mark.parametrize("mocked_attribute, expected_return", [
    (mock_attributes[0], False),
    (mock_attributes[1], False),
    (mock_attributes[2], True),
])
def test_matches_criteria(user, mocked_attribute, expected_return):
    flat = Flat(attributes=mocked_attribute)
    return_value = flat.matches_criteria(user)
    assert return_value == expected_return

@pytest.mark.parametrize("mocked_attribute, mocked_detail_attribute, expected_return", [
    (mock_attributes[0], mock_detail_attributes[0], False),
    (mock_attributes[1], mock_detail_attributes[1], False),
    (mock_attributes[2], mock_detail_attributes[2], True),
    # Missing/unparseable base_rent from detail scrape must not crash
    (mock_attributes[2], {"base_rent": "", "detail_url": mock_attributes[2]["detail_url"]}, False),
    (mock_attributes[2], {"base_rent": None, "detail_url": mock_attributes[2]["detail_url"]}, False),
])
def test_within_range(user, mocked_attribute, mocked_detail_attribute, expected_return):
    flat = Flat(attributes=mocked_attribute)
    flat.update_details(mocked_detail_attribute)
    return_value = flat.within_range(user)
    assert return_value == expected_return


@pytest.mark.parametrize("raw_currency, expected", [
    ("825,13 EUR", 825.13),
    ("825.13 EUR", 825.13),
    ("1 200,50 €", 1200.50),
    ("1.200,50 EUR", 1200.50),
    ("1,200.50 €", 1200.50),
    ("\xa02.050,44\xa0EUR\xa0", 2050.44),
    ("2050,44", 2050.44),
    ("1234", 1234.0),
    ("", None),
    (None, None),
    ("invalid", None),
])
def test_parse_currency(raw_currency, expected):
    assert Flat._parse_currency(raw_currency) == expected


def test_update_details_availability():
    flat = Flat(attributes=mock_attributes[0])
    assert flat.available is True
    flat.update_details({"available": False, "base_rent": "500 EUR"})
    assert flat.available is False
    assert flat.base_rent == 500.0


WBS_TITLE_FLAT = {
    "title": "4-Zimmer-Wohnung in Mitte mit WBS 160-220",
    "total_rent": "1.012,34 €", "size": "100,90 m²", "rooms": "4", "zip_code": "10117",
    "property_attrs": ["Bad mit Wanne", "Aufzug", "barrierearm", "Balkon", "Abstellraum"],
}


@pytest.mark.parametrize("title, attrs, expected", [
    ("2-Zimmer-Wohnung", ["Balkon", "WBS"], True),
    ("3-Zimmer-Wohnung mit WBS 140", ["Balkon"], True),
    ("WBS 160/180/220: Erstbezug 3-Zimmer-Wohnung", [], True),
    ("Wohnung nur mit Wohnberechtigungsschein", [], True),
    ("3-Zimmer-Wohnung mit WBS140", [], True),
    ("3-Zimmer-Wohnung WBS_160", [], True),
    ("Neubau mitWBS in Mitte", [], True),
    ("WBS-pflichtige 2-Zimmer-Wohnung", [], True),
    ("2-Zimmer-Wohnung (wbs erforderlich)", [], True),
    ("Wohnung mit Wohnberechtigung", [], True),
    ("2-Zimmer-Wohnung in Friedrichshain", ["Balkon"], False),
])
def test_wbs_detected_from_title_or_features(title, attrs, expected):
    flat = Flat({"title": title, "property_attrs": attrs})
    assert flat.wbs is expected


def test_wbs_in_title_excluded_for_non_wbs_user(user):
    assert Flat(WBS_TITLE_FLAT).matches_criteria(user) is False


def test_wbs_from_detail_page_excludes_flat(user):
    flat = Flat(mock_attributes[2])
    assert flat.matches_criteria(user) is True
    flat.update_details({"wbs_required": True})
    assert flat.wbs is True
    assert flat.matches_criteria(user) is False


def test_detail_page_never_downgrades_wbs():
    flat = Flat(WBS_TITLE_FLAT)
    flat.update_details({"wbs_required": False})
    assert flat.wbs is True
    flat.update_details({"wbs_required": None})
    assert flat.wbs is True


def test_hash_unchanged_by_title_wbs_detection():
    # Hash must match the pre-fix definition so already-applied flats stay deduplicated.
    import hashlib
    flat = Flat(WBS_TITLE_FLAT)
    expected = hashlib.sha256(
        f"{flat.title}{flat.total_rent}{flat.size}{flat.rooms}{flat.zip_code}False".encode()
    ).hexdigest()
    assert flat.hash == expected


@pytest.mark.parametrize("description, expected", [
    ("Bitte beachten Sie, dass diese Wohnung ausschließlich mit einem gültigen WBS 160-220oder "
     "entsprechendem Einkommen angemietet werden kann.", True),
    ("Zur Prüfung Ihrer WBS-Fähigkeit nutzen Sie den Link.", True),
    ("Anmietung nur mit Wohnberechtigungsschein.", True),
    ("Kein WBS erforderlich. Helle Wohnung mit Balkon.", False),
    ("Diese Wohnung ist ohne WBS anmietbar.", False),
    ("Ein WBS ist nicht erforderlich.", False),
    ("Kein WBS nötig, aber WBS 140 Inhaber bevorzugt.", True),
    ("Die Wohnung weist folgende Ausstattung auf: Balkon, Aufzug", False),
    ("", False),
    (None, False),
])
def test_wbs_detected_from_description(description, expected):
    flat = Flat({"title": "2-Zimmer-Wohnung in Mitte", "property_attrs": ["Balkon"]})
    flat.update_details({"wbs_required": False, "description": description})
    assert flat.wbs is expected


def test_wbs_in_description_excluded_for_non_wbs_user(user):
    flat = Flat(mock_attributes[2])
    assert flat.matches_criteria(user) is True
    flat.update_details({"wbs_required": False, "description": "Nur mit gültigem WBS 160-220."})
    assert flat.matches_criteria(user) is False

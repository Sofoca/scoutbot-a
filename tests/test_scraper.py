import pytest
from pathlib import Path
from wbmbot import Flat, FlatScraper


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

@pytest.fixture
def mock_attributes_fixture():
    return mock_attributes

@pytest.fixture
def flat_scraper(mocker):
    driver = mocker.Mock()
    start_url = "file://" + str((Path(__file__).parent / "data" / "flats.html").absolute())
    return FlatScraper(driver=driver, start_url=start_url)

def test_load_start_page(mocker, flat_scraper):
    html_path = Path(__file__).parent / "data" / "flats.html"
    html_string = html_path.read_text(encoding="utf-8")

    mocker.patch.object(flat_scraper, "_dismiss_cookie_banner")
    mocker.patch.object(flat_scraper.wait, "until")

    flat_scraper.driver.get.return_value = None  # get() returns nothing
    flat_scraper.driver.page_source = html_string

    result = flat_scraper.load_start_page()

    flat_scraper.driver.get.assert_called_once_with(flat_scraper.start_url)
    flat_scraper._dismiss_cookie_banner.assert_called_once()
    flat_scraper.wait.until.assert_called_once()
    assert result == html_string


def test_get_with_retry_recovers(mocker, flat_scraper):
    from selenium.common.exceptions import TimeoutException

    mocker.patch("wbmbot.scraper.time.sleep")
    mocker.patch.object(flat_scraper, "_dismiss_cookie_banner")
    flat_scraper.driver.get.side_effect = [TimeoutException("slow"), None]
    flat_scraper._get_with_retry(flat_scraper.start_url, retries=3)
    assert flat_scraper.driver.get.call_count == 2


def test_get_with_retry_exhausted(mocker, flat_scraper):
    from selenium.common.exceptions import TimeoutException

    mocker.patch("wbmbot.scraper.time.sleep")
    flat_scraper.driver.get.side_effect = TimeoutException("slow")
    with pytest.raises(TimeoutException):
        flat_scraper._get_with_retry(flat_scraper.start_url, retries=2)
    assert flat_scraper.driver.get.call_count == 2

@pytest.mark.parametrize("mocked_return, expected_return", [
    (mock_attributes[0], mock_attributes[0]),
    (mock_attributes[1], mock_attributes[1]),
    (mock_attributes[2], mock_attributes[2]),
])
def test_get_summary_attributes(mocker, flat_scraper, mocked_return, expected_return):
    mock_extract_attributes = mocker.patch("wbmbot.scraper.FlatScraper._extract_summary_attributes", return_value=mocked_return)
    return_value = flat_scraper._extract_summary_attributes()

    mock_extract_attributes.assert_called_once()
    assert return_value == expected_return

def test_get_flats(mocker, flat_scraper, mock_attributes_fixture):
    fake_elems = [mocker.Mock() for _ in mock_attributes_fixture]
    mocker.patch.object(flat_scraper.driver, "find_elements", return_value=fake_elems)
    mocker.patch.object(flat_scraper, "_extract_summary_attributes", side_effect=mock_attributes_fixture)
    expected_flats = [Flat(mock_attr) for mock_attr in mock_attributes_fixture]
    returned_flats = flat_scraper.get_flats()

    # make Flats dataclass and change this to expected_flats == flats
    for expected, returned in zip(expected_flats, returned_flats):
        assert expected.__dict__ == returned.__dict__


def test_is_listing_available(flat_scraper, mocker):
    # Case 1: Redirected URL
    flat_scraper.driver.current_url = "https://www.wbm.de/wohnungen-berlin/angebote/nicht-mehr-verfuegbar/"
    flat_scraper.driver.title = "Nicht mehr verfügbar"
    assert flat_scraper.is_listing_available() is False

    # Case 2: 404 title
    flat_scraper.driver.current_url = "https://www.wbm.de/wohnungen-berlin/angebote/details/foo"
    flat_scraper.driver.title = "404 - Wohnungsbaugesellschaft Berlin-Mitte mbH"
    assert flat_scraper.is_listing_available() is False

    # Case 3: Heading indicator
    flat_scraper.driver.title = "Wohnungsangebote"
    heading = mocker.Mock()
    heading.text = "Angebot nicht mehr verfügbar"
    flat_scraper.driver.find_elements.side_effect = lambda by, sel: [heading] if "h1" in sel else []
    assert flat_scraper.is_listing_available() is False

    # Case 4: Valid listing
    flat_scraper.driver.title = "2-Zimmer-Wohnung in Mitte"
    flat_scraper.driver.current_url = "https://www.wbm.de/wohnungen-berlin/angebote/details/2-zimmer"
    detail_container = mocker.Mock()
    flat_scraper.driver.find_elements.side_effect = lambda by, sel: [detail_container] if "openimmo-detail" in sel else []
    assert flat_scraper.is_listing_available() is True


def test_get_details_handles_unavailable(flat_scraper, mocker):
    mocker.patch.object(flat_scraper, "_get_with_retry")
    mocker.patch.object(flat_scraper, "is_listing_available", return_value=False)
    details = flat_scraper.get_details("https://www.wbm.de/expired-flat")
    assert details == {
        "available": False,
        "base_rent": None,
        "detail_url": "https://www.wbm.de/expired-flat",
    }


def test_get_details_handles_available(flat_scraper, mocker):
    mocker.patch.object(flat_scraper, "_get_with_retry")
    mocker.patch.object(flat_scraper, "is_listing_available", return_value=True)
    mocker.patch.object(flat_scraper, "_extract_detail_attributes", return_value={"base_rent": "800 EUR"})
    details = flat_scraper.get_details("https://www.wbm.de/valid-flat")
    assert details == {
        "available": True,
        "base_rent": "800 EUR",
        "detail_url": "https://www.wbm.de/valid-flat",
    }


def test_extract_detail_attributes_identifies_kaltmiete(flat_scraper, mocker):
    item1 = mocker.Mock()
    item2 = mocker.Mock()
    item1_title = mocker.Mock(text="Warmmiete")
    item1_val = mocker.Mock(text="1.200,00 EUR")
    item2_title = mocker.Mock(text="Nettokaltmiete")
    item2_val = mocker.Mock(text="850,00 EUR")

    def find_in_item(item, by, sel):
        if item is item1:
            return item1_title.text if "title" in sel else item1_val.text
        return item2_title.text if "title" in sel else item2_val.text

    mocker.patch.object(flat_scraper, "_find_element_text_safe", side_effect=find_in_item)
    flat_scraper.driver.find_elements.return_value = [item1, item2]

    details = flat_scraper._extract_detail_attributes()
    assert details["base_rent"] == "850,00 EUR"



@pytest.mark.parametrize("item_texts, expected", [
    (["Anzahl der Zimmer: 3", "\n  WBS erforderlich:  Ja\n"], True),
    (["Anzahl der Zimmer: 3", "WBS erforderlich: Nein"], False),
    (["Anzahl der Zimmer: 3"], None),
])
def test_extract_wbs_required(flat_scraper, mocker, item_texts, expected):
    items = [mocker.Mock(**{"get_attribute.return_value": t}) for t in item_texts]
    flat_scraper.driver.find_elements.return_value = items
    flat_scraper.driver.page_source = "<html></html>"
    assert flat_scraper._extract_wbs_required() is expected


def test_extract_wbs_required_from_page_source(flat_scraper):
    flat_scraper.driver.find_elements.return_value = []
    flat_scraper.driver.page_source = (
        '<li class="openimmo-detail__object-list-item">\n\t\t<span>WBS erforderlich:</span> Ja\n</li>'
    )
    assert flat_scraper._extract_wbs_required() is True


def test_extract_description_reads_intro_text_only(flat_scraper, mocker):
    intro = mocker.Mock(**{"get_attribute.return_value": "\n  Nur mit gültigem WBS 160-220 anmietbar.\n"})
    flat_scraper.driver.find_elements.return_value = [intro]
    assert flat_scraper._extract_description() == "Nur mit gültigem WBS 160-220 anmietbar."
    flat_scraper.driver.find_elements.assert_called_with(mocker.ANY, ".openimmo-detail__intro-text")


def test_extract_description_missing(flat_scraper):
    flat_scraper.driver.find_elements.return_value = []
    assert flat_scraper._extract_description() == ""

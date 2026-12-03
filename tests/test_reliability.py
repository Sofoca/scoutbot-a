import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from selenium.common.exceptions import TimeoutException, ElementClickInterceptedException
from selenium.webdriver.support.ui import WebDriverWait

import main
from wbmbot.application_manager import ApplicationManager, ApplicationError
from wbmbot.run_state import RunState
from wbmbot.config_loader import ConfigLoader


@pytest.fixture
def state(tmp_path):
    return RunState(tmp_path / "state.json")


@pytest.fixture
def flat():
    return SimpleNamespace(hash="example-flat-hash", title="Example flat", detail_link="https://www.wbm.de/example")


@pytest.fixture
def manager(tmp_path, state):
    driver = Mock()
    driver.current_url = 'https://www.wbm.de/example'
    driver.find_elements.return_value = []
    return ApplicationManager(driver, SimpleNamespace(first_name="Test", last_name="Applicant", email="test@example.invalid"),
                              tmp_path / "flats.log", state)


def test_no_success_record_without_confirmation(manager, flat, mocker):
    mocker.patch.object(manager, "_prepare_form", return_value=Mock())
    manager.driver.execute_script.return_value = []
    manager.driver.find_elements.return_value = []
    manager.wait = WebDriverWait(manager.driver, 0)
    record = mocker.patch.object(manager, "_log_application")
    with pytest.raises(TimeoutException, match="confirmation"):
        manager.apply(flat)
    record.assert_not_called()
    assert RunState(manager.state.path).data["pending"][flat.hash]
    click_count = manager._prepare_form.return_value.click.call_count
    with pytest.raises(ApplicationError, match="earlier submission"):
        manager.apply(flat)
    assert manager._prepare_form.return_value.click.call_count == click_count == 1


def test_navigation_timeout_does_not_repeat_submit(manager, flat, mocker):
    button = Mock()
    button.click.side_effect = TimeoutException("slow POST")
    mocker.patch.object(manager, "_prepare_form", return_value=button)
    manager.driver.execute_script.return_value = []
    mocker.patch.object(manager, "_submission_confirmed", return_value=True)
    record = mocker.patch.object(manager, "_log_application")
    assert manager.apply(flat)
    button.click.assert_called_once()
    record.assert_called_once_with(flat)
    assert not manager.state.data["pending"]


def test_click_fallback_only_for_intercepted_click(manager):
    element = Mock()
    element.click.side_effect = ElementClickInterceptedException()
    manager._js_click(element)
    manager.driver.execute_script.assert_called_once_with("arguments[0].click();", element)
    manager.driver.reset_mock()
    element.click.side_effect = TimeoutException()
    with pytest.raises(TimeoutException):
        manager._js_click(element)
    manager.driver.execute_script.assert_not_called()


def test_preparation_retry_is_safe(manager, flat, mocker):
    prepare = mocker.patch.object(manager, "_prepare_form", side_effect=[TimeoutException("missing contact button"), Mock()])
    manager.driver.execute_script.return_value = []
    mocker.patch.object(manager, "_submission_confirmed", return_value=True)
    mocker.patch.object(manager, "_log_application")
    assert manager.apply(flat)
    assert prepare.call_count == 2


def test_invalid_form_is_not_submitted(manager, flat, mocker):
    button = Mock()
    mocker.patch.object(manager, "_prepare_form", return_value=button)
    manager.driver.execute_script.return_value = ["powermail_field_new_required_field"]
    with pytest.raises(ApplicationError, match="validation"):
        manager.apply(flat)
    button.click.assert_not_called()
    assert not manager.state.data["pending"]


def test_existing_application_is_never_resubmitted(manager, flat, mocker):
    manager.log_path.write_text(f"old log entry\nhash: {flat.hash}\n")
    prepare = mocker.patch.object(manager, "_prepare_form")
    assert not manager.apply(flat)
    prepare.assert_not_called()


def test_transient_queries_alert_only_after_three_runs(tmp_path, monkeypatch, mocker):
    monkeypatch.chdir(tmp_path)
    mocker.patch.object(main, "setup_loggers")
    mocker.patch.object(main, "main", side_effect=TimeoutException("Listing results did not load"))
    telegram = mocker.patch.object(main, "send_telegram", return_value=True)
    main.run()
    main.run()
    telegram.assert_not_called()
    main.run()
    main.run()
    telegram.assert_called_once()
    assert "3 consecutive" in telegram.call_args.args[0]
    assert RunState().data["query_failures"] == 4
    main.main.side_effect = None
    main.main.side_effect = lambda state, stats=None: state.query_succeeded()
    main.run()
    assert RunState().data["query_failures"] == 0
    assert "query" not in RunState().data["incidents"]


def test_telegram_failure_triggers_email_fallback(state, tmp_path, monkeypatch, mocker):
    monkeypatch.chdir(tmp_path)
    mocker.patch.object(main, "send_telegram", return_value=False)
    with pytest.raises(main.NotificationDeliveryError):
        main.notify_issue(state, "run", "Invalid configuration")
    assert not state.data["incidents"]


def test_delivered_incident_deduplicates_without_public_message_content(state, tmp_path, monkeypatch, mocker):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_REPOSITORY", "Sofoca/example")
    monkeypatch.setenv("GITHUB_RUN_ID", "123")
    telegram = mocker.patch.object(main, "send_telegram", return_value=True)
    message = "Application failed for Example flat; check form"
    main.notify_issue(state, "flat", message)
    main.notify_issue(RunState(state.path), "flat", message)
    telegram.assert_called_once()
    assert "https://github.com/Sofoca/example/actions/runs/123" in telegram.call_args.args[0]
    assert "Example flat" not in state.path.read_text()


def test_bad_config_does_not_expose_secret_lines(monkeypatch):
    secret = "private.person@example.invalid"
    monkeypatch.setenv("USER_CONFIG", f"email: {secret}\nname: [unterminated")
    with pytest.raises(ValueError) as error:
        ConfigLoader().load_user_data()
    assert secret not in str(error.value)
    assert error.value.__suppress_context__


def test_malformed_state_is_not_silently_discarded(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("not json")
    with pytest.raises(json.JSONDecodeError):
        RunState(path)


def test_application_failure_alerts_immediately_and_other_flats_continue(state, tmp_path, monkeypatch, mocker):
    monkeypatch.chdir(tmp_path)
    mocker.patch.object(main, "User", return_value=SimpleNamespace(first_name="Test", nickname="Test"))
    mocker.patch.object(main, "ConfigLoader")
    mocker.patch.object(main.webdriver, "Chrome")
    flats = [Mock(hash=f"hash-{i}", title=f"Flat {i}", detail_link=f"https://www.wbm.de/flat-{i}",
                  base_rent=800, zip_code="10115", size=60, rooms=2, total_rent=1000, wbs=False,
                  property_attrs=[], floor_label="", mismatch_reason=Mock(return_value=None)) for i in range(2)]
    scraper = mocker.patch.object(main, "FlatScraper").return_value
    scraper.get_flats.return_value = flats
    manager = mocker.patch.object(main, "ApplicationManager").return_value
    manager.has_applied.return_value = False
    manager.apply.side_effect = [TimeoutException("Application failed while opening the contact form"), True]
    telegram = mocker.patch.object(main, "send_telegram", return_value=True)
    main.main(state)
    assert manager.apply.call_count == 2
    messages = [call.args[0] for call in telegram.call_args_list]
    assert "opening the contact form" in messages[0]
    assert "https://www.wbm.de/flat-0" in messages[0]
    assert "applied to a flat" in messages[1]


def test_unavailable_flat_skipped_without_incident_or_alert(state, tmp_path, monkeypatch, mocker):
    monkeypatch.chdir(tmp_path)
    mocker.patch.object(main, "User", return_value=SimpleNamespace(first_name="Test", nickname="Test", net_income=3000, max_rent=1500, min_rooms=1, max_rooms=None, min_sqm=30, wbs=False, kw_filter=[], loc_filter=[]))
    mocker.patch.object(main, "ConfigLoader")
    mocker.patch.object(main.webdriver, "Chrome")
    flats = [
        Mock(hash="unavailable-hash", title="Expired Flat", detail_link="https://www.wbm.de/expired",
             base_rent=None, zip_code="10115", size=60, rooms=2, total_rent=1000, wbs=False,
             property_attrs=[], available=True, matches_criteria=Mock(return_value=True),
             mismatch_reason=Mock(return_value=None), floor_label=""),
        Mock(hash="available-hash", title="Available Flat", detail_link="https://www.wbm.de/available",
             base_rent=700, zip_code="10115", size=60, rooms=2, total_rent=1000, wbs=False,
             property_attrs=[], available=True, matches_criteria=Mock(return_value=True),
             mismatch_reason=Mock(return_value=None), floor_label="2",
             within_range=Mock(return_value=True)),
    ]
    flats[0].update_details = lambda d: setattr(flats[0], "available", d.get("available", True))
    scraper = mocker.patch.object(main, "FlatScraper").return_value
    scraper.get_flats.return_value = flats
    scraper.get_details.side_effect = [
        {"available": False, "base_rent": None, "detail_url": "https://www.wbm.de/expired"},
        {"available": True, "base_rent": "700 EUR", "detail_url": "https://www.wbm.de/available"},
    ]
    manager = mocker.patch.object(main, "ApplicationManager").return_value
    manager.has_applied.return_value = False
    manager.apply.return_value = True
    telegram = mocker.patch.object(main, "send_telegram", return_value=True)

    main.main(state)

    # Only the available flat should be applied to
    assert manager.apply.call_count == 1
    assert manager.apply.call_args[0][0] == flats[1]
    # No incidents created
    assert not state.data["incidents"]
    # Only the success notification sent
    assert telegram.call_count == 1
    assert "applied to a flat" in telegram.call_args[0][0]


def test_unavailable_flat_during_form_prep_skipped_cleanly(manager, flat, mocker):
    mocker.patch.object(manager, "_dismiss_cookie_banner")
    mocker.patch.object(manager, "_is_unavailable", return_value=True)
    assert manager.apply(flat) is False
    assert not manager.state.data["pending"]
    assert not manager.state.data["incidents"]

import json
from unittest.mock import patch

import pytest

import flight_demo


def test_status_matches_search() -> None:
    date = flight_demo.demo_travel_date()
    flight = flight_demo.check_flight(date)["data"]["flight"]
    assert flight["flightNumber"] == "ELZ1234"
    assert flight["travelDate"] == date


def test_no_wrong_day_status() -> None:
    with patch.object(flight_demo, "run_deterministic") as query:
        query.return_value.model_dump.return_value = {
            "data": {"flights": [{"travelDate": "2000-01-01"}]}
        }
        with pytest.raises(ValueError, match="No matching"):
            flight_demo.check_flight(flight_demo.demo_travel_date())
        query.assert_called_once()


def test_live_result_must_match_the_local_selection() -> None:
    date = flight_demo.demo_travel_date()
    with (
        patch("sys.argv", ["flight_demo.py", "--live"]),
        patch.dict("os.environ", {"AGENTCORE_RUNTIME_AGENT_ARN": "test"}),
        patch.object(flight_demo.shutil, "which", return_value="node"),
        patch.object(flight_demo, "live_runtime_environment", return_value={}),
        patch.object(flight_demo, "run") as call,
    ):
        call.return_value.stdout = json.dumps(
            {
                "provider": "agentcore-runtime",
                "executionMode": "deployed",
                "action": "get_live_status",
                "flight": {"flightNumber": "NOT_THE_DEMO", "travelDate": date},
            }
        )
        with pytest.raises(RuntimeError, match="selected demo flight"):
            flight_demo.main()
        call.assert_called_once()

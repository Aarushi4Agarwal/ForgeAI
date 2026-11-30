"""Tool registry and the four tools (no network: weather uses a mock transport)."""

from datetime import datetime, timezone

import httpx
import pytest

from app.services.tools.base import CsvSource, ToolContext, ToolError
from app.services.tools.calculator import calculate
from app.services.tools.current_date import CurrentDateTool
from app.services.tools.registry import ToolRegistry
from app.tests.sample_files import CATALOGUE_CSV

ALL = ["csv_lookup", "calculator", "weather", "current_date"]


# --- calculator --------------------------------------------------------------------


@pytest.mark.parametrize("expression,expected", [
    ("412.5 * 3", 1237.5),
    ("round((96.75 - 38) / 38 * 100, 1)", 154.6),
    ("max(21, 7, 14) - min(21, 7, 14)", 14),
    ("-2 ** 2", -4),
    ("sqrt(16) + 10 % 3", 5),
])
def test_calculator_evaluates_arithmetic(expression, expected):
    assert calculate(expression) == pytest.approx(expected)


@pytest.mark.parametrize("attack", [
    "__import__('os').system('dir')",       # imports / calls to non-whitelisted names
    "open('secrets.txt').read()",
    "(1).__class__",                         # attribute access
    "[x for x in range(10)]",                # comprehensions
    "'a' * 3",                               # strings
    "9 ** 9 ** 9",                           # resource exhaustion
    "10 ** 20",                              # magnitude limit
    "1 / 0",
    "lambda: 1",
], ids=["import", "open", "dunder", "comprehension", "string", "power-tower", "huge", "div-zero", "lambda"])
def test_calculator_rejects_anything_but_arithmetic(attack):
    with pytest.raises(ToolError):
        calculate(attack)


# --- csv lookup --------------------------------------------------------------------


@pytest.fixture
def csv_context(tmp_path):
    path = tmp_path / "original.csv"
    path.write_bytes(CATALOGUE_CSV)
    return ToolContext(csv_sources=[CsvSource("doc_aaaaaaaaaaaa", "catalogue.csv", path)])


def test_csv_lookup_finds_rows_with_citable_row_numbers(csv_context):
    result = ToolRegistry().execute("csv_lookup", {"query": "marinex"}, csv_context, allowed=ALL)
    assert result.ok
    rows = result.output["rows"]
    assert [r["row"] for r in rows] == [1, 3]                  # matches chunk citations "row 1", "row 3"
    assert rows[0]["values"]["part_number"] == "00731"         # leading zeros preserved


def test_csv_lookup_exact_match_on_a_column(csv_context):
    result = ToolRegistry().execute(
        "csv_lookup", {"query": "MX-220", "column": "part_number", "match": "equals"}, csv_context, allowed=ALL
    )
    assert result.output["total_matches"] == 1 and result.output["rows"][0]["values"]["supplier"] == "Oceanic Parts"


def test_csv_lookup_reports_unknown_columns_and_missing_csvs(csv_context):
    bad_column = ToolRegistry().execute("csv_lookup", {"query": "x", "column": "colour"}, csv_context, allowed=ALL)
    assert not bad_column.ok and "Columns:" in bad_column.error
    no_csv = ToolRegistry().execute("csv_lookup", {"query": "x"}, ToolContext(), allowed=ALL)
    assert not no_csv.ok and "no CSV" in no_csv.error


# --- weather (mocked Open-Meteo) ----------------------------------------------------


def _weather_transport(found: bool = True):
    def handler(request: httpx.Request) -> httpx.Response:
        if "geocoding" in request.url.host:
            results = [{"name": "Rotterdam", "country": "Netherlands", "latitude": 51.92, "longitude": 4.48}] if found else []
            return httpx.Response(200, json={"results": results})
        return httpx.Response(200, json={"current": {"time": "2026-11-29T10:00", "temperature_2m": 7.5,
                                                     "wind_speed_10m": 24.1, "wind_direction_10m": 250, "weather_code": 61}})
    return httpx.MockTransport(handler)


def test_weather_returns_current_conditions():
    result = ToolRegistry().execute("weather", {"location": "Rotterdam"}, ToolContext(http_transport=_weather_transport()), allowed=ALL)
    assert result.ok
    assert result.output["temperature_c"] == 7.5 and result.output["conditions"] == "slight rain"
    assert result.output["source"] == "Open-Meteo"


def test_weather_reports_unknown_places_and_outages():
    unknown = ToolRegistry().execute("weather", {"location": "Atlantis"}, ToolContext(http_transport=_weather_transport(False)), allowed=ALL)
    assert not unknown.ok and "No place" in unknown.error

    def down(request):
        raise httpx.ConnectError("offline", request=request)

    outage = ToolRegistry().execute("weather", {"location": "Oslo"}, ToolContext(http_transport=httpx.MockTransport(down)), allowed=ALL)
    assert not outage.ok and "unavailable" in outage.error


# --- current date --------------------------------------------------------------------


def test_current_date_uses_the_requested_timezone():
    fixed = datetime(2026, 11, 29, 20, 0, tzinfo=timezone.utc)
    registry = ToolRegistry([CurrentDateTool(clock=lambda: fixed)])
    result = registry.execute("current_date", {"timezone": "Asia/Kolkata"}, ToolContext(), allowed=["current_date"])
    assert result.output["date"] == "2026-11-30"  # already the next day in India
    assert result.output["weekday"] == "Monday"
    default = registry.execute("current_date", {}, ToolContext(timezone="UTC"), allowed=["current_date"])
    assert default.output["date"] == "2026-11-29"


def test_current_date_rejects_unknown_timezones():
    result = ToolRegistry().execute("current_date", {"timezone": "Mars/Olympus"}, ToolContext(), allowed=ALL)
    assert not result.ok and "Unknown timezone" in result.error


# --- registry guarantees ---------------------------------------------------------------


def test_tools_outside_the_agents_allow_list_cannot_run(csv_context):
    result = ToolRegistry().execute("weather", {"location": "Oslo"}, csv_context, allowed=["csv_lookup"])
    assert not result.ok and "not enabled" in result.error


def test_unknown_tools_and_invalid_arguments_are_rejected(csv_context):
    assert "Unknown tool" in ToolRegistry().execute("shell", {"cmd": "rm -rf /"}, csv_context, allowed=ALL + ["shell"]).error
    invalid = ToolRegistry().execute("calculator", {"expression": ""}, csv_context, allowed=ALL)
    assert not invalid.ok and "Invalid arguments" in invalid.error


def test_every_tool_publishes_a_complete_spec():
    specs = ToolRegistry().specs()
    assert [s["tool_id"] for s in specs] == ALL
    for spec in specs:
        assert spec["description"] and spec["usage_restrictions"]
        assert spec["input_schema"]["type"] == "object" and spec["output_schema"]["type"] == "object"


def test_csv_lookup_drops_a_column_filter_that_matches_nothing_and_says_so(csv_context):
    # Real planner call from the ship-spares demo: the part number searched in the column to be *read*.
    result = ToolRegistry().execute("csv_lookup", {"query": "MX-220", "column": "supplier"}, csv_context, allowed=ALL)
    assert result.ok and result.output["total_matches"] >= 1
    assert "searched all columns" in result.output["note"]
    exact = ToolRegistry().execute("csv_lookup", {"query": "MX-220", "column": "part_number"}, csv_context, allowed=ALL)
    assert exact.output["note"] is None


def test_the_tool_planner_can_only_name_real_csv_columns_and_files(csv_context):
    """Ship-spares demo: the planner invented 'unit_price_usd, criticality' and 'max_order_amount'."""
    import pydantic

    from app.services.runtime.tool_executor import plan_schema

    schema = plan_schema(ToolRegistry(), ["csv_lookup"], 3, csv_context)
    ok = schema.model_validate({"reason": "lookup", "calls": [
        {"tool_id": "csv_lookup", "arguments": {"query": "MX-220", "column": "part_number", "filename": "catalogue.csv"}}]})
    assert ok.calls[0].arguments.column == "part_number"
    for bad in ({"column": "max_order_amount"}, {"column": "part_number, supplier"}, {"filename": "other.csv"}):
        with pytest.raises(pydantic.ValidationError):
            schema.model_validate({"reason": "x", "calls": [{"tool_id": "csv_lookup", "arguments": {"query": "x", **bad}}]})
    import json
    assert '"part_number"' in json.dumps(schema.model_json_schema())  # the enum is in the schema sent to the model

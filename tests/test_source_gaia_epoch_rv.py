"""Gaia DR4 epoch radial velocities from DataLink: fetch request shape and parser tolerance."""

from __future__ import annotations

import dataclasses

import pytest
import requests

from conftest import load_fixture, make_ctx, ref_identity

from star_report.sources.gaia_dr4 import GaiaEpochRv

# Recorded from DataLink on 2026-12-03 (the same request fetch() sends).
SLUGS = ["TIC_133788692", "TIC_415768242"]

CSV = (
    "solution_id,source_id,transit_id,rv_validity_flag,rv_invalid_reason,radial_velocity,"
    "radial_velocity_error,obs_time_rv,grvs_mag\n"
    "1,42,7,true,0,30.5,2.1,1918.67,11.5\n"
    "1,42,8,false,512,-940.8,14.5,1776.02,11.6\n"
    "1,42,9,false,2048,,,2565.42,11.4\n"
)


class FakeResponse:
    def __init__(self, text, content_type="text/csv", status=200):
        self.text, self.status_code = text, status
        self.headers = {"Content-Type": content_type}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} Error")


class FakeSession:
    def __init__(self, response):
        self.response, self.calls = response, []

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, params, timeout))
        return self.response


def _ctx(session, slug="TIC_133788692", dr4_id=None):
    ctx = make_ctx(identity=ref_identity(slug))
    if dr4_id is not None:
        ctx = dataclasses.replace(ctx, identity=ctx.identity.model_copy(
            update={"gaia_dr4_id": dr4_id}))
    return dataclasses.replace(ctx, session=session)


def test_fetch_asks_datalink_for_dr4_epoch_rvs_in_the_standard_data_model():
    session = FakeSession(FakeResponse(CSV))
    rows = GaiaEpochRv().fetch(_ctx(session, dr4_id="42"))
    url, params, timeout = session.calls[0]
    assert url == "https://gea.esac.esa.int/data-server/data"
    assert params["ID"] == "Gaia DR4 42" and params["RELEASE"] == "Gaia DR4"
    assert params["RETRIEVAL_TYPE"] == "EPOCH_PARAMETERS_RVS_SINGLE"
    assert params["DATA_STRUCTURE"] == "DATAMODEL_STANDARD"  # INDIVIDUAL: HTTP 500 for DR4
    assert params["VALID_DATA"] == "false" and timeout > 0
    assert rows[0] == {"transit_id": "7", "obs_time_rv": "1918.67", "radial_velocity": "30.5",
                       "radial_velocity_error": "2.1", "rv_validity_flag": "true",
                       "rv_invalid_reason": "0"}
    assert len(rows) == 3


def test_fetch_empty_body_means_no_epoch_rvs():
    assert GaiaEpochRv().fetch(_ctx(FakeSession(FakeResponse("")), dr4_id="42")) == []


def test_fetch_rejects_an_html_page():
    session = FakeSession(FakeResponse("<html>maintenance</html>", "text/html;charset=UTF-8"))
    with pytest.raises(ValueError, match="text/html"):
        GaiaEpochRv().fetch(_ctx(session, dr4_id="42"))


def test_fetch_raises_on_http_errors():
    with pytest.raises(requests.HTTPError):
        GaiaEpochRv().fetch(_ctx(FakeSession(FakeResponse("x", status=500)), dr4_id="42"))


def test_fetch_never_sends_a_non_numeric_id():
    session = FakeSession(FakeResponse(CSV))
    assert GaiaEpochRv().fetch(_ctx(session, dr4_id="42 OR 1=1")) == []
    assert session.calls == []


def test_parse_keeps_valid_and_invalid_epochs_sorted_by_time(ctx):
    raw = GaiaEpochRv().fetch(_ctx(FakeSession(FakeResponse(CSV)), dr4_id="42"))
    assert GaiaEpochRv().parse(raw, ctx) == {
        "epochs": [{"t": 1776.02, "rv": -940.8, "err": 14.5, "valid": False},
                   {"t": 1918.67, "rv": 30.5, "err": 2.1, "valid": True}],
        "n": 2, "n_valid": 1}


@pytest.mark.parametrize("raw", [None, [], {}, "abc", [None, 3, "x"],
                                 [{"obs_time_rv": "nan", "radial_velocity": "1"}],
                                 [{"obs_time_rv": "1", "radial_velocity": "inf"}]])
def test_parse_tolerates_malformed_payloads(ctx, raw):
    assert GaiaEpochRv().parse(raw, ctx) is None


def test_parse_bad_error_and_flag_values(ctx):
    raw = [{"obs_time_rv": 1.0, "radial_velocity": 2.0, "radial_velocity_error": "-",
            "rv_validity_flag": "maybe"},
           {"obs_time_rv": "2", "radial_velocity": "3", "radial_velocity_error": "-1",
            "rv_validity_flag": True}]
    assert GaiaEpochRv().parse(raw, ctx)["epochs"] == [
        {"t": 1.0, "rv": 2.0, "err": None, "valid": False},
        {"t": 2.0, "rv": 3.0, "err": None, "valid": True}]


@pytest.mark.parametrize("slug", SLUGS)
def test_fixtures_parse(slug):
    ctx = make_ctx(identity=ref_identity(slug))
    data = GaiaEpochRv().parse(load_fixture("gaia_epoch_rv", slug), ctx)
    assert data["n"] == len(data["epochs"]) and 0 <= data["n_valid"] <= data["n"]


def test_tic_133788692_valid_epochs():
    ctx = make_ctx(identity=ref_identity("TIC_133788692"))
    data = GaiaEpochRv().parse(load_fixture("gaia_epoch_rv", "TIC_133788692"), ctx)
    assert data["n"] == 17 and data["n_valid"] == 10  # one of 18 rows has no RV


def test_tic_415768242_has_no_valid_epochs():
    ctx = make_ctx(identity=ref_identity("TIC_415768242"))
    data = GaiaEpochRv().parse(load_fixture("gaia_epoch_rv", "TIC_415768242"), ctx)
    assert data["n"] >= 20 and data["n_valid"] == 0

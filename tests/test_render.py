import io
import json
import re

import pytest
from rich.console import Console

from star_report import derive
from star_report.config import load_config
from star_report.models import Position, Report
from star_report.render.html import link_citations, render_html, write_outputs
from star_report.render.terminal import print_summary
from star_report.sources.gaia_dr4 import GaiaNss
from conftest import load_fixture, make_ctx, make_report, ref_identity


def _all_failed():
    base = make_report()
    results = {
        k: v.model_copy(update={"status": "error", "data": None, "error": "ConnectionError: down"})
        for k, v in base.results.items()
    }
    return base.model_copy(update={"results": results, "parameters": [], "flags": []}), results


def test_full_report_renders(tmp_path):
    html = render_html(make_report(), tmp_path)
    for s in ["HD 209458", "TIC 420814525", "Gaia DR3 1779546757669063552", "Teff", "<details"]:
        assert s in html
    assert "{{" not in html and "{%" not in html
    assert re.search(r'<(img|script|link)[^>]+(src|href)="https?://', html) is None


def test_all_sources_failed_still_renders(tmp_path):
    report, results = _all_failed()
    html = render_html(report, tmp_path)
    assert html[html.index('id="sources"'):].count("unavailable") == len(results)
    assert "unavailable" in html[html.index('id="planets"'):html.index('id="sources"')]
    assert "No parameters available" in html
    assert "Traceback" not in html


def test_empty_and_error_are_distinct(tmp_path):
    base = make_report()
    results = dict(base.results)
    results["tic"] = results["tic"].model_copy(update={"status": "empty", "data": None})
    results["gaia_core"] = results["gaia_core"].model_copy(
        update={"status": "error", "data": None, "error": "ConnectionError: down"})
    html = render_html(base.model_copy(update={"results": results}), tmp_path)
    assert "no data found" in html
    assert "unavailable: ConnectionError: down" in html


def test_no_gaia_identity(tmp_path):
    base = make_report()
    pos = Position(ra=base.identity.position.ra, dec=base.identity.position.dec,
                   epoch=2000.0, source="simbad")
    ident = base.identity.model_copy(update={"position": pos, "gaia_dr3_id": None})
    html = render_html(base.model_copy(update={"identity": ident}), tmp_path)
    assert "J2000 (SIMBAD)" in html


def test_link_citations():
    out = str(link_citations("Hot Jupiter [2000ApJ...529L..45C] & [2008A&A...481..529X]."))
    assert 'href="https://ui.adsabs.harvard.edu/abs/2000ApJ...529L..45C/abstract"' in out and "&amp; " in out
    assert "2008A&amp;A...481..529X</a>" in out


def test_write_outputs(tmp_path):
    out = tmp_path / "nested" / "star"
    path = write_outputs(make_report(), out)
    assert path == out / "report.html" and path.is_file()
    data = json.loads((out / "data.json").read_text())
    assert data["schema_version"] == 1
    Report.model_validate(data)
    (out / "report.html").write_text("stale")
    write_outputs(make_report(), out)
    assert "HD 209458" in (out / "report.html").read_text()


def test_header_shows_generation_date_and_version(tmp_path):
    html = render_html(make_report(), tmp_path)  # generated 2026-11-09 12:00 UTC
    header = html[html.index("<header>"):html.index("</header>")]
    assert "Generated 2026-11-09 12:00 UTC · star-report 0.1.0" in header


def test_print_version_expands_sources_and_sets_the_paper(tmp_path):
    report = make_report()
    screen = render_html(report, tmp_path)
    assert '<details id="sources">' in screen and "@page" not in screen
    printed = render_html(report, tmp_path, for_print=True, paper="a4")
    assert '<details id="sources" open>' in printed and "@page { size: a4;" in printed


def test_terminal_names_the_pdf_or_why_there_is_none(tmp_path):
    for pdf, line in (((tmp_path / "report.pdf", None), f"PDF: {tmp_path / 'report.pdf'}"),
                      ((None, "no Chrome found"), "PDF not written: no Chrome found")):
        console = Console(record=True, width=200)
        print_summary(make_report(), tmp_path / "report.html", console, pdf=pdf)
        assert line in console.export_text()


def test_terminal_summary(tmp_path):
    console = Console(record=True, width=110)
    print_summary(make_report(), tmp_path / "report.html", console)
    text = console.export_text()
    assert "HD 209458" in text and "TIC 420814525" in text and str(tmp_path / "report.html") in text
    assert len(re.findall(r"gaia_core\b", text)) == 1  # not gaia_core_dr3


def test_html_escaping(tmp_path):
    from star_report.models import ParamCell
    evil = "<script>alert(1)</script>&"
    base = make_report()
    ident = base.identity.model_copy(update={"main_name": evil, "warnings": [evil]})
    results = {k: v.model_copy(update={"status": "error", "error": evil})
               for k, v in base.results.items()}
    rows = [r.model_copy(update={"cells": {k: ParamCell(value=1.0, note=evil)
                                           for k in r.cells}}) for r in base.parameters]
    html = render_html(base.model_copy(update={"identity": ident, "results": results,
                                               "parameters": rows, "flags": [evil]}), tmp_path)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_link_citations_grouped():
    out = str(link_citations(
        "depth [2001ApJ...548..466B, 2002A&A...385..156G; 2003A&A...402..701B]. Not [2001 a]."))
    assert out.count('<a href="https://ui.adsabs.harvard.edu/abs/') == 3
    assert "466B</a>, <a" in out and "156G</a>; <a" in out
    assert out.startswith("depth <a") and out.endswith("402..701B</a>. Not [2001 a].")


def test_link_citations_escapes_html():
    out = str(link_citations("<b>bold</b> [2000ApJ...529L..45C]"))
    assert "<b>" not in out and "&lt;b&gt;" in out


def test_companions_section_toi700(tmp_path):
    html = render_html(make_report("TOI-700"), tmp_path)
    assert "TOI-700 d" in html and "700.01" in html


def test_companions_section_hd209458(tmp_path):
    assert "V0376 Peg" in render_html(make_report("HD_209458"), tmp_path)


def test_companions_status_labels_distinct(tmp_path):
    base = make_report("TOI-700")
    results = dict(base.results)
    results["vsx"] = results["vsx"].model_copy(update={"status": "error", "data": None, "error": "x"})
    html = render_html(base.model_copy(update={"results": results}), tmp_path)
    sec = html[html.index('id="variability"'):]
    assert "unavailable" in sec
    assert "no data found" in html[html.index('id="binarity"'):html.index('id="variability"')]


def test_terminal_planets_line(tmp_path):
    console = Console(record=True, width=110)
    print_summary(make_report("TOI-700"), tmp_path / "report.html", console)
    assert "Planets:" in console.export_text()


def test_terminal_planets_line_lists_ctois(tmp_path):
    report = make_report("TOI-700")
    exofop = report.results["exofop"]
    data = {**exofop.data, "ctois": [{"ctoi": "TIC 150428135.05", "disposition": None, "notes": None}]}
    results = {**report.results, "exofop": exofop.model_copy(update={"status": "ok", "data": data})}
    console = Console(record=True, width=110, file=io.StringIO())
    print_summary(report.model_copy(update={"results": results}), tmp_path / "r.html", console)
    assert "CTOIs: TIC 150428135.05" in console.export_text()


def _with(report, **updates):
    results = dict(report.results)
    for k, v in updates.items():
        results[k] = results[k].model_copy(update=v)
    return report.model_copy(update={"results": results})


_NSS_ORBIT = {"kind": "orbit", "type": "SB1", "period_d": 3.164209, "period_err": 0.000198,
              "ecc": 0.090952, "k1_kms": 3.662262, "inclination": None, "mass_ratio": None}
_NSS_ACCEL = {"kind": "acceleration", "type": "Acceleration9",
              "accel_ra": 0.249932, "accel_ra_err": 0.068566,
              "accel_dec": -0.834295, "accel_dec_err": 0.029093,
              "deriv_accel_ra": -9.824574, "deriv_accel_ra_err": 0.290533,
              "deriv_accel_dec": -0.642292, "deriv_accel_dec_err": 0.110981,
              "significance": 34.090904}
_NSS_TREND = {"kind": "trend", "type": "SecondDegreeTrendSB1",
              "mean_velocity": -14.171673, "mean_velocity_err": 1.692782,
              "first_deriv_velocity": 0.003772, "first_deriv_velocity_err": 0.006963,
              "second_deriv_velocity": 3.2e-05, "second_deriv_velocity_err": 4.3e-05}


def _binarity(rows, tmp_path):
    report = _with(make_report(), gaia_nss={"status": "ok", "data": rows})
    html = render_html(report, tmp_path)
    return html[html.index('id="binarity"'):html.index('id="variability"')]


def _tables(sec):
    """{heading: [row, ...]} for each table in a section; each row is a {header: cell} dict."""
    out = {}
    for heading, table in re.findall(r"<h3>(.*?)</h3>\s*<table>(.*?)</table>", sec, flags=re.S):
        head = re.findall(r"<th>(.*?)</th>", table)
        body = table[table.index("<tbody>"):]
        out[heading] = [dict(zip(head, re.findall(r"<td[^>]*>(.*?)</td>", tr), strict=True))
                        for tr in re.findall(r"<tr>(.*?)</tr>", body, flags=re.S)]
    return out


_ACCEL_HEADERS = ["Type", "Accel. RA (mas/yr²)", "Accel. Dec (mas/yr²)",
                  "d/dt accel. RA (mas/yr³)", "d/dt accel. Dec (mas/yr³)", "Significance"]


def test_binarity_puts_each_nss_kind_in_its_own_table(tmp_path):
    tables = _tables(_binarity([_NSS_ORBIT, _NSS_ACCEL, _NSS_TREND], tmp_path))
    assert tables["Gaia DR4 non-single-star orbits"] == [{
        "Type": "SB1", "Period (d)": "3.164", "Eccentricity": "0.091", "K1 (km/s)": "3.66",
        "Inclination (deg)": "", "Mass ratio": ""}]
    assert tables["Gaia DR4 astrometric accelerations"] == [dict(zip(_ACCEL_HEADERS, [
        "Acceleration9", "0.250 ± 0.069", "-0.834 ± 0.029", "-9.82 ± 0.29", "-0.64 ± 0.11",
        "34.1"]))]
    assert tables["Gaia DR4 RV trends"] == [{
        "Type": "SecondDegreeTrendSB1", "Mean RV (km/s)": "-14.17 ± 1.69",
        "dRV/dt (km/s/d)": "0.0038 ± 0.0070", "d²RV/dt² (km/s/d²)": "0.000032 ± 0.000043"}]


def test_binarity_renders_the_recorded_hd18284_solutions(tmp_path):
    """The parser's output for the recorded star: a Gaia DR4 AstroSpectroSB1 orbit."""
    ctx = make_ctx(identity=ref_identity("HD_18284"))
    rows = GaiaNss().parse(load_fixture("gaia_nss", "HD_18284"), ctx)
    tables = _tables(_binarity(rows, tmp_path))
    assert tables["Gaia DR4 non-single-star orbits"][0]["Period (d)"] == "1591.842"
    assert "Gaia DR4 astrometric accelerations" not in tables
    assert "Gaia DR4 RV trends" not in tables


def test_binarity_renders_rows_without_values(tmp_path):
    first_degree = {**_NSS_TREND, "type": "FirstDegreeTrendSB1", "second_deriv_velocity": None,
                    "second_deriv_velocity_err": None}
    bare = {k: None for k in _NSS_ACCEL} | {"kind": "acceleration"}
    tables = _tables(_binarity([bare, first_degree], tmp_path))
    assert tables["Gaia DR4 astrometric accelerations"] == [dict.fromkeys(_ACCEL_HEADERS, "")]
    assert tables["Gaia DR4 RV trends"] == [{
        "Type": "FirstDegreeTrendSB1", "Mean RV (km/s)": "-14.17 ± 1.69",
        "dRV/dt (km/s/d)": "0.0038 ± 0.0070", "d²RV/dt² (km/s/d²)": ""}]


def _unconfirmed(report):
    pos = report.identity.position.model_copy(update={"source": "simbad", "epoch": 2000.0})
    ident = report.identity.model_copy(update={"gaia_dr3_unconfirmed": True, "position": pos})
    return report.model_copy(update={"identity": ident})


def test_header_and_terminal_mark_an_unconfirmed_gaia_id(tmp_path):
    report = _unconfirmed(make_report())
    marked = "Gaia DR3 1779546757669063552 (from SIMBAD, unconfirmed)"
    assert marked in render_html(report, tmp_path)
    console = Console(record=True, width=200)
    print_summary(report, tmp_path / "r.html", console)
    assert marked in console.export_text()
    assert "(from SIMBAD, unconfirmed)" not in render_html(make_report(), tmp_path)


def test_binarity_leaves_a_missing_solution_type_blank(tmp_path):
    for row in (_NSS_ORBIT, _NSS_ACCEL, _NSS_TREND):
        sec = _binarity([{**row, "type": None}], tmp_path)
        assert "<td>None</td>" not in sec and "<tr><td></td>" in sec


def test_binarity_omits_empty_nss_tables(tmp_path):
    sec = _binarity([_NSS_ORBIT], tmp_path)
    assert "non-single-star orbits" in sec
    assert "astrometric accelerations" not in sec and "RV trends" not in sec
    sec = _binarity([_NSS_ACCEL], tmp_path)
    assert "non-single-star orbits" not in sec and "astrometric accelerations" in sec


def test_toi_rule_archive_ok_but_empty(tmp_path):
    base = make_report("TOI-700")
    arch = dict(base.results["exoplanet_archive"].data, tois=[])
    report = _with(base, exoplanet_archive={"data": arch})
    html = render_html(report, tmp_path)
    assert "(ExoFOP)" not in html and "TFOP disposition" not in html
    assert '<p class="muted">none</p>' in html
    assert not any(f.startswith("TOIs:") for f in derive.flags(
        report.identity, report.results, load_config(cwd=tmp_path).flags))
    console = Console(record=True, width=110)
    print_summary(report, tmp_path / "r.html", console)
    assert "TOIs:" not in console.export_text().split("Planets:")[1].splitlines()[0]


def test_toi_rule_archive_error_falls_back_to_exofop(tmp_path):
    base = make_report("TOI-700")
    report = _with(base, exoplanet_archive={"status": "error", "data": None, "error": "x"})
    html = render_html(report, tmp_path)
    assert "TFOP disposition" in html and "700.01" in html
    flags = derive.flags(report.identity, report.results, load_config(cwd=tmp_path).flags)
    assert any(f.startswith("TOIs: 700.01") for f in flags)
    console = Console(record=True, width=110)
    print_summary(report, tmp_path / "r.html", console)
    assert "TOIs: 700.01" in console.export_text()


def _summary(report, tmp_path):
    console = Console(record=True, width=110, file=io.StringIO())
    print_summary(report, tmp_path / "r.html", console)
    return console.export_text()


def _planets(text):
    return [line for line in text.splitlines() if line.startswith("Planets:")]


@pytest.mark.parametrize("update", [
    {"status": "error", "data": None, "error": "ConnectionError: down"},
    {"status": "timeout", "data": None, "error": "timed out after 30 s"},
    {"status": "skipped", "data": None, "error": "disabled in config"},
])
def test_terminal_planet_count_unknown_when_archive_did_not_answer(tmp_path, update):
    text = _summary(_with(make_report("TOI-700"), exoplanet_archive=update), tmp_path)
    assert _planets(text) == ["Planets: unknown; TOIs: 700.01, 700.02, 700.03, 700.04"]
    assert "0 confirmed" not in text


def test_terminal_planet_count_unknown_without_archive_result(tmp_path):
    base = make_report("TOI-700")
    results = {k: v for k, v in base.results.items() if k != "exoplanet_archive"}
    text = _summary(base.model_copy(update={"results": results}), tmp_path)
    assert _planets(text) == ["Planets: unknown; TOIs: 700.01, 700.02, 700.03, 700.04"]


def test_terminal_planet_count_from_archive(tmp_path):
    base = make_report("TOI-700")
    assert _planets(_summary(base, tmp_path)) == [
        "Planets: 4 confirmed; TOIs: 700.01, 700.02, 700.03, 700.04"]
    empty = _with(base, exoplanet_archive={"status": "empty", "data": {}})  # answered: none
    assert _planets(_summary(empty, tmp_path)) == [
        "Planets: 0 confirmed; TOIs: 700.01, 700.02, 700.03, 700.04"]


def test_header_shows_simbad_reference_count(tmp_path):
    report = make_report()
    html = render_html(report, tmp_path)
    header = html[html.index("<header>"):html.index("</header>")]
    assert "<p>F9V, V = 7.63, 48.0 pc · SIMBAD: 1203 references</p>" in header
    assert "F9V, V = 7.63, 48.0 pc · SIMBAD: 1203 references" in _summary(report, tmp_path)


def test_no_reference_count_without_simbad(tmp_path):
    report = _with(make_report(), simbad={"status": "error", "data": None, "error": "down"})
    assert "references" not in render_html(report, tmp_path)
    assert "references" not in _summary(report, tmp_path)


def _ads_report(llm):
    from star_report.models import SourceResult
    r = make_report()
    ads = SourceResult(source="ads", status="ok", data={"num_found": 1, "papers": [
        {"bibcode": "2008A&A...481..529X", "title": "T", "authors": [], "citation_count": 1}]})
    return r.model_copy(update={"results": {**r.results, "ads": ads}, "llm": llm})


def _ok_llm(cached=False):
    from star_report.models import LLMBlock
    return LLMBlock(status="ok", overview="A <b>star</b>.", model="claude-opus-5-5", from_cache=cached,
                    literature_summary="Transit seen [2008A&A...481..529X].",
                    cited_bibcodes=["2008A&A...481..529X"], bibcodes_sent=["2008A&A...481..529X"])


def test_llm_ok_renders(tmp_path):
    html = render_html(_ads_report(_ok_llm()), tmp_path)
    assert "LLM-written · claude-opus-5-5" in html and "(cached)" not in html
    assert "A &lt;b&gt;star&lt;/b&gt;." in html
    assert 'href="https://ui.adsabs.harvard.edu/abs/2008A&amp;A...481..529X/abstract">2008A&amp;A...481..529X</a>.' in html
    assert html.index("Transit seen") < html.index('class="papers"')
    assert "LLM sections not included" not in html
    assert "LLM-written · claude-opus-5-5 (cached)" in render_html(_ads_report(_ok_llm(True)), tmp_path)


def test_llm_failed_renders_reason_in_both_places(tmp_path):
    from star_report.models import LLMBlock
    html = render_html(_ads_report(LLMBlock(status="failed", reason="boom <x>")), tmp_path)
    assert html.count("LLM sections not included: boom &lt;x&gt;") == 2
    assert "LLM-written" not in html


def test_terminal_llm(tmp_path):
    console = Console(record=True, width=110)
    print_summary(_ads_report(_ok_llm()), tmp_path / "r.html", console)
    text = console.export_text()
    assert "A <b>star</b>." in text and "claude-opus-5-5" in text
    from star_report.models import LLMBlock
    console = Console(record=True, width=110)
    print_summary(_ads_report(LLMBlock(status="failed", reason="boom")), None, console)
    assert "LLM sections not included: boom" in console.export_text()


# ---- Gaia DR4 ----


def _section(html, name, end):
    return html[html.index(f'id="{name}"'):html.index(f'id="{end}"')]


def test_parameter_header_has_dr4_and_dr3(tmp_path):
    html = render_html(make_report(), tmp_path)
    assert "<th>Gaia DR4</th><th>Gaia DR3</th><th>TIC</th><th>SIMBAD</th>" in html


def test_ids_list_dr4_before_dr3(tmp_path):
    report = make_report("Barnards_star")
    for text in (render_html(report, tmp_path), _summary(report, tmp_path)):
        assert (text.index("Gaia DR4 4472832822427129472")
                < text.index("Gaia DR3 4472832130942575872"))


def test_terminal_parameter_columns(tmp_path):
    text = _summary(make_report(), tmp_path)
    assert re.search(r"Parameter\s+.\s+Gaia DR4\s+.\s+Gaia DR3\s+.\s+TIC\s+.\s+SIMBAD", text)


def test_ruwe_lines(tmp_path):
    sec = _section(render_html(make_report(), tmp_path), "binarity", "variability")
    assert "<p>Gaia DR4 RUWE: 1.00</p>" in sec and "<p>Gaia DR3 RUWE: " in sec


def test_no_ruwe_note(tmp_path):
    base = make_report()
    report = _with(base, gaia_core={"data": {**base.results["gaia_core"].data, "ruwe": None,
                                             "astrometry_origin": "gaia_source_environment"}})
    html = render_html(report, tmp_path)
    assert "Gaia DR4 gives no RUWE: its astrometry comes from gaia_source_environment." in html
    assert "Gaia DR4 RUWE:" not in html


_EPOCH = {"rv": {"n": 16, "ratio": 4.433, "std_kms": 56.8, "range_kms": 198.2, "span_d": 1450.8,
                 "outlier": 14.2},
          "scan": {"g_freq": 0.03187, "g_log_fap": -9.31, "g_sde": 11.3, "g_sig": 23.13,
                   "astro_freq": 0.04368, "astro_log_fap": -9.78, "astro_sig": 16.22}}


def test_dr4_variability_block(tmp_path):
    report = _with(make_report(), gaia_epoch_stats={"status": "ok", "data": _EPOCH})
    sec = _section(render_html(report, tmp_path), "variability", "inventory")
    assert "<h3>Gaia DR4 variability</h3>" in sec
    assert ("RVs: 16 epochs over 1451 d, σ = 56.8 km/s (4.4× the errors), range 198 km/s."
            in sec)
    assert "G periodogram peak 31.38 d (log FAP -9.3), scan-direction significance 23.1" in sec
    assert ("Astrometry: RUWE 1.00; scan-direction significance 16.2; circular-orbit "
            "periodogram peak 22.89 d (log FAP -9.8).") in sec


def test_dr4_variability_block_lines_left_out(tmp_path):
    report = _with(make_report(), gaia_epoch_stats={"status": "error", "data": None,
                                                    "error": "HTTP 503"})
    sec = _section(render_html(report, tmp_path), "variability", "inventory")
    assert "<h3>Gaia DR4 variability</h3>" in sec and "RVs:" not in sec
    assert "Astrometry: RUWE 1.00." in sec and "HTTP 503" in sec


def test_report_renders_when_dr4_failed(tmp_path):
    report = _with(make_report(), gaia_core={"status": "error", "data": None})
    html = render_html(report, tmp_path)
    assert "Gaia DR3 RUWE" in html and "Gaia DR4 RUWE" not in html


def test_new_dr4_binarity_tables(tmp_path):
    rows = [{"kind": "resolved_pair", "type": "ResolvedPairLinear", "secondary_id": "45",
             "sep_mas": 451.26, "sep_au": 198.16, "pa_deg": 77.06, "parallax": 2.277,
             "parallax_err": 0.130},
            {"kind": "rvs_orbit", "type": None, "period_d": 1597.068, "period_err": 5.565,
             "ecc": 0.2443, "k1_kms": 6.0725},
            {"kind": "masses", "type": None, "m1": 0.916, "m1_lower": 0.867, "m1_upper": 0.967,
             "m2": 0.406, "m2_lower": 0.391, "m2_upper": 0.420},
            {"kind": "exoplanet", "type": "DR3 planetary transit", "candidate_id": "Gaia-TROI-00104",
             "confirmed_id": None, "known_system": "HD209458", "origin": "Gaia DR3"}]
    report = _with(make_report(), gaia_nss={"status": "ok", "data": rows},
                   gaia_neighbors={"status": "ok", "data": [{"source_id": "45", "delta_g": 3.32}]})
    section = _section(render_html(report, tmp_path), "binarity", "variability")
    tables = _tables(section)
    # the spec: physical_flags is undocumented, so the pair is not called bound
    assert "Gaia DR4 fitted both stars of each pair with one parallax." in section
    assert "bound" not in section
    assert tables["Gaia DR4 resolved pairs"] == [{
        "Secondary (Gaia DR4)": "45", "Separation (&Prime;)": "0.451", "Separation (au)": "198",
        "PA (deg)": "77", "ΔG": "3.32", "Parallax (mas)": "2.277 ± 0.130",
        "Type": "ResolvedPairLinear"}]
    assert tables["Gaia DR4 RVS orbits"] == [{"Period (d)": "1597.068 ± 5.565",
                                              "Eccentricity": "0.244", "K1 (km/s)": "6.07"}]
    assert tables["Gaia DR4 companion masses"] == [{"M1 (M☉)": "0.916 (0.867–0.967)",
                                                    "M2 (M☉)": "0.406 (0.391–0.420)"}]
    assert tables["Gaia DR4 exoplanet candidates"] == [{
        "Candidate": "Gaia-TROI-00104", "Confirmed": "", "Known system": "HD209458",
        "Solution type": "DR3 planetary transit", "Origin": "Gaia DR3"}]

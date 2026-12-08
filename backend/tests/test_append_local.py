"""append_local: non-TBIA datasets appended beside the TBIA snapshot, flagged by data_source.

Runs the real pipeline (build -> append_local -> prepare) on the tiny export from
test_ingest.py, with one local dataset in provider (camelCase) shape.
"""

from __future__ import annotations

import json

import pytest

from ingest import append_local
from ingest.prepare import prepare
from tests.test_ingest import (  # noqa: F401 -- fixtures are used by name
    KEPT, REGISTRY, db_path, export_csv, manifest_path, q, run_build, run_inspect,
)

LOCAL_DS = "naturedb-test-9"


def _provider(unit_id, **kw):
    row = {
        "naturedbUnitID": unit_id, "occurrenceID": f"https://n2t.net/ark:/1/{unit_id}",
        "catalogNumber": str(unit_id), "created": "20230722 033400",
        "modified": "20250102 145414", "license": "CC-BY-NC",
        "basisOfRecord": "PreservedSpecimen", "recordNumber": "2506",
        "recordedBy": "C. E. Chang", "associatedMedia": "http://x/PPI_1-l.jpg",
        "year": 2019, "month": 10, "day": 12,
        "decimalLatitude": 22.6, "decimalLongitude": 120.6,
        "scientificName": "Rosa canina", "taxonRank": "Species",
        "kingdom": "Plantae", "family": None,
    }
    row.update(kw)
    return row


LOCAL_ROWS = [
    _provider(1),                                     # complete: score 4
    _provider(2, year=11980),                         # typo year -> no standard_date
    _provider(3, year=1980, day=None),                # partial date -> no standard_date
    _provider(4, decimalLatitude=None, associatedMedia=None,
              scientificName=None, taxonRank=None),   # gaps
    _provider(5, decimalLatitude=95.0),               # out of range -> no coordinates
]


@pytest.fixture
def local_setup(tmp_path):
    data = tmp_path / "ppi.jsonl"
    data.write_text("\n".join(json.dumps(r) for r in LOCAL_ROWS) + "\n", encoding="utf-8")
    reg = json.loads(json.dumps(REGISTRY))
    reg["institutions"]["LOC"] = {"name": "Local Herbarium", "datasets": {LOCAL_DS: {
        "code": "LOC", "name": "Local Herbarium (LOC)", "groups": ["Plantae"],
        "local": {"source": "naturedb", "file": str(data), "id_prefix": "loc-"},
    }}}
    path = tmp_path / "registry.json"
    path.write_text(json.dumps(reg, ensure_ascii=False), encoding="utf-8")
    return str(path)


def _pipeline(monkeypatch, export_csv, db_path, registry, manifest_path):
    run_build(monkeypatch, export_csv, db_path, registry, manifest_path)
    append_local.append(db_path, registry)
    prepare(db_path)


def test_build_marks_every_row_tbia(monkeypatch, export_csv, db_path, local_setup,
                                    manifest_path):
    run_build(monkeypatch, export_csv, db_path, local_setup, manifest_path)
    assert q(db_path, "SELECT data_source, count(*) FROM occurrence GROUP BY 1") == [
        ("tbia", KEPT)]


def test_append_adds_flagged_rows_and_leaves_tbia_alone(monkeypatch, export_csv, db_path,
                                                        local_setup, manifest_path):
    _pipeline(monkeypatch, export_csv, db_path, local_setup, manifest_path)
    got = dict(q(db_path, "SELECT data_source, count(*) FROM occurrence GROUP BY 1"))
    assert got == {"tbia": KEPT, "naturedb": len(LOCAL_ROWS)}
    # occurrence_id is not in the fixture export, so it is not checked here.
    row = q(db_path, """SELECT institution_code, tbia_dataset_id, scientific_name, taxon_rank,
                               groups FROM occurrence WHERE id = 'loc-1'""")
    assert row == [("LOC", LOCAL_DS, "Rosa canina", "species", ["Plantae"])]


def test_completeness_flags_come_from_prepare(monkeypatch, export_csv, db_path, local_setup,
                                              manifest_path):
    _pipeline(monkeypatch, export_csv, db_path, local_setup, manifest_path)
    flags = {r[0]: r[1:] for r in q(db_path, """
        SELECT id, has_identification, has_coordinates, has_date, has_media, completeness_score
        FROM occurrence WHERE data_source = 'naturedb'""")}
    assert flags["loc-1"] == (True, True, True, True, 4)
    assert flags["loc-2"][2] is False    # year 11980
    assert flags["loc-3"][2] is False    # no day
    assert flags["loc-4"] == (False, False, True, False, 1)
    assert flags["loc-5"][1] is False    # latitude 95


def test_dataset_row_is_rolled_up(monkeypatch, export_csv, db_path, local_setup,
                                  manifest_path):
    _pipeline(monkeypatch, export_csv, db_path, local_setup, manifest_path)
    assert q(db_path, """SELECT institution_code, in_registry, num_of_rows, n_identified,
                                n_with_media FROM dataset WHERE tbia_dataset_id = ?""",
             [LOCAL_DS]) == [("LOC", True, 5, 4, 4)]


def test_append_is_idempotent(monkeypatch, export_csv, db_path, local_setup, manifest_path):
    _pipeline(monkeypatch, export_csv, db_path, local_setup, manifest_path)
    append_local.append(db_path, local_setup)
    prepare(db_path)
    assert q(db_path, "SELECT count(*), count(DISTINCT id) FROM occurrence") == [
        (KEPT + len(LOCAL_ROWS), KEPT + len(LOCAL_ROWS))]
    assert q(db_path, "SELECT count(*) FROM dataset WHERE tbia_dataset_id = ?",
             [LOCAL_DS]) == [(1,)]


def test_backfills_a_store_built_before_the_flag(monkeypatch, export_csv, db_path,
                                                 local_setup, manifest_path):
    import duckdb
    run_build(monkeypatch, export_csv, db_path, local_setup, manifest_path)
    con = duckdb.connect(db_path)
    con.execute("ALTER TABLE occurrence DROP COLUMN data_source")
    con.close()
    append_local.append(db_path, local_setup)
    assert dict(q(db_path, "SELECT data_source, count(*) FROM occurrence GROUP BY 1")) == {
        "tbia": KEPT, "naturedb": len(LOCAL_ROWS)}


def test_refuses_a_dataset_id_that_tbia_rows_use(monkeypatch, tmp_path, export_csv, db_path,
                                                 manifest_path):
    """A local entry reusing a TBIA dataset id must not delete TBIA's rows."""
    data = tmp_path / "x.jsonl"
    data.write_text(json.dumps(_provider(1)) + "\n", encoding="utf-8")
    reg = json.loads(json.dumps(REGISTRY))
    reg["institutions"]["LOC"] = {"name": "L", "datasets": {"ds-gbif": {
        "local": {"source": "naturedb", "file": str(data), "id_prefix": "loc-"}}}}
    path = tmp_path / "reg.json"
    path.write_text(json.dumps(reg), encoding="utf-8")
    run_build(monkeypatch, export_csv, db_path, str(path), manifest_path)
    with pytest.raises(SystemExit):
        append_local.append(db_path, str(path))
    assert q(db_path, "SELECT count(*) FROM occurrence WHERE tbia_dataset_id = 'ds-gbif'") == [
        (2,)]


def test_build_and_inspect_do_not_report_local_datasets_missing(monkeypatch, tmp_path,
                                                                export_csv, db_path,
                                                                local_setup, manifest_path,
                                                                capsys):
    run_build(monkeypatch, export_csv, db_path, local_setup, manifest_path)
    assert LOCAL_DS not in capsys.readouterr().out
    summary, _ = run_inspect(monkeypatch, export_csv, tmp_path / "out", local_setup,
                             manifest_path)
    assert LOCAL_DS not in summary

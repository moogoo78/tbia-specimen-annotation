"""Append non-TBIA ("local") datasets to a built store, kept apart by ``data_source``.

Some sources reach us without going through TBIA. The first is PPI (國立屏東科技大學森林系
植物標本館), exported straight from NatureDB in TBIA's provider shape. Its rows join the
same ``occurrence`` table as TBIA's, so every search, facet, record page and export works
on them unchanged. Two things keep them separate:

* ``occurrence.data_source`` — ``'tbia'`` for everything ``build.py`` loads, the
  source's own name (e.g. ``'naturedb'``) here. Filter on it, count by it, or
  ``DELETE ... WHERE data_source <> 'tbia'`` to get the pure TBIA snapshot back.
* The rows live **outside** the store, in a file under ``data/`` that registry.json
  names. ``build.py`` deletes and recreates the store on every TBIA refresh, so a
  row inserted only into DuckDB would vanish at the next refresh. The file is the
  durable copy and this step is replayable from it.

A dataset is local when its registry.json entry carries ``local``::

    "PPI": { "name": "...", "datasets": { "naturedb-ppi-5": {
        "code": "PPI", "name": "...", "groups": ["Plantae"],
        "local": { "source": "naturedb", "file": "local/ppi-tbia.jsonl",
                   "id_prefix": "ppi-", "rights_holder": "..." } } } }

``file`` is relative to ``data/`` and holds one TBIA *provider-API* record per line
(camelCase DwC, as NatureDB's ``/tbia/v2/occurrence`` serves it), plus
``naturedbUnitID``. Mapping the provider shape onto the export's columns means
deriving what TBIA's own ETL would have added:

* ``id`` = ``id_prefix`` + the NatureDB unit id. This is the key annotations hang on,
  so it is the one value that never changes. A page URL follows catalog-number
  edits, and TBIA's 24-hex ObjectIds cannot collide with it.
* ``occurrence_id`` = the provider's occurrenceID (ARK, else page URL), unchanged.
  If TBIA ever harvests the source itself, that is the crosswalk key for moving
  annotations onto TBIA's copy before the local one is retired.
* ``standard_date`` only from a complete, plausible year/month/day. TBIA leaves
  partial dates NULL too, and NatureDB holds typo years (0072, 11980). A wrong
  date must surface as a gap to fix, not as a confident value.
* ``bio_group`` and missing higher ranks (phylum…order + Chinese names) come from
  the TBIA rows already in the store, by kingdom + family. That keeps the vocabulary
  TBIA's own and invents nothing.

Idempotent: each local dataset's rows and its ``dataset`` row are deleted, then
re-inserted. Run between build and prepare; ``prepare`` derives the completeness
flags and fills the dataset roll-up for these rows like any other::

    python -m ingest.append_local --db ../data/tbia.new.duckdb
    python -m ingest.prepare      --db ../data/tbia.new.duckdb
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from datetime import date

import duckdb

from ingest.common import DATA, DEFAULT_DB, DEFAULT_REGISTRY, load_registry

TBIA = "tbia"
EARLIEST_YEAR = 1800

# Provider-API fields as typed columns for read_json: a declared schema, so a
# file whose first rows happen to be all-null cannot make DuckDB guess wrong.
PROVIDER_COLUMNS = {
    "naturedbUnitID": "BIGINT",
    "occurrenceID": "VARCHAR", "catalogNumber": "VARCHAR",
    "created": "VARCHAR", "modified": "VARCHAR",
    "license": "VARCHAR", "basisOfRecord": "VARCHAR", "recordNumber": "VARCHAR",
    "recordedBy": "VARCHAR", "datasetName": "VARCHAR", "datasetID": "VARCHAR",
    "resourceContacts": "VARCHAR", "associatedMedia": "VARCHAR",
    "mediaLicense": "VARCHAR", "organismQuantity": "VARCHAR",
    "organismQuantityType": "VARCHAR", "references": "VARCHAR",
    "typeStatus": "VARCHAR", "preparations": "VARCHAR", "locality": "VARCHAR",
    "verbatimLongitude": "VARCHAR", "verbatimLatitude": "VARCHAR",
    "verbatimCoordinateSystem": "VARCHAR", "verbatimSRS": "VARCHAR",
    "coordinateUncertaintyInMeters": "VARCHAR", "dataGeneralizations": "BOOLEAN",
    "decimalLatitude": "DOUBLE", "decimalLongitude": "DOUBLE",
    "county": "VARCHAR", "municipality": "VARCHAR", "verbatimEventDate": "VARCHAR",
    "year": "BIGINT", "month": "BIGINT", "day": "BIGINT",
    "verbatimScientificName": "VARCHAR", "verbatimVernacularName": "VARCHAR",
    "taxonID": "VARCHAR", "scientificName": "VARCHAR",
    "scientificNameAuthorship": "VARCHAR", "vernacularName": "VARCHAR",
    "scientificNameID": "VARCHAR", "taxonRank": "VARCHAR",
    "sensitiveCategory": "VARCHAR",
    "kingdom": "VARCHAR", "kingdomChinese": "VARCHAR",
    "phylum": "VARCHAR", "phylumChinese": "VARCHAR",
    "class": "VARCHAR", "classChinese": "VARCHAR",
    "order": "VARCHAR", "orderChinese": "VARCHAR",
    "family": "VARCHAR", "familyChinese": "VARCHAR",
    "genus": "VARCHAR", "genusChinese": "VARCHAR",
}

# Higher-taxon columns filled from TBIA's own rows (by kingdom + family) when the file lacks them.
LINEAGE_FILL = ("bio_group", "kingdom_c", "phylum", "phylum_c", "class", "class_c",
                "order", "order_c")


def sql_str(value) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def local_datasets(reg: dict) -> list[dict]:
    """Every registry dataset with a ``local`` block, flattened with its institution."""
    out = []
    for section in ("institutions", "aggregators"):
        for code, src in reg.get(section, {}).items():
            for ds_id, ds in (src.get("datasets") or {}).items():
                loc = ds.get("local")
                if not loc:
                    continue
                for key in ("source", "file", "id_prefix"):
                    if not loc.get(key):
                        sys.exit(f"registry {code}/{ds_id}: local.{key} is required")
                if loc["source"] == TBIA:
                    sys.exit(f"registry {code}/{ds_id}: local.source may not be "
                             f"'{TBIA}' — that value marks the TBIA snapshot")
                out.append({
                    "tbia_dataset_id": ds_id,
                    "institution_code": code,
                    "institution_name": src.get("name") or code,
                    "dataset_code": ds.get("code"),
                    "dataset_name": ds.get("name"),
                    "groups": ds.get("groups") or None,
                    "source": loc["source"],
                    "file": os.path.join(DATA, loc["file"]),
                    "id_prefix": loc["id_prefix"],
                    "rights_holder": loc.get("rights_holder") or src.get("name") or code,
                })
    return out


def ensure_data_source(con) -> None:
    """Stores built before the flag existed hold only TBIA rows: backfill them as such."""
    have = {r[0] for r in con.execute(
        "SELECT column_name FROM duckdb_columns() WHERE table_name = 'occurrence'"
    ).fetchall()}
    if "data_source" not in have:
        print("  adding occurrence.data_source (existing rows -> 'tbia')")
        con.execute(f"ALTER TABLE occurrence ADD COLUMN data_source VARCHAR "
                    f"DEFAULT {sql_str(TBIA)}")
        con.execute(f"UPDATE occurrence SET data_source = {sql_str(TBIA)}")


def occurrence_columns(con) -> list[str]:
    return [r[0] for r in con.execute(
        "SELECT column_name FROM duckdb_columns() WHERE table_name = 'occurrence'"
    ).fetchall()]


def build_lineage_lookup(con) -> None:
    """(kingdom, family) -> most common bio_group / higher ranks, from the TBIA rows only.

    Kingdom is part of the key because family names are not unique across codes:
    a botanical and a zoological family can share a name."""
    have = set(occurrence_columns(con))
    if not {"kingdom", "family"} <= have:
        # A store without the keys cannot fill anything: an empty lookup keeps
        # the append's SQL the same shape.
        cols = ", ".join(f'NULL::VARCHAR AS "{c}"' for c in ("kingdom", "family", *LINEAGE_FILL))
        con.execute(f"CREATE OR REPLACE TEMP TABLE family_lineage AS SELECT {cols} LIMIT 0")
        return
    aggs = ", ".join(f'mode("{c}") AS "{c}"' if c in have else f'NULL::VARCHAR AS "{c}"'
                     for c in LINEAGE_FILL)
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE family_lineage AS
        SELECT kingdom, family, {aggs}
        FROM occurrence
        WHERE data_source = {sql_str(TBIA)} AND family IS NOT NULL AND family <> ''
        GROUP BY kingdom, family
    """)


def select_sql(ds: dict) -> str:
    """Provider JSONL -> the occurrence columns, in SQL so a 20k-row file takes a second."""
    cols = "{" + ", ".join(f"{sql_str(k)}: {sql_str(v)}"
                           for k, v in PROVIDER_COLUMNS.items()) + "}"
    this_year = date.today().year
    groups = ("NULL" if not ds["groups"] else
              "[" + ", ".join(sql_str(g) for g in ds["groups"]) + "]::VARCHAR[]")
    fill = ",\n".join(f'  coalesce(nullif(s."{_provider_name(c)}", \'\'), f."{c}") AS "{c}"'
                      if _provider_name(c) else f'  f."{c}" AS "{c}"'
                      for c in LINEAGE_FILL)
    return f"""
    SELECT
      {sql_str(ds['id_prefix'])} || s."naturedbUnitID"::VARCHAR AS id,
      try_strptime(s.created,  '%Y%m%d %H%M%S') AS created,
      try_strptime(s.modified, '%Y%m%d %H%M%S') AS modified,
      CASE WHEN s.year BETWEEN {EARLIEST_YEAR} AND {this_year}
           THEN TRY_CAST(printf('%04d-%02d-%02d', s.year, s.month, s.day) AS TIMESTAMP)
      END AS standard_date,
      CASE WHEN s."decimalLatitude" BETWEEN -90 AND 90
            AND s."decimalLongitude" BETWEEN -180 AND 180
           THEN s."decimalLatitude" END AS standard_latitude,
      CASE WHEN s."decimalLatitude" BETWEEN -90 AND 90
            AND s."decimalLongitude" BETWEEN -180 AND 180
           THEN s."decimalLongitude" END AS standard_longitude,
      s."associatedMedia"               AS associated_media,
      s."basisOfRecord"                 AS basis_of_record,
      s."catalogNumber"                 AS catalog_number,
      s."coordinateUncertaintyInMeters" AS coordinate_uncertainty_in_meters,
      s."dataGeneralizations"           AS data_generalizations,
      {sql_str(ds['dataset_name'])}     AS dataset_name,
      {sql_str(ds['tbia_dataset_id'])}  AS tbia_dataset_id,
      s."verbatimEventDate"             AS event_date,
      s.county, s.municipality, s.license, s.locality,
      s."mediaLicense"                  AS media_license,
      s."occurrenceID"                  AS occurrence_id,
      s."organismQuantity"              AS organism_quantity,
      s."organismQuantityType"          AS organism_quantity_type,
      s."verbatimScientificName"        AS original_scientific_name,
      s.preparations                    AS preservation,
      s."recordedBy"                    AS recorded_by,
      s."recordNumber"                  AS record_number,
      s."references"                    AS "references",
      s."resourceContacts"              AS resource_contacts,
      {sql_str(ds['rights_holder'])}    AS rights_holder,
      s."sensitiveCategory"             AS sensitive_category,
      try_strptime(s.created,  '%Y%m%d %H%M%S') AS source_created,
      try_strptime(s.modified, '%Y%m%d %H%M%S') AS source_modified,
      s."verbatimScientificName"        AS source_scientific_name,
      s."verbatimVernacularName"        AS source_vernacular_name,
      s."typeStatus"                    AS type_status,
      s."verbatimCoordinateSystem"      AS verbatim_coordinate_system,
      s."verbatimLatitude"              AS verbatim_latitude,
      s."verbatimLongitude"             AS verbatim_longitude,
      s."verbatimSRS"                   AS verbatim_srs,
      s."scientificNameID"              AS scientific_name_id,
      s."taxonID"                       AS taxon_id,
      s."scientificName"                AS scientific_name,
      s."scientificNameAuthorship"      AS name_author,
      lower(s."taxonRank")              AS taxon_rank,
      s."vernacularName"                AS common_name_c,
      s.kingdom,
      s.family, s."familyChinese" AS family_c,
      s.genus,  s."genusChinese"  AS genus_c,
{fill},
      {sql_str(ds['institution_code'])} AS institution_code,
      {sql_str(ds['institution_name'])} AS institution_name,
      {sql_str(ds['dataset_code']) if ds['dataset_code'] else 'NULL'} AS dataset_code,
      {groups}                          AS groups,
      {sql_str(ds['source'])}           AS data_source
    FROM read_json({sql_str(ds['file'])}, format='newline_delimited',
                   columns={cols}) AS s
    LEFT JOIN family_lineage f ON f.family = s.family AND f.kingdom = s.kingdom
    """


def insert_rows(con, ds: dict) -> None:
    """INSERT BY NAME, limited to the columns the store has.

    A real store always has every mapped column (build.py enforces the export's
    column manifest), so nothing is dropped there. Anything that is dropped is
    reported, never lost silently.
    """
    have = occurrence_columns(con)
    produced = [r[0] for r in con.execute(f"DESCRIBE {select_sql(ds)}").fetchall()]
    dropped = [c for c in produced if c not in have]
    if dropped:
        print(f"  store has no column(s) {', '.join(dropped)} — not loaded")
    keep = ", ".join(f'"{c}"' for c in produced if c in have)
    con.execute(f"INSERT INTO occurrence BY NAME SELECT {keep} FROM ({select_sql(ds)})")


def _provider_name(col: str) -> str | None:
    """The provider field that carries an occurrence lineage column, if it has one."""
    if col == "bio_group":
        return None
    if col.endswith("_c"):
        return col[:-2] + "Chinese"
    return col


def append(db_path: str, registry_path: str) -> None:
    if not os.path.exists(db_path):
        sys.exit(f"DuckDB not found: {db_path}")
    datasets = local_datasets(load_registry(registry_path))
    if not datasets:
        print("registry lists no local datasets — nothing to append")
        return
    for ds in datasets:
        if not os.path.exists(ds["file"]):
            sys.exit(f"{ds['institution_code']}/{ds['tbia_dataset_id']}: "
                     f"file not found: {ds['file']}")

    t0 = time.time()
    con = duckdb.connect(db_path)
    try:
        con.execute("PRAGMA threads=4")
        ensure_data_source(con)
        build_lineage_lookup(con)
        n_tbia = con.execute(
            f"SELECT count(*) FROM occurrence WHERE data_source = {sql_str(TBIA)}"
        ).fetchone()[0]

        for ds in datasets:
            did = sql_str(ds["tbia_dataset_id"])
            print(f"\n{ds['institution_code']} / {ds['tbia_dataset_id']} "
                  f"<- {os.path.relpath(ds['file'], DATA)}")
            foreign = con.execute(
                f"SELECT count(*) FROM occurrence WHERE tbia_dataset_id = {did} "
                f"AND data_source <> {sql_str(ds['source'])}").fetchone()[0]
            if foreign:
                sys.exit(f"  {foreign:,} rows of another source already use this "
                         "dataset id — refusing to delete them")
            con.execute("BEGIN")
            con.execute(f"DELETE FROM occurrence WHERE tbia_dataset_id = {did}")
            insert_rows(con, ds)
            n, n_ids = con.execute(
                f"SELECT count(*), count(DISTINCT id) FROM occurrence "
                f"WHERE tbia_dataset_id = {did}").fetchone()
            if n != n_ids:
                con.execute("ROLLBACK")
                sys.exit(f"  {n - n_ids} duplicate id(s) — is naturedbUnitID unique?")
            clash = con.execute(
                f"SELECT count(*) FROM occurrence WHERE data_source <> {sql_str(ds['source'])} "
                f"AND id IN (SELECT id FROM occurrence WHERE tbia_dataset_id = {did})"
            ).fetchone()[0]
            if clash:
                con.execute("ROLLBACK")
                sys.exit(f"  {clash} id(s) collide with another source's rows")
            # prepare.py fills the n_* roll-ups only on rows that already exist.
            con.execute(f"DELETE FROM dataset WHERE tbia_dataset_id = {did}")
            groups = ("NULL" if not ds["groups"] else
                      "[" + ", ".join(sql_str(g) for g in ds["groups"]) + "]::VARCHAR[]")
            con.execute(f"""
                INSERT INTO dataset BY NAME
                SELECT {did} AS tbia_dataset_id,
                       {sql_str(ds['dataset_name'])} AS dataset_name,
                       {sql_str(ds['rights_holder'])} AS rights_holder,
                       {sql_str(ds['institution_code'])} AS institution_code,
                       {sql_str(ds['institution_name'])} AS institution_name,
                       {sql_str(ds['dataset_code']) if ds['dataset_code'] else 'NULL'}
                           AS dataset_code,
                       {groups} AS groups,
                       true AS in_registry,
                       {n} AS num_of_rows,
                       0 AS n_source_dataset_ids
            """)
            con.execute("COMMIT")
            print(f"  {n:,} rows (data_source = '{ds['source']}')")

        after = con.execute(
            f"SELECT count(*) FROM occurrence WHERE data_source = {sql_str(TBIA)}"
        ).fetchone()[0]
        if after != n_tbia:
            sys.exit(f"TBIA rows changed {n_tbia:,} -> {after:,}: a local dataset id "
                     "shadows a TBIA one")
        print("\n  rows by data_source:")
        for src, rows in con.execute(
            "SELECT data_source, count(*) FROM occurrence GROUP BY 1 ORDER BY 2 DESC"
        ).fetchall():
            print(f"    {src:<10} {rows:>10,}")
    finally:
        con.close()

    print(f"\nDone in {time.time() - t0:.1f}s -> {db_path}")
    print("Completeness flags for the new rows come from prepare — run it next.")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=DEFAULT_DB, help="built DuckDB store to append to")
    ap.add_argument("--registry", default=DEFAULT_REGISTRY, help="registry JSON")
    args = ap.parse_args()
    append(args.db, args.registry)


if __name__ == "__main__":
    main()

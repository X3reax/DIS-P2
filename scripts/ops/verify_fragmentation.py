"""Check that the regional fragments are correct (completeness, disjointness, reconstruction).

    docker compose run --rm init-global-db \
        python -m scripts.ops.verify_fragmentation
"""
import os
import sys

from sqlalchemy import create_engine, text

from lumigrid.config import parse_region_url_map
from lumigrid.database import split_multi_host_url

results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))


def main() -> int:
    global_url = os.environ["GLOBAL_DATABASE_URL"]
    regional = parse_region_url_map(os.environ["REGIONAL_DATABASE_URLS"])
    ids_by_region: dict[str, set[str]] = {}

    for region, url in regional.items():
        single_url, connect_args = split_multi_host_url(url)
        with create_engine(single_url, connect_args=connect_args).connect() as conn:
            rows = conn.execute(text("SELECT id::text, region_id FROM market_participant")).all()
            ids_by_region[region] = {r[0] for r in rows}

            foreign = {r[1] for r in rows if r[1] != region}
            check(f"[{region}] only own-region participants", not foreign,
                  f"{len(rows)} rows" if not foreign else f"foreign regions: {sorted(foreign)}")

            for table in ("wallet", "installation"):
                orphans = conn.execute(text(
                    f"SELECT count(*) FROM {table} t WHERE NOT EXISTS "
                    f"(SELECT 1 FROM market_participant p WHERE p.id = t.participant_id)")).scalar()
                check(f"[{region}] {table} rows owned by a local participant", orphans == 0,
                      f"{orphans} orphans" if orphans else "ok")

    seen: dict[str, str] = {}
    duplicates = []
    for region, ids in ids_by_region.items():
        for pid in ids:
            if pid in seen:
                duplicates.append((pid, seen[pid], region))
            seen[pid] = region
    check("disjointness (no participant in two regions)", not duplicates,
          f"{len(duplicates)} duplicates" if duplicates else f"{len(seen)} participants")

    global_single_url, global_connect_args = split_multi_host_url(global_url)
    with create_engine(global_single_url, connect_args=global_connect_args).connect() as conn:
        users = conn.execute(text(
            "SELECT id::text, region_id FROM users WHERE role = 'MARKET_PARTICIPANT'")).all()
        tables = {r[0] for r in conn.execute(text(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"))}

    global_ids = {u[0] for u in users}
    union = set().union(*ids_by_region.values()) if ids_by_region else set()
    check("completeness (every global user is in a regional fragment)", global_ids <= union,
          f"missing: {len(global_ids - union)}")
    check("reconstruction (union of fragments == global participants)", union == global_ids,
          f"regional-only: {len(union - global_ids)}")
    wrong = [u[0] for u in users if seen.get(u[0]) != u[1]]
    check("global users.region_id matches the fragment that stores them", not wrong,
          f"{len(wrong)} mismatches")
    leaked = tables & {"wallet", "device", "installation", "orders", "trades",
                       "wallet_ledger", "market_participant"}
    check("global database holds no regional data", not leaked,
          f"found: {sorted(leaked)}" if leaked else "ok")

    width = max(len(n) for n, _, _ in results)
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}  {name.ljust(width)}  {detail}")
    return 0 if all(ok for _, ok, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
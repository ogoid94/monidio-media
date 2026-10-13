"""Adversarial stress and invariance test harness for Milestone M0.6.

Empirically challenges:
1. Absence of host port mappings in compose.yaml app service (regex + AST + fuzzing).
2. Memory ceiling enforcement across concurrent and phase-specific execution states.
3. Startup dependency graph topology, healthcheck conditions, and cycle prevention.
4. Volume declarations, mount target consistency, and bind mount absence.
5. Backup catalog exclusion vs user data preservation invariant verification.
"""

from __future__ import annotations

import os
import re
from typing import Any

import yaml

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__))))
COMPOSE_PATH = os.path.join(REPO_ROOT, "compose.yaml")
BACKUP_SH_PATH = os.path.join(REPO_ROOT, "backup", "backup.sh")
RESTORE_SH_PATH = os.path.join(REPO_ROOT, "backup", "restore_test.sh")


# ===========================================================================
# 1. Adversarial Regex & Syntax Mining: No Ports in App Service
# ===========================================================================


def test_adversarial_app_ports_absence() -> None:
    """Stress-test compose.yaml to ensure app service NEVER publishes host ports."""
    assert os.path.isfile(COMPOSE_PATH), f"compose.yaml missing at {COMPOSE_PATH}"

    with open(COMPOSE_PATH, encoding="utf-8") as f:
        raw_text = f.read()

    # 1. Parse via PyYAML AST
    compose_data = yaml.safe_load(raw_text)
    services = compose_data.get("services", {})
    assert "app" in services, "app service must be defined in compose.yaml"
    app_service = services["app"]

    # Invariant: 'ports' key must not exist in dict
    assert "ports" not in app_service, (
        f"CRITICAL VIOLATION: 'ports' key found in app service: {app_service.get('ports')}"
    )

    # Invariant: network_mode must not be 'host'
    assert app_service.get("network_mode") != "host", (
        "CRITICAL VIOLATION: app service cannot use host network mode"
    )

    # Invariant: internal expose only
    assert "expose" in app_service, "app service must use internal 'expose' instead of 'ports'"
    assert "8000" in [str(p) for p in app_service["expose"]], (
        "app service must expose internal port 8000"
    )

    # 2. Extract app text block by line indentation
    lines = raw_text.splitlines()
    in_app = False
    app_lines: list[str] = []
    for line in lines:
        if re.match(r"^ {2}app:\s*$", line):
            in_app = True
            app_lines.append(line)
            continue
        if in_app:
            # Service block ends when an outdented or sibling service line appears
            if (
                re.match(r"^ {2}[a-zA-Z0-9_-]+:\s*$", line)
                or re.match(r"^[a-zA-Z0-9_-]+:\s*$", line)
            ):
                break
            app_lines.append(line)

    app_block = "\n".join(app_lines)

    # Fuzzing regexes for port-publishing patterns
    adversarial_regexes = [
        re.compile(r"^\s*ports\s*:", re.MULTILINE | re.IGNORECASE),
        re.compile(r"[\"']ports[\"']\s*:", re.IGNORECASE),
        re.compile(r"ports\s*:\s*\[", re.IGNORECASE),
        re.compile(r"-\s*[\"']?\d+:\d+[\"']?", re.IGNORECASE),  # e.g., - "8000:8000"
        re.compile(r"published\s*:\s*\d+", re.IGNORECASE),
    ]

    for rgx in adversarial_regexes:
        matches = rgx.findall(app_block)
        assert not matches, (
            f"Adversarial pattern '{rgx.pattern}' matched inside app block: {matches}\n"
            f"Block content:\n{app_block}"
        )


# ===========================================================================
# 2. Memory Ceiling Rigorous Arithmetic & Phase Invariants
# ===========================================================================


def _parse_memory_bytes(mem_val: Any) -> int:
    """Robust memory string parser supporting m, mb, g, gb, k, kb and ints."""
    if isinstance(mem_val, (int, float)):
        return int(mem_val)
    if not isinstance(mem_val, str):
        raise ValueError(f"Unknown memory type: {type(mem_val)}")

    val = mem_val.strip().lower()
    match = re.match(r"^(\d+(?:\.\d+)?)\s*([a-z]+)?$", val)
    if not match:
        raise ValueError(f"Cannot parse memory string: {mem_val}")

    amount = float(match.group(1))
    unit = match.group(2) or "b"

    multipliers = {
        "b": 1,
        "k": 1024,
        "kb": 1024,
        "m": 1024 * 1024,
        "mb": 1024 * 1024,
        "g": 1024 * 1024 * 1024,
        "gb": 1024 * 1024 * 1024,
    }
    if unit not in multipliers:
        raise ValueError(f"Unknown memory unit: {unit}")

    return int(amount * multipliers[unit])


def test_adversarial_memory_budget_arithmetic() -> None:
    """Verify total concurrent peak memory <= 2650 MB and service limits."""
    with open(COMPOSE_PATH, encoding="utf-8") as f:
        compose_data = yaml.safe_load(f)

    services = compose_data.get("services", {})
    parsed_mb: dict[str, int] = {}

    for name, cfg in services.items():
        mem_limit = cfg.get("mem_limit")
        assert mem_limit is not None, f"Service '{name}' is missing mem_limit directive!"
        parsed_mb[name] = _parse_memory_bytes(mem_limit) // (1024 * 1024)

    # Invariant: exact expected limits
    assert parsed_mb["db"] == 1024, f"db expected 1024m, got {parsed_mb['db']}m"
    assert parsed_mb["migrate"] == 256, f"migrate expected 256m, got {parsed_mb['migrate']}m"
    assert parsed_mb["app"] == 512, f"app expected 512m, got {parsed_mb['app']}m"
    assert parsed_mb["worker"] == 1024, f"worker expected 1024m, got {parsed_mb['worker']}m"
    assert parsed_mb["backup"] == 64, f"backup expected 64m, got {parsed_mb['backup']}m"

    # Concurrent services peak (steady-state: db + app + worker + backup)
    concurrent_services = ["db", "app", "worker", "backup"]
    concurrent_total_mb = sum(parsed_mb[s] for s in concurrent_services)
    assert concurrent_total_mb == 2624, (
        f"Concurrent total must be 2624 MB, got {concurrent_total_mb}"
    )
    assert concurrent_total_mb <= 2650, (
        f"Concurrent peak memory {concurrent_total_mb} MB exceeds 2.6 GB ceiling (2650 MB)"
    )

    # Invariant: migrate container lifecycle guarantees it does not run concurrently
    migrate_cfg = services["migrate"]
    assert str(migrate_cfg.get("restart")).lower() in {"no", '"no"', "false"}, (
        "migrate container must have restart: 'no' to guarantee ephemeral one-shot behavior"
    )

    for consumer in ["app", "worker", "backup"]:
        deps = services[consumer].get("depends_on", {})
        mig_dep = deps.get("migrate", {})
        assert mig_dep.get("condition") == "service_completed_successfully", (
            f"Service '{consumer}' must wait for migrate with "
            "condition: service_completed_successfully"
        )


# ===========================================================================
# 3. Dependency Graph & Startup Sequencing Integrity
# ===========================================================================


def test_adversarial_dependency_graph_topology() -> None:
    """Stress-test service dependency graph to ensure no cycles and correct conditions."""
    with open(COMPOSE_PATH, encoding="utf-8") as f:
        compose_data = yaml.safe_load(f)

    services = compose_data.get("services", {})
    all_service_names = set(services.keys())
    expected_services = {"db", "migrate", "app", "worker", "backup"}
    assert all_service_names == expected_services, (
        f"Compose topology mismatch: found {all_service_names}, expected {expected_services}"
    )

    # Verify db healthcheck
    db_cfg = services["db"]
    healthcheck = db_cfg.get("healthcheck", {})
    assert healthcheck, "db service must define a healthcheck"
    test_cmd = str(healthcheck.get("test", ""))
    assert "pg_isready" in test_cmd, f"db healthcheck must use pg_isready, got {test_cmd}"

    # Build adjacency list
    graph: dict[str, list[str]] = {s: [] for s in all_service_names}
    for s, cfg in services.items():
        deps = cfg.get("depends_on", {})
        if isinstance(deps, (dict, list)):
            for dep in deps:
                graph[s].append(dep)

    # Invariant: db has 0 dependencies
    assert len(graph["db"]) == 0, f"db should have no dependencies, found: {graph['db']}"

    # Invariant: migrate depends only on db
    assert set(graph["migrate"]) == {"db"}, (
        f"migrate should depend only on db, found: {graph['migrate']}"
    )
    assert services["migrate"]["depends_on"]["db"]["condition"] == "service_healthy"

    # Invariant: app, worker, backup depend on both db and migrate
    for consumer in ["app", "worker", "backup"]:
        assert set(graph[consumer]) == {"db", "migrate"}, (
            f"{consumer} must depend on both db and migrate, found: {graph[consumer]}"
        )
        assert services[consumer]["depends_on"]["db"]["condition"] == "service_healthy"
        c_cond = services[consumer]["depends_on"]["migrate"]["condition"]
        assert c_cond == "service_completed_successfully"

    # Cycle check (Topological Sort / DFS)
    # 0=unvisited, 1=visiting, 2=visited
    visited: dict[str, int] = {s: 0 for s in all_service_names}

    def dfs(node: str) -> None:
        visited[node] = 1
        for neighbor in graph[node]:
            assert visited[neighbor] != 1, (
                f"Cycle detected in compose dependencies involving {node} -> {neighbor}!"
            )
            if visited[neighbor] == 0:
                dfs(neighbor)
        visited[node] = 2

    for s in all_service_names:
        if visited[s] == 0:
            dfs(s)


# ===========================================================================
# 4. Named Persistent Volumes and Isolation
# ===========================================================================


def test_adversarial_volumes_and_no_host_bind_mounts() -> None:
    """Verify all 4 named volumes are properly defined and no risky bind mounts exist."""
    with open(COMPOSE_PATH, encoding="utf-8") as f:
        compose_data = yaml.safe_load(f)

    top_volumes = compose_data.get("volumes", {})
    expected_volumes = {"postgres_data", "uploads", "downloads", "backups"}
    assert set(top_volumes.keys()) == expected_volumes, (
        f"Named volumes mismatch: found {set(top_volumes.keys())}, expected {expected_volumes}"
    )

    services = compose_data.get("services", {})

    # Check volume mounts per service
    for svc_name, cfg in services.items():
        vols = cfg.get("volumes", [])
        for vol in vols:
            vol_str = str(vol)
            # Ensure volume string follows named_volume:container_path
            src = vol_str.split(":")[0].strip()
            # Must NOT be a relative path (./) or absolute host path (/)
            assert not src.startswith((".", "/")), (
                f"Disallowed host bind mount '{vol_str}' detected in service '{svc_name}'. "
                "Production compose must use named volumes for security and isolation."
            )
            assert src in expected_volumes, (
                f"Undeclared volume '{src}' used in service '{svc_name}'"
            )


# ===========================================================================
# 5. Backup Catalog Exclusion vs User Preservation Invariants
# ===========================================================================


def test_adversarial_backup_script_invariants() -> None:
    """Verify backup.sh adheres to catalog data exclusion and strict shell hygiene."""
    assert os.path.isfile(BACKUP_SH_PATH), f"backup.sh missing at {BACKUP_SH_PATH}"

    with open(BACKUP_SH_PATH, encoding="utf-8") as f:
        sh_content = f.read()

    # Invariant: Strict mode
    assert "set -euo pipefail" in sh_content, "backup.sh must enable strict error handling"

    # Invariant: Must use custom format (-Fc)
    assert "-Fc" in sh_content, "pg_dump must use custom archive format (-Fc)"

    # Invariant: Must exclude table DATA for rebuildable catalog tables, NOT table schema
    catalog_tables = ["movies", "shows", "anime_entries"]
    for tbl in catalog_tables:
        assert f"--exclude-table-data={tbl}" in sh_content, (
            f"backup.sh must use --exclude-table-data={tbl} (not --exclude-table) to preserve DDL"
        )
        # Ensure --exclude-table=<tbl> is NOT used (which would strip the table structure)
        assert f"--exclude-table={tbl}" not in sh_content, (
            f"backup.sh must NOT use --exclude-table={tbl} because schema structure must be kept"
        )

    # Invariant: Core user tables and media identity table must NOT be excluded
    preserved_tables = [
        "users",
        "user_settings",
        "lists",
        "library_entries",
        "watch_events",
        "media",
        "jobs",
        "backup_runs",
    ]
    for tbl in preserved_tables:
        assert f"--exclude-table-data={tbl}" not in sh_content, (
            f"CRITICAL ERROR: user/media table '{tbl}' was erroneously excluded from backup!"
        )
        assert f"--exclude-table={tbl}" not in sh_content, (
            f"CRITICAL ERROR: user/media table '{tbl}' was erroneously excluded from backup!"
        )

    # Invariant: Retention window exactly 14 days
    assert "RETENTION_DAYS=14" in sh_content or "-mtime +14" in sh_content

    # Invariant: Verify integrity using pg_restore --list
    assert "pg_restore --list" in sh_content

    # Invariant: Failure updates status to 'failed' and truncates error message to 2048 chars
    assert "status = 'failed'" in sh_content
    assert "tail -c 2048" in sh_content

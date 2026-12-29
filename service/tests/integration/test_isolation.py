import subprocess
import sys
from pathlib import Path

import psycopg


def test_another_test_run_does_not_stop_this_database(server_url: str, tmp_path: Path) -> None:
    (tmp_path / "test_neighbour.py").write_text("def test_it(tmp_path): ...\n", encoding="utf-8")
    subprocess.run([sys.executable, "-m", "pytest", str(tmp_path)], check=True)
    with psycopg.connect(server_url, autocommit=True) as connection:
        connection.execute("CHECKPOINT")

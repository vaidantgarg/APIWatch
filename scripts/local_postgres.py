"""Run a project-local PostgreSQL for development or isolated verification."""

import argparse
import json
import os
import secrets
import subprocess
import sys
from contextlib import contextmanager
from importlib.util import find_spec
from pathlib import Path
from time import monotonic, sleep

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
LOOPBACK = "127.0.0.1"
STARTUP_TIMEOUT = 35
BINARY_SUFFIX = ".exe" if os.name == "nt" else ""
WINDOW_FLAGS = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def postgres_tools() -> Path:
    package = find_spec("embedded_postgres")
    if package is None or not package.origin:
        raise RuntimeError("Install requirements-local-db.txt in the project virtual environment.")
    tools = Path(package.origin).parent / "pginstall" / "bin"
    if not (tools / f"postgres{BINARY_SUFFIX}").is_file():
        raise RuntimeError("The portable package did not provide PostgreSQL for this platform.")
    return tools


def initialize(tools: Path, root: Path, data: Path, credentials: dict[str, str]) -> None:
    with (root / "bootstrap-password").open("x", encoding="ascii") as password_file:
        password_file.write(credentials["postgres"] + "\n")
    try:
        with (root / "initdb.log").open("ab") as log:
            subprocess.run(
                [
                    str(tools / f"initdb{BINARY_SUFFIX}"), "-D", str(data), "-U", "postgres",
                    "-A", "scram-sha-256", "--encoding=UTF8", "--locale=C",
                    "--pwfile", str(root / "bootstrap-password"),
                ],
                stdout=log, stderr=subprocess.STDOUT, check=True, creationflags=WINDOW_FLAGS,
            )
    finally:
        (root / "bootstrap-password").unlink()


def wait_for_database(port: int, password: str, process: subprocess.Popen) -> psycopg.Connection:
    deadline = monotonic() + STARTUP_TIMEOUT
    while monotonic() < deadline and process.poll() is None:
        try:
            return psycopg.connect(
                host=LOOPBACK, port=port, dbname="postgres", user="postgres", password=password,
                connect_timeout=2, autocommit=True, sslmode="disable",
            )
        except psycopg.OperationalError:
            sleep(0.25)
    raise RuntimeError("Portable PostgreSQL failed to start. See postgres.log in the .local directory.")


@contextmanager
def local_postgres(root: Path, port: int):
    tools = postgres_tools()
    root.mkdir(parents=True, exist_ok=True)
    data = root / "data"
    credentials_path = root / ".credentials.json"
    if not credentials_path.exists():
        if data.exists():
            raise RuntimeError("Existing PostgreSQL data has no matching local credentials.")
        with credentials_path.open("x", encoding="ascii") as file:
            json.dump({key: secrets.token_urlsafe(32) for key in ("postgres", "apiwatch", "jwt")}, file)
    credentials = json.loads(credentials_path.read_text(encoding="ascii"))
    if not (data / "PG_VERSION").exists():
        initialize(tools, root, data, credentials)

    with (root / "postgres.log").open("ab") as log:
        process = subprocess.Popen(
            [
                str(tools / f"postgres{BINARY_SUFFIX}"), "-D", str(data), "-h", LOOPBACK, "-p", str(port),
                "-c", "ssl=off",
            ],
            stdout=log, stderr=subprocess.STDOUT, creationflags=WINDOW_FLAGS,
        )
        try:
            with wait_for_database(port, credentials["postgres"], process) as admin:
                if admin.execute("SELECT 1 FROM pg_roles WHERE rolname = 'apiwatch'").fetchone() is None:
                    admin.execute(sql.SQL("CREATE ROLE apiwatch LOGIN PASSWORD {}").format(
                        sql.Literal(credentials["apiwatch"]),
                    ))
                if admin.execute("SELECT 1 FROM pg_database WHERE datname = 'apiwatch'").fetchone() is None:
                    admin.execute("CREATE DATABASE apiwatch OWNER apiwatch")
            url = (
                f"postgresql+psycopg://apiwatch:{credentials['apiwatch']}@"
                f"{LOOPBACK}:{port}/apiwatch?sslmode=disable"
            )
            env_file = root / ".env"
            env_file.write_text(
                f"APIWATCH_DATABASE_URL={url}\nAPIWATCH_JWT_SECRET={credentials['jwt']}\n",
                encoding="ascii",
            )
            print(f"PostgreSQL is ready on {LOOPBACK}:{port}. Settings file: {env_file.relative_to(ROOT)}", flush=True)
            yield url
        finally:
            if process.poll() is None:
                subprocess.run(
                    [str(tools / f"pg_ctl{BINARY_SUFFIX}"), "stop", "-D", str(data), "-m", "fast", "-w", "-t", "15"],
                    stdout=log, stderr=subprocess.STDOUT, creationflags=WINDOW_FLAGS, timeout=20, check=True,
                )
                process.wait(timeout=5)


def verify(root: Path, url: str, browser: bool) -> None:
    env = os.environ | {
        "APIWATCH_ENV_FILE": str(root / ".env"),
        "APIWATCH_DATABASE_URL": url,
        "APIWATCH_TEST_POSTGRES_URL": url,
        "APIWATCH_JWT_SECRET": json.loads((root / ".credentials.json").read_text(encoding="ascii"))["jwt"],
    }
    for command in (
        ["alembic", "upgrade", "head"],
        ["alembic", "current"],
        ["alembic", "check"],
        ["pytest", "-q", "-W", "error"],
    ):
        subprocess.run([sys.executable, "-m", *command], cwd=ROOT, env=env, check=True)
    if browser:
        npm = "npm.cmd" if os.name == "nt" else "npm"
        command = [npm, "run", "test:e2e"]
        subprocess.run(command, cwd=ROOT / "frontend", env=env, check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int)
    parser.add_argument("--verify", action="store_true", help="Use a separate database and run migrations and tests.")
    parser.add_argument("--browser", action="store_true", help="Also run Playwright in verification mode.")
    args = parser.parse_args()
    if args.browser and not args.verify:
        parser.error("--browser requires --verify")
    root = ROOT / ".local" / ("postgres-verify" if args.verify else "postgres")
    port = args.port or (55433 if args.verify else 55432)
    try:
        with local_postgres(root, port) as url:
            if args.verify:
                verify(root, url, args.browser)
            else:
                print("Press Ctrl+C to stop PostgreSQL.", flush=True)
                while True:
                    sleep(1)
    except KeyboardInterrupt:
        pass
    except subprocess.CalledProcessError as error:
        sys.exit(f"Local PostgreSQL command failed with exit code {error.returncode}. Check the output and local logs.")


if __name__ == "__main__":
    main()

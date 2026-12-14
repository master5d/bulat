"""Command-line entry point for Bulat."""

import argparse
import json
from datetime import date
import os
import sys
from pathlib import Path

from bulat.sbom import npm_distributions, render_sbom, runtime_distributions


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:2] == ["dispatcher", "run"]:
        return _dispatcher(argv[2:])
    parser = argparse.ArgumentParser(prog="bulat")
    subparsers = parser.add_subparsers(dest="command", required=True)
    sbom_parser = subparsers.add_parser("sbom")
    sbom_parser.add_argument("--write", action="store_true")
    sbom_parser.add_argument("--npm-lock", type=Path, default=Path("web/package-lock.json"))
    serve_parser = subparsers.add_parser("serve")
    serve_parser.add_argument("--host", default="127.0.0.1")
    serve_parser.add_argument("--port", type=_port, default=8000)
    backup_parser = subparsers.add_parser("backup")
    backup_subparsers = backup_parser.add_subparsers(dest="backup_command", required=True)
    for backup_name in ("run", "list", "daemon"):
        backup_command = backup_subparsers.add_parser(backup_name)
        backup_command.add_argument("--dir", type=Path, default=Path(os.environ.get("BULAT_BACKUP_DIR") or "backups"))
        # Значение по умолчанию читается в _backup: опечатка в BULAT_BACKUP_KEEP не должна ронять другие команды.
        backup_command.add_argument("--keep")
    backup_restore = backup_subparsers.add_parser("restore")
    backup_restore.add_argument("file", type=Path)
    backup_restore.add_argument("--replace-all-data", action="store_true")
    db_parser = subparsers.add_parser("db")
    db_subparsers = db_parser.add_subparsers(dest="db_command", required=True)
    db_wait = db_subparsers.add_parser("wait")
    db_wait.add_argument("--timeout", type=float, default=60.0)
    demo_parser = subparsers.add_parser("demo")
    demo_subparsers = demo_parser.add_subparsers(dest="demo_command", required=True)
    reset_parser = demo_subparsers.add_parser("reset")
    reset_parser.add_argument("--today", type=date.fromisoformat, default=date.today())
    seed_parser = demo_subparsers.add_parser("seed")
    seed_parser.add_argument("--today", required=True, type=date.fromisoformat)
    seed_parser.add_argument("--seed", type=int, default=7)
    bootstrap_parser = demo_subparsers.add_parser("bootstrap")
    bootstrap_parser.add_argument("--today", required=True, type=date.fromisoformat)
    bootstrap_parser.add_argument("--agent-token-out", required=True, type=Path)
    bootstrap_parser.add_argument("--empty", action="store_true")
    statement_parser = demo_subparsers.add_parser("statement")
    statement_parser.add_argument("--today", required=True, type=date.fromisoformat)
    statement_parser.add_argument("--seed", type=int, default=11)
    statement_file_parser = demo_subparsers.add_parser("statement-file")
    statement_file_parser.add_argument("--today", required=True, type=date.fromisoformat)
    statement_file_parser.add_argument("--out", required=True, type=Path)
    statement_file_parser.add_argument("--seed", type=int, default=11)
    kmd_package_parser = demo_subparsers.add_parser("kmd-package")
    kmd_package_parser.add_argument("--out", required=True, type=Path)
    demo_subparsers.add_parser("materials").add_argument("--budget")
    demo_subparsers.add_parser("inquiries").add_argument("--budget", metavar="СЕКУНДЫ")
    demo_subparsers.add_parser("offers")
    demo_subparsers.add_parser("ledger")
    demo_subparsers.add_parser("step")
    cutting_parser = subparsers.add_parser("cutting")
    cutting_subparsers = cutting_parser.add_subparsers(dest="cutting_command", required=True)
    cutting_plan_parser = cutting_subparsers.add_parser("plan")
    cutting_plan_parser.add_argument("--parts", required=True, type=Path)
    cutting_rules_group = cutting_plan_parser.add_mutually_exclusive_group()
    cutting_rules_group.add_argument("--rules", type=Path)
    cutting_rules_group.add_argument("--demo-rules", action="store_true")
    cutting_plan_parser.add_argument("--budget")
    cutting_plan_parser.add_argument("--json", action="store_true")
    file_statement_parser = subparsers.add_parser("statement")
    file_statement_subparsers = file_statement_parser.add_subparsers(dest="statement_command", required=True)
    file_import_parser = file_statement_subparsers.add_parser("import")
    file_import_parser.add_argument("--file", required=True, type=Path)
    crm_parser = subparsers.add_parser("crm")
    crm_import = crm_parser.add_subparsers(dest="crm_command", required=True).add_parser("import")
    crm_import.add_argument("file", type=Path)
    crm_import.add_argument("--apply", action="store_true")
    crm_import.add_argument("--map", type=Path)
    crm_import.add_argument("--legal-entity")
    crm_import.add_argument("--vat-rate")
    vat = crm_import.add_mutually_exclusive_group()
    vat.add_argument("--vat-included", dest="vat_included", action="store_const", const=True)
    vat.add_argument("--vat-excluded", dest="vat_included", action="store_const", const=False)
    crm_import.add_argument("--number-prefix", default="CRM-")
    crm_import.add_argument("--skip-problem-rows", action="store_true")
    crm_import.add_argument("--report", type=Path)
    users_parser = subparsers.add_parser("users")
    users_subparsers = users_parser.add_subparsers(dest="users_command", required=True)
    users_add = users_subparsers.add_parser("add")
    users_add.add_argument("--login", required=True)
    users_add.add_argument("--display-name", required=True)
    users_add.add_argument("--role", required=True, choices=["owner", "staff", "technologist", "master"])
    users_add.add_argument("--section")
    users_add.add_argument("--worker")
    users_add.add_argument("--password-stdin", action="store_true")
    users_passwd = users_subparsers.add_parser("passwd")
    users_passwd.add_argument("--login", required=True)
    users_passwd.add_argument("--password-stdin", action="store_true", required=True)
    users_deactivate = users_subparsers.add_parser("deactivate")
    users_deactivate.add_argument("--login", required=True)
    users_unlock = users_subparsers.add_parser("unlock")
    users_unlock.add_argument("--login", required=True)
    agents_parser = subparsers.add_parser("agents")
    agents_subparsers = agents_parser.add_subparsers(dest="agents_command", required=True)
    agents_token = agents_subparsers.add_parser("token")
    agents_token.add_argument("--agent", required=True)
    agents_token.add_argument("--out", required=True)
    agents_revoke = agents_subparsers.add_parser("revoke")
    agents_revoke.add_argument("--agent", required=True)
    agents_schedule = agents_subparsers.add_parser("schedule")
    agents_schedule.add_argument("--token-file")
    agents_schedule.add_argument("--api-url", default="http://127.0.0.1:8000")
    agents_schedule.add_argument("--timezone")
    # Токен лаборатории (план 42): читает только GET /lab/feedback.
    lab_parser = subparsers.add_parser("lab")
    lab_subparsers = lab_parser.add_subparsers(dest="lab_command", required=True)
    lab_token = lab_subparsers.add_parser("token")
    lab_token.add_argument("--name", required=True)
    lab_token.add_argument("--out", required=True)
    lab_revoke = lab_subparsers.add_parser("revoke")
    lab_revoke.add_argument("--name", required=True)
    decisions_parser = subparsers.add_parser("decisions")
    decisions_subparsers = decisions_parser.add_subparsers(dest="decisions_command", required=True)
    decisions_subparsers.add_parser("expire")
    elba_parser = subparsers.add_parser("elba")
    elba_subparsers = elba_parser.add_subparsers(dest="elba_command", required=True)
    elba_subparsers.add_parser("poll")
    mcp_parser = subparsers.add_parser("mcp")
    mcp_parser.add_argument("--api-url", default="http://127.0.0.1:8000")
    mcp_parser.add_argument("--token-file")
    args = parser.parse_args(argv)

    if args.command == "mcp":
        return _mcp(args)
    if args.command == "cutting":
        # Раскрой — чистое расчётное ядро без базы.
        return _cutting_plan(args)
    if args.command == "elba":
        return _elba_poll()
    if args.command == "serve":
        if not os.environ.get("BULAT_DATABASE_URL"):
            print("BULAT_DATABASE_URL is not set", file=sys.stderr)
            return 2
        from bulat.api.web import check_web_dist
        web_dist_value = os.environ.get("BULAT_WEB_DIST")
        web_dist = None
        if web_dist_value:
            web_dist = Path(web_dist_value)
            # Каталог без index.html — отказ до старта сервера, а не 500 на каждой странице кабины.
            problem = check_web_dist(web_dist)
            if problem is not None:
                print(problem, file=sys.stderr)
                return 2
        import uvicorn
        from bulat.api import create_app
        app = create_app() if web_dist is None else create_app(web_dist=web_dist)
        uvicorn.run(app, host=args.host, port=args.port)
        return 0
    if args.command == "backup":
        if not os.environ.get("BULAT_DATABASE_URL"):
            print("BULAT_DATABASE_URL is not set", file=sys.stderr)
            return 2
        return _backup(args, os.environ["BULAT_DATABASE_URL"])
    if args.command == "db":
        if not os.environ.get("BULAT_DATABASE_URL"):
            print("BULAT_DATABASE_URL is not set", file=sys.stderr)
            return 2
        return _db_wait(os.environ["BULAT_DATABASE_URL"], args.timeout)
    if args.command == "demo":
        if args.demo_command == "reset":
            return _demo_reset(args)
        if args.demo_command == "kmd-package":
            # Пакет — файлы без базы: вымышленные таблицы не читают и не пишут цех.
            return _demo_kmd_package(args)
        if not os.environ.get("BULAT_DATABASE_URL"):
            print("BULAT_DATABASE_URL is not set", file=sys.stderr)
            return 2
        if args.demo_command == "statement":
            return _demo_statement(args)
        if args.demo_command == "statement-file":
            return _demo_statement_file(args)
        if args.demo_command == "bootstrap":
            return _demo_bootstrap(args)
        if args.demo_command in ("materials", "inquiries"):
            return _demo_cutting_seed(args)
        if args.demo_command == "offers":
            return _demo_offers()
        if args.demo_command == "ledger":
            return _demo_ledger()
        if args.demo_command == "step":
            return _demo_step()
        from bulat.db.session import make_session_factory
        from bulat.errors import DemoRefused
        from bulat.demo import seed_demo
        session = make_session_factory(os.environ["BULAT_DATABASE_URL"])()
        try:
            summary = seed_demo(session, today=args.today, seed=args.seed)
            session.commit()
        except DemoRefused:
            session.rollback()
            print("demo_refused", file=sys.stderr)
            return 2
        finally:
            session.close()
            session.get_bind().dispose()
        print(f"sections={summary.sections} workers={summary.workers} orders={summary.orders} time_entries={summary.time_entries} operations={summary.operations} invoices={summary.invoices} users={summary.users}")
        return 0
    if args.command == "crm":
        return _crm_import(args)
    if args.command == "statement":
        if not os.environ.get("BULAT_DATABASE_URL"):
            print("BULAT_DATABASE_URL is not set", file=sys.stderr)
            return 2
        return _statement_import(args)
    if args.command in ("users", "agents", "lab"):
        if not os.environ.get("BULAT_DATABASE_URL"):
            print("BULAT_DATABASE_URL is not set", file=sys.stderr)
            return 2
        if args.command == "agents" and args.agents_command == "schedule":
            return _agents_schedule(args)
        return _accounts(args)
    if args.command == "decisions":
        if not os.environ.get("BULAT_DATABASE_URL"):
            print("BULAT_DATABASE_URL is not set", file=sys.stderr)
            return 2
        return _decisions_expire()
    # Lock'а кабины нет — одна таблица Python; есть — вторая таблица «Кабина (npm)».
    npm = npm_distributions(args.npm_lock) if args.npm_lock.is_file() else None
    rendered = render_sbom(runtime_distributions(), npm=npm)
    if args.write:
        Path("docs/sbom.md").write_bytes(rendered.encode("utf-8"))
    else:
        sys.stdout.buffer.write(rendered.encode("utf-8"))
    return 0


def _backup(args: argparse.Namespace, url: str) -> int:
    import time
    from datetime import datetime, timezone

    from bulat import backup

    if args.backup_command == "list":
        for path in backup.list_backups(args.dir):
            print(path.name)
        return 0
    if args.backup_command == "restore":
        if not args.replace_all_data:
            print("backup: restore_flag_required", file=sys.stderr)
            return 2
        try:
            backup.restore(url, args.file)
        except backup.BackupError as error:
            print(f"backup: {error.reason}", file=sys.stderr)
            return 2
        try:
            backup.migrate_to_head(url)
        except backup.BackupError as error:
            print(f"backup: {error.reason}", file=sys.stderr)
            return 1
        print(f"restored={args.file.name}")
        return 0
    try:
        keep = int(args.keep if args.keep is not None else (os.environ.get("BULAT_BACKUP_KEEP") or 14))
    except ValueError:
        keep = 0
    if keep < 1:
        print("backup: keep_invalid", file=sys.stderr)
        return 2
    args.keep = keep
    if args.backup_command == "daemon":
        try:
            at = backup.parse_at(os.environ.get("BULAT_BACKUP_AT"))
        except ValueError:
            print("backup: backup_at_invalid", file=sys.stderr)
            return 2
        backup.run_daemon(url, args.dir, keep=args.keep, at=at, clock=lambda: datetime.now(timezone.utc),
                          sleep=time.sleep)
        return 0
    try:
        path = backup.run_backup(url, args.dir, now=datetime.now(timezone.utc), keep=args.keep)
    except backup.BackupError as error:
        print(f"backup: {error.reason}", file=sys.stderr)
        return 1
    print(f"backup={path.name}")
    return 0


def _port(value: str) -> int:
    try:
        port = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("port must be an integer") from None
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("port must be 1-65535")
    return port


def _db_wait(url: str, timeout: float) -> int:
    """Ждёт, пока база ответит на SELECT 1. Текст ошибки драйвера не печатается: в нём бывают адрес и логин."""
    import time

    from sqlalchemy import create_engine, text

    engine = create_engine(url, connect_args={"connect_timeout": 2})
    deadline = time.monotonic() + timeout
    try:
        while True:
            try:
                with engine.connect() as connection:
                    connection.execute(text("SELECT 1"))
                return 0
            except Exception:
                if time.monotonic() >= deadline:
                    print("db_unavailable", file=sys.stderr)
                    return 2
                time.sleep(1)
    finally:
        engine.dispose()


def _agents_schedule(args: argparse.Namespace) -> int:
    import time
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo

    from bulat.agents.schedule import ScheduleConfigInvalid, config_from_env, run_forever

    token_file = args.token_file or os.environ.get("BULAT_AGENT_TOKEN_FILE")
    if not token_file:
        print("schedule: config: token_file_required", file=sys.stderr)
        return 2
    try:
        # Расписание проверяется до базы: неверное значение отказывает сразу.
        config_from_env(os.environ, ZoneInfo("UTC"))
        tz = ZoneInfo(args.timezone) if args.timezone else _wait_shop_timezone(_shop_timezone, sleep=time.sleep)
    except (ScheduleConfigInvalid, ValueError, KeyError):
        print("schedule: config: schedule_config_invalid", file=sys.stderr)
        return 2
    cfg = config_from_env(os.environ, tz)
    base = ["--token-file", token_file, "--api-url", args.api_url]
    commands = {"morning": base, "evening": [*base, "--steps", "dayplan"], "allocate": [*base, "--steps", "allocate,intake"]}

    def run_job(job: str) -> int:
        if job == "expire":
            return _decisions_expire()
        if job == "elba":
            return _elba_poll(raise_errors=True)
        return _dispatcher(commands[job])

    run_forever(cfg, run_job=run_job, clock=lambda: datetime.now(timezone.utc), sleep=time.sleep)
    return 0


def _wait_shop_timezone(lookup, *, sleep, stderr=None):
    """Пояс цеха из базы; база ещё не поднялась или цеха нет — строка в stderr и повтор раз в минуту, без выхода:
    после перезагрузки ВМ планировщик стартует раньше PostgreSQL, и выход дал бы цикл перезапусков."""
    from sqlalchemy.exc import SQLAlchemyError

    stderr = sys.stderr if stderr is None else stderr
    while True:
        try:
            tz = lookup()
        except SQLAlchemyError:
            print("schedule: config: db_unavailable", file=stderr, flush=True)
        else:
            if tz is not None:
                return tz
            print("schedule: config: shop_not_found", file=stderr, flush=True)
        sleep(60)


def _shop_timezone():
    from zoneinfo import ZoneInfo

    from bulat.db.models import ShopSettings
    from bulat.db.session import make_session_factory

    session = make_session_factory(os.environ["BULAT_DATABASE_URL"])()
    try:
        shop = session.get(ShopSettings, 1)
        return None if shop is None else ZoneInfo(shop.timezone)
    finally:
        session.close()
        session.get_bind().dispose()


def _demo_reset(args: argparse.Namespace) -> int:
    from sqlalchemy import create_engine

    from bulat.backup import BackupError
    from bulat.demo.reset import required_demo_credentials, reset_demo
    from bulat.errors import DemoRefused

    try:
        required_demo_credentials()
        url = os.environ.get("BULAT_DATABASE_URL")
        if not url:
            print("BULAT_DATABASE_URL is not set", file=sys.stderr)
            return 2
        engine = create_engine(url, hide_parameters=True)
        try:
            reset_demo(engine, today=args.today)
        finally:
            engine.dispose()
    except BackupError as error:
        print(error.reason, file=sys.stderr)
        return 1
    except DemoRefused:
        print("demo_refused", file=sys.stderr)
        return 2
    return 0


def _demo_bootstrap(args: argparse.Namespace) -> int:
    from bulat.db.session import make_session_factory
    from bulat.demo.bootstrap import bootstrap
    from bulat.errors import DemoRefused

    session = make_session_factory(os.environ["BULAT_DATABASE_URL"])()
    had_token_file = args.agent_token_out.exists()
    try:
        outcome = bootstrap(session, today=args.today, token_out=args.agent_token_out, empty=args.empty)
        session.commit()
    except DemoRefused:
        session.rollback()
        print("demo_refused", file=sys.stderr)
        return 2
    except BaseException:
        # Токен не записан в базу — файла с ним тоже нет: следующий запуск выпустит новый.
        session.rollback()
        if not had_token_file:
            args.agent_token_out.unlink(missing_ok=True)
        raise
    finally:
        session.close()
        session.get_bind().dispose()
    print(f"bootstrap={outcome}")
    return 0


def _demo_statement(args: argparse.Namespace) -> int:
    from bulat.db.session import make_session_factory
    from bulat.demo.statement import load_statement
    from bulat.errors import DemoRefused

    session = make_session_factory(os.environ["BULAT_DATABASE_URL"])()
    try:
        outcome = load_statement(session, args.today, seed=args.seed)
        session.commit()
    except DemoRefused:
        session.rollback()
        print("demo_refused", file=sys.stderr)
        return 2
    finally:
        session.close()
        session.get_bind().dispose()
    print(f"operations={outcome.operations} by_rules={outcome.by_rules} queue={outcome.queue}")
    return 0


def _demo_cutting_seed(args: argparse.Namespace) -> int:
    import math

    from bulat.db.session import make_session_factory
    from bulat.errors import BulatError, DemoRefused

    budget: float | None = None
    if args.budget is not None:
        try:
            budget = float(args.budget)
        except ValueError:
            print("cutting_budget_invalid", file=sys.stderr)
            return 2
        if not math.isfinite(budget) or budget < 0:
            print("cutting_budget_invalid", file=sys.stderr)
            return 2

    if args.demo_command == "inquiries":
        from bulat.demo.inquiries import seed_inquiries as seed
    else:
        from bulat.demo.materials import seed_materials as seed

    session = make_session_factory(os.environ["BULAT_DATABASE_URL"])()
    try:
        outcome = seed(session, budget_seconds=budget)
        session.commit()
    except BulatError as error:
        session.rollback()
        print(error.code, file=sys.stderr)
        if isinstance(error, DemoRefused) and error.detail and "message" in error.detail:
            print(error.detail["message"], file=sys.stderr)
        return 2
    finally:
        session.close()
        session.get_bind().dispose()
    if args.demo_command == "inquiries":
        if outcome["already_seeded"]:
            print("уже наполнено: заявки уже есть, засев пропущен")
        else:
            print(f"inquiries={outcome['inquiries']}")
    else:
        print(f"order={outcome['order']} parts={outcome['parts']} plan={outcome['plan']}")
    return 0


def _demo_offers() -> int:
    from bulat.db.session import make_session_factory
    from bulat.demo.offers import seed_offers
    from bulat.errors import BulatError, DemoRefused

    session = make_session_factory(os.environ["BULAT_DATABASE_URL"])()
    try:
        outcome = seed_offers(session)
        session.commit()
    except BulatError as error:
        session.rollback()
        print(error.code, file=sys.stderr)
        if isinstance(error, DemoRefused) and error.detail and "message" in error.detail:
            print(error.detail["message"], file=sys.stderr)
        return 2
    finally:
        session.close()
        session.get_bind().dispose()
    print(f"offers_accepted={outcome['offers_accepted']} orders={outcome['orders']}")
    return 0


def _demo_ledger() -> int:
    from bulat.db.session import make_session_factory
    from bulat.demo.ledger import seed_ledger
    from bulat.errors import BulatError, DemoRefused

    session = make_session_factory(os.environ["BULAT_DATABASE_URL"])()
    try:
        outcome = seed_ledger(session)
        session.commit()
    except BulatError as error:
        session.rollback()
        print(error.code, file=sys.stderr)
        if isinstance(error, DemoRefused) and error.detail and "message" in error.detail:
            print(error.detail["message"], file=sys.stderr)
        return 2
    finally:
        session.close()
        session.get_bind().dispose()
    print(f"lines={outcome['lines']} movements={outcome['movements']}")
    return 0


def _demo_step() -> int:
    from bulat.db.session import make_session_factory
    from bulat.demo.step import seed_step
    from bulat.errors import BulatError, DemoRefused

    session = make_session_factory(os.environ["BULAT_DATABASE_URL"])()
    try:
        outcome = seed_step(session)
        session.commit()
    except BulatError as error:
        session.rollback()
        print(error.code, file=sys.stderr)
        if isinstance(error, DemoRefused) and error.detail and "message" in error.detail:
            print(error.detail["message"], file=sys.stderr)
        return 2
    finally:
        session.close()
        session.get_bind().dispose()
    print(f"parts={outcome['parts']}")
    return 0


def _demo_kmd_package(args: argparse.Namespace) -> int:
    from bulat.demo.kmd_package import build_package

    args.out.mkdir(parents=True, exist_ok=True)
    package = build_package()
    for name, data in package.items():
        (args.out / name).write_bytes(data)
    print(f"files={len(package)}")
    return 0


def _cutting_plan(args: argparse.Namespace) -> int:
    import math

    from bulat.cutting import Rules, plan_cutting, rules_from_json
    from bulat.cutting.report import plan_to_json, render_report
    from bulat.demo.kmd_package import demo_rules
    from bulat.errors import PartsImportError
    from bulat.imports.parts_table import parse_parts_table

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", newline="\n")

    if args.budget is not None:
        try:
            budget = float(args.budget)
        except ValueError:
            print("cutting_budget_invalid", file=sys.stderr)
            return 2
        if not math.isfinite(budget) or budget < 0:
            print("cutting_budget_invalid", file=sys.stderr)
            return 2
    else:
        raw_budget = os.environ.get("BULAT_CUTTING_BUDGET_SECONDS")
        if raw_budget is None or raw_budget == "":
            budget = 20.0
        else:
            try:
                budget = float(raw_budget)
            except ValueError:
                print("cutting_budget_invalid", file=sys.stderr)
                return 2
            if not math.isfinite(budget) or budget <= 0:
                print("cutting_budget_invalid", file=sys.stderr)
                return 2

    if not args.parts.is_file():
        print("parts_file_missing", file=sys.stderr)
        return 2
    try:
        parts_bytes = args.parts.read_bytes()
    except OSError:
        print("parts_file_missing", file=sys.stderr)
        return 2

    if args.demo_rules:
        rules = demo_rules()
    elif args.rules is not None:
        try:
            rules_raw = json.loads(args.rules.read_text(encoding="utf-8"))
            rules = rules_from_json(rules_raw)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
            print("rules_invalid", file=sys.stderr)
            return 2
    else:
        rules = Rules()

    try:
        parts = parse_parts_table(parts_bytes, args.parts.name)
    except PartsImportError as error:
        print(error.code, file=sys.stderr)
        for row_error in error.errors:
            print(f"row {row_error.row}: {row_error.code}", file=sys.stderr)
        return 2

    plan = plan_cutting(parts, rules, budget_seconds=budget)
    if args.json:
        print(json.dumps(plan_to_json(plan, rules=rules), ensure_ascii=False))
    else:
        print(render_report(plan, rules=rules))
    return 0


def _demo_statement_file(args: argparse.Namespace) -> int:
    from bulat.db.session import make_session_factory
    from bulat.demo.statement import statement_file
    from bulat.errors import DemoRefused

    session = make_session_factory(os.environ["BULAT_DATABASE_URL"])()
    try:
        data = statement_file(session, args.today, seed=args.seed)
    except DemoRefused:
        session.rollback()
        print("demo_refused", file=sys.stderr)
        return 2
    finally:
        session.close()
        session.get_bind().dispose()

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(data)
    return 0


def _statement_import(args: argparse.Namespace) -> int:
    from bulat.api.serialize import entity, report_payload
    from bulat.db.session import make_session_factory
    from bulat.errors import BulatError
    from bulat.journal import Actor
    from bulat.services.statements import import_client_bank, MAX_STATEMENT_BYTES

    try:
        data = args.file.read_bytes()
    except OSError:
        print("statement: file_unavailable", file=sys.stderr)
        return 2
    if len(data) > MAX_STATEMENT_BYTES:
        print("statement: file_too_large", file=sys.stderr)
        return 2
    session = make_session_factory(os.environ["BULAT_DATABASE_URL"])()
    try:
        results = import_client_bank(session, Actor("system", "cli"), data,
                                     source_doc=f"client-bank:{args.file.name}")
        session.commit()
        payload = [{"account_id": str(item.account_id), "statement": entity(item.result.statement),
                    "created": len(item.result.created), "duplicates": item.result.duplicates,
                    "report": report_payload(item.report, item.result.statement.id)} for item in results]
    except BulatError as error:
        session.rollback()
        print(f"statement: {error.code}", file=sys.stderr)
        return 2
    finally:
        session.close()
        session.get_bind().dispose()
    print(json.dumps(payload, ensure_ascii=False))
    return 0


def _crm_import(args: argparse.Namespace) -> int:
    from decimal import Decimal, InvalidOperation
    from uuid import UUID

    from sqlalchemy import select

    from bulat.country import get_package
    from bulat.crm_import.importer import ImportOptions, import_backup
    from bulat.crm_import.mapping import MapFileError, OwnerMap, load_map
    from bulat.crm_import.report import ROW_FAILURE_CODES, render_json, render_text
    from bulat.crm_import.schema import CrmFileError, parse_backup
    from bulat.db.models import LegalEntity
    from bulat.db.session import make_session_factory
    from bulat.journal import Actor
    from bulat.services.offers import shop_today
    from bulat.services.settings import get_shop

    if args.vat_included is None:
        print("vat_choice_required", file=sys.stderr)
        return 2
    try:
        backup = parse_backup(args.file.read_bytes(), filename=args.file.name)
    except (OSError, CrmFileError):
        print("file_error", file=sys.stderr)
        return 2
    try:
        mapping = load_map(args.map) if args.map is not None else OwnerMap()
    except MapFileError:
        print("map_error", file=sys.stderr)
        return 2
    try:
        rate = Decimal(args.vat_rate) if args.vat_rate is not None else None
        if rate is not None and (not rate.is_finite() or not 0 <= rate <= 1 or rate != rate.quantize(Decimal(".0001"))):
            raise InvalidOperation()
    except InvalidOperation:
        print("invalid_vat_rate", file=sys.stderr)
        return 2
    url = os.environ.get("BULAT_DATABASE_URL")
    if not url:
        print("BULAT_DATABASE_URL is not set", file=sys.stderr)
        return 2

    session = None
    try:
        if args.report is not None and args.report.resolve() in {
            path.resolve() for path in (args.file, args.map) if path is not None
        }:
            raise OSError()
        session = make_session_factory(url)()
        entities = select(LegalEntity).where(LegalEntity.archived_at.is_(None))
        if args.legal_entity is not None:
            try:
                entity_id = UUID(args.legal_entity)
            except ValueError:
                entities = entities.where(LegalEntity.name == args.legal_entity)
            else:
                entities = entities.where(LegalEntity.id == entity_id)
        matches = list(session.scalars(entities.limit(2)))
        if len(matches) != 1:
            print("legal_entity_required", file=sys.stderr)
            return 2
        entity = matches[0]
        if rate is None:
            package = get_package(get_shop(session).country)
            rate = Decimal("0.20") if package.is_vat_payer(entity.vat_mode) else Decimal(0)
        options = ImportOptions(
            entity.id, rate, args.vat_included, number_prefix=args.number_prefix,
            skip_problem_rows=args.skip_problem_rows, import_day=shop_today(session),
        )
        report = import_backup(session, Actor("system", "cli"), backup, mapping, options)
        refused = args.apply and not options.skip_problem_rows and (
            backup.problems or any(item.code in ROW_FAILURE_CODES for item in report.items)
        )
        summary = render_text(report)
        if args.report is not None:
            args.report.write_text(json.dumps(render_json(report), ensure_ascii=False, indent=2) + "\n",
                                   encoding="utf-8")
        if args.apply and not refused:
            session.commit()
        else:
            session.rollback()
    except OSError:
        if session is not None:
            session.rollback()
        print("report_error", file=sys.stderr)
        return 1
    except Exception:
        if session is not None:
            session.rollback()
        print("crm_import_failed", file=sys.stderr)
        return 1
    finally:
        if session is not None:
            session.close()
            session.get_bind().engine.dispose()

    if refused:
        print("problems_present", file=sys.stderr)
        print(summary)
        return 2
    print("ПЕРЕНЕСЕНО" if args.apply else "СУХОЙ ПРОГОН — ничего не записано")
    print(summary)
    return 0


def _mcp(args: argparse.Namespace) -> int:
    from importlib.metadata import version
    from bulat.mcp.client import ApiClient
    from bulat.mcp.server import McpServer

    # stdout — только протокол: всё прочее, включая отказы, идёт в stderr; токен не печатается нигде.
    token_file = args.token_file or os.environ.get("BULAT_AGENT_TOKEN_FILE")
    token = ""
    if token_file:
        try:
            token = Path(token_file).read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError):
            token = ""
    if not token:
        print("token_file_required", file=sys.stderr)
        return 2
    try:
        api = ApiClient(args.api_url, token)
    except ValueError:
        print("api_url_invalid", file=sys.stderr)
        return 2
    # Протокол MCP stdio — UTF-8 с переводом строки LF, независимо от кодовой страницы консоли.
    for stream in (sys.stdin, sys.stdout):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", newline="\n")
    return McpServer(api, version("bulat")).serve(sys.stdin, sys.stdout)


def _dispatcher(argv: list[str]) -> int:
    from bulat.dispatcher.cli import main as dispatcher_main

    # Кириллица сводки и строк stderr — UTF-8 с LF, независимо от кодовой страницы консоли.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", newline="\n")
    return dispatcher_main(argv)


def _decisions_expire() -> int:
    from datetime import datetime, timezone
    from bulat.db.session import make_session_factory
    from bulat.services.decisions import expire_overdue

    # Актор — system:decisions (внутри expire_overdue): тот же, что у истечения при списке, одобрении и отказе.
    session = make_session_factory(os.environ["BULAT_DATABASE_URL"])()
    try:
        expired = expire_overdue(session, datetime.now(timezone.utc))
        session.commit()
    finally:
        session.close()
        session.get_bind().dispose()
    print(f"expired={expired}")
    return 0


def _elba_poll(*, raise_errors: bool = False) -> int:
    from bulat.country.ru.elba.client import ElbaError, elba_from_env
    from bulat.country.ru.elba.sync import poll_news
    from bulat.db.session import make_session_factory
    from bulat.errors import BulatError

    try:
        client = elba_from_env()
    except ElbaError as err:
        print(f"elba: {err.code}", file=sys.stderr)
        return 2
    if client is None:
        print("elba=disabled")
        return 0
    if not os.environ.get("BULAT_DATABASE_URL"):
        print("BULAT_DATABASE_URL is not set", file=sys.stderr)
        return 2
    session = make_session_factory(os.environ["BULAT_DATABASE_URL"])()
    try:
        outcome = poll_news(session, client)
        session.commit()
    except (ElbaError, BulatError) as error:
        session.rollback()
        if raise_errors:
            raise
        print(f"elba: {error.code}", file=sys.stderr)
        return 2
    finally:
        session.close()
        session.get_bind().dispose()
    print(f"news={outcome.news} bills={outcome.bills}")
    return 0


def _read_password() -> str:
    # Пароль приходит только через stdin, не через argv: снимаем лишь перевод строки, пробелы пароля — его часть.
    return sys.stdin.readline().rstrip("\r\n")


def _accounts(args: argparse.Namespace) -> int:
    from bulat.db.session import make_session_factory
    from bulat.errors import BulatError

    session = make_session_factory(os.environ["BULAT_DATABASE_URL"])()
    try:
        if args.command == "users":
            line = _users(session, args)
        elif args.command == "lab":
            from bulat.services.users import CLI, issue_lab_token, revoke_lab_tokens
            if args.lab_command == "token":
                return _token_file(session, args.out, lambda: issue_lab_token(session, CLI, args.name),
                                   lambda token: f"name={token.agent_name}")
            from datetime import datetime, timezone
            line = f"revoked={revoke_lab_tokens(session, CLI, args.name, now=datetime.now(timezone.utc))}"
        elif args.agents_command == "token":
            return _agents_token(session, args)
        else:
            from datetime import datetime, timezone
            from bulat.services.users import CLI, revoke_agent_tokens
            line = f"revoked={revoke_agent_tokens(session, CLI, args.agent, now=datetime.now(timezone.utc))}"
        session.commit()
    except BulatError as error:
        session.rollback()
        print(error.code, file=sys.stderr)
        return 2
    finally:
        session.close()
        session.get_bind().dispose()
    print(line)
    return 0


def _users(session, args: argparse.Namespace) -> str:
    from sqlalchemy import select
    from bulat.db.models import Section, Worker
    from bulat.domain import UserRole
    from bulat.errors import NotFound
    from bulat.services.users import CLI, add_user, deactivate_user, set_password, unlock_user

    if args.users_command == "add":
        section_id = worker_id = None
        # Участок — по имени, работник — по табельному номеру: CLI вызывает человек, UUID в командной строке — источник ошибок.
        if args.section is not None:
            section_id = session.scalars(select(Section.id).where(Section.name == args.section)).one_or_none()
            if section_id is None:
                raise NotFound()
        if args.worker is not None:
            worker_id = session.scalars(select(Worker.id).where(Worker.personnel_no == args.worker)).one_or_none()
            if worker_id is None:
                raise NotFound()
        password = _read_password() if args.password_stdin else None
        user = add_user(session, CLI, login=args.login, display_name=args.display_name, role=UserRole(args.role),
                        section_id=section_id, worker_id=worker_id, password=password)
        return f"user_id={user.id} login={user.login}"
    if args.users_command == "unlock":
        return f"login={unlock_user(session, CLI, args.login).login}"
    if args.users_command == "passwd":
        user, revoked = set_password(session, CLI, args.login, _read_password())
    else:
        user, revoked = deactivate_user(session, CLI, args.login)
    return f"login={user.login} tokens_revoked={revoked}"


def _agents_token(session, args: argparse.Namespace) -> int:
    from bulat.services.users import CLI, issue_agent_token

    return _token_file(session, args.out, lambda: issue_agent_token(session, CLI, args.agent),
                       lambda token: f"agent={token.agent_name}")


def _token_file(session, out: str, issue, describe) -> int:
    from bulat.errors import BulatError

    # Файл открывается до выдачи (0600, только новый): занятый путь не оставляет в базе токена, которого никто не получил.
    try:
        fd = os.open(out, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        print("file_exists", file=sys.stderr)
        return 2
    try:
        try:
            raw, token = issue()
            os.write(fd, raw.encode("ascii"))
        finally:
            os.close(fd)
        session.commit()
    except BaseException as error:
        # Токен не выдан — файла с ним тоже нет: и база, и диск возвращаются к состоянию до команды.
        session.rollback()
        os.unlink(out)
        if isinstance(error, BulatError):
            print(error.code, file=sys.stderr)
            return 2
        raise
    # Токен — только в файле: в stdout идут его id, имя владельца токена и путь.
    print(f"token_id={token.id} {describe(token)} file={out}")
    return 0

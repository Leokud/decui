from __future__ import annotations

import argparse
import importlib
import os
import subprocess
import sys
import traceback
import webbrowser
from collections.abc import Iterator
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

from .cli_inspection import Diagnostic, Inspection, inspect_python, resolve_entrypoint
from .cli_metadata import python_markdown, studio_metadata
from .cli_templates import (
    BASIC_APP,
    BASIC_README as BASIC_README,
    BASIC_TEST as BASIC_TEST,
    STARTER_APP_TEMPLATE as STARTER_APP_TEMPLATE,
    STARTER_GITIGNORE as STARTER_GITIGNORE,
    STARTER_README_TEMPLATE as STARTER_README_TEMPLATE,
    STARTER_TEST as STARTER_TEST,
    project_files,
)

VERSION = "0.4.1"


def local_docs_path() -> Path:
    return Path(__file__).resolve().parent / "docs" / "index.html"


def _docs_fallback() -> str:
    directory = local_docs_path().parent
    paths = (directory / "cheatsheet.md", directory / "00-guide.md")
    return "\n".join(str(path) for path in paths if path.is_file()) or str(directory / "*.md")


def cmd_docs() -> int:
    target = local_docs_path()
    if target.is_file():
        try:
            if webbrowser.open(target.as_uri()):
                return 0
        except (OSError, webbrowser.Error):
            pass
    print(f"Откройте локальную справку:\n{_docs_fallback()}")
    return 0


def cmd_doctor() -> int:
    python_ok = sys.version_info >= (3, 12)
    print(f"Python {sys.version.split()[0]}" + ("" if python_ok else " — требуется версия 3.12 или новее"), flush=True)
    unavailable: set[str] = set()
    for package, module in (
        ("PySide6", "PySide6.QtWidgets"), ("SQLAlchemy", "sqlalchemy"),
        ("PyInstaller", "PyInstaller"), ("pyrefly", "pyrefly"), ("pytest", "pytest"),
    ):
        try:
            importlib.import_module(module)
            if package == "pyrefly":
                subprocess.run(
                    [sys.executable, "-m", module, "--version"], check=True,
                    capture_output=True, text=True, timeout=15,
                )
            print(f"{package} {version(package)}", flush=True)
        except Exception as exc:
            unavailable.add(package)
            print(f"{package}: недоступен ({exc})", flush=True)

    database_ok = False
    try:
        from .orm import Database

        with Database.memory() as db:
            with db.session() as session:
                database_ok = session.connection().exec_driver_sql("SELECT 1").scalar_one() == 1
            print("Database.memory(): OK" if database_ok else "Database.memory(): неожиданный ответ SQLite")
    except Exception as exc:
        print(f"Database.memory(): ошибка ({exc})")

    build_ok = False
    if unavailable & {"PyInstaller", "PySide6", "SQLAlchemy"}:
        print("Пробная сборка: установите недостающие зависимости.")
    else:
        platform_name = ".exe для Windows" if sys.platform == "win32" else f"исполняемый файл для {sys.platform}"
        print(f"Пробная сборка PyInstaller во временной папке ({platform_name})…", flush=True)
        try:
            with TemporaryDirectory(prefix="decui-doctor-") as temporary:
                root = Path(temporary)
                target = root / "doctor_app.py"
                target.write_text(BASIC_APP.format(app_id="decui-doctor"), encoding="utf-8")
                result = subprocess.run(
                    [sys.executable, *build_arguments(target)], cwd=root,
                    env={**os.environ, "PYINSTALLER_CONFIG_DIR": str(root / "cache")},
                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
                )
                binary = root / "dist" / ("doctor_app.exe" if sys.platform == "win32" else "doctor_app")
                build_ok = result.returncode == 0 and binary.is_file()
                if not build_ok:
                    print((result.stderr or result.stdout).strip())
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(f"PyInstaller: {exc}")
        print("Пробная сборка: OK" if build_ok else "Пробная сборка: ошибка")
    return 0 if python_ok and not unavailable and database_ok and build_ok else 1


_HIDDEN_IMPORTS = [
    "sqlalchemy.sql.default_comparator",
    "sqlalchemy.ext.declarative",
    "sqlalchemy.orm",
    "decui",
    "decui.accounts",
    "decui.csv_import",
    "decui.diagnostics",
    "decui.fields",
    "decui.files",
    "decui.forms",
    "decui.entity",
    "decui.registry",
    "decui.commands",
    "decui.orm",
    "decui.numbering",
    "decui.movement",
    "decui.printing",
    "decui.sequence",
    "decui.reports",
    "decui.reminders",
    "decui.workflow",
    "decui.app",
    "decui.cli",
    "decui.ui",
    "decui.ui.accounts",
    "decui.ui.editors",
    "decui.ui.form",
    "decui.ui.listview",
    "decui.ui.navigation",
    "decui.ui.python_editor",
    "decui.ui.report_view",
    "decui.ui.chart",
    "decui.ui.theme",
]


def _resolve_entrypoint(file_arg: str | None) -> Path | None:
    try:
        return resolve_entrypoint(file_arg)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return None


def _project_pythonpath_entries(pytest_args: list[str]) -> list[str]:
    entries: list[str] = []
    seen: set[str] = set()
    for raw in pytest_args:
        if raw.startswith("-"):
            continue
        path_part = raw.split("::", 1)[0]
        candidate = Path(path_part)
        if not candidate.exists():
            continue
        project_dir = (candidate if candidate.is_dir() else candidate.parent).resolve()
        if any((project_dir / marker).is_file() for marker in ("app.py", "main.py", "test_app.py")):
            resolved = str(project_dir)
            if resolved not in seen:
                seen.add(resolved)
                entries.append(resolved)
    return entries


def cmd_new(args: argparse.Namespace) -> int:
    name = args.name.strip()
    if not name:
        print("Укажите имя каталога, например: decui new warehouse --template basic", file=sys.stderr)
        return 1

    project_dir = Path(name)
    template = getattr(args, "template", "orders")
    files = project_files(project_dir.name, template)

    try:
        if project_dir.exists() and (not project_dir.is_dir() or any(project_dir.iterdir())):
            print(f"Выберите новый или пустой каталог. Путь «{project_dir}» уже занят.", file=sys.stderr)
            return 1
        project_dir.mkdir(parents=True, exist_ok=True)
        for filename, content in files.items():
            target = project_dir / filename
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("x", encoding="utf-8") as project_file:
                project_file.write(content)
    except OSError as exc:
        print(f"Не удалось создать проект «{project_dir}»: {exc}", file=sys.stderr)
        return 1

    print(f"Проект создан в каталоге «{project_dir}».")
    if template == "modular":
        print(f"Запуск: decui run {project_dir}  ·  Описание: decui describe {project_dir} --json")
    else:
        print(f"Запуск: decui run {project_dir}  ·  Studio: decui studio {project_dir}")
    print(f"Проверка: decui check {project_dir}  ·  Тест: decui test {project_dir}")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    target = _resolve_entrypoint(args.file)
    if target is None:
        return 1

    target_path = target.resolve()
    print(f"Запускается {target}…", flush=True)
    return subprocess.call([sys.executable, str(target_path)], cwd=str(target_path.parent))


@contextmanager
def _inspection_output(json_mode: bool) -> Iterator[None]:
    """Keep application prints and logs out of the machine-readable stream."""
    if json_mode:
        with open(os.devnull, "w", encoding="utf-8") as sink, redirect_stdout(sink), redirect_stderr(sink):
            yield
    else:
        with redirect_stdout(sys.stderr):
            yield


def _failure(json_mode: bool, code: str, path: Path, message: str) -> int:
    if json_mode:
        result = Inspection(errors=[Diagnostic(code, str(path), message)])
        print(result.to_json(), end="")
    else:
        print(message, file=sys.stderr)
    return 1


def cmd_check(args: argparse.Namespace) -> int:
    """Validate entrypoint models, references, registers and SQLite initialization."""
    json_mode = getattr(args, "json", False)
    backup = getattr(args, "backup", None)
    try:
        target = resolve_entrypoint(args.file)
    except (OSError, ValueError) as exc:
        return _failure(json_mode, "entrypoint", Path(args.file or "."), str(exc))
    try:
        with _inspection_output(json_mode):
            result = inspect_python(target.resolve(), check=True, backup=backup)
    except (Exception, SystemExit) as exc:
        if not json_mode:
            traceback.print_exc(file=sys.stderr)
        return _failure(json_mode, "import_error", target, f"Ошибка импорта {target}: {exc}")

    if json_mode:
        print(result.to_json(), end="")
        return int(bool(result.errors))
    for warning in result.warnings:
        print(f"Предупреждение: {warning}", file=sys.stderr)
    if result.errors:
        print("Проверка не пройдена:")
        for error in result.errors:
            print(f"  - {error}")
        return 1
    if backup is not None:
        for message in result.messages:
            print(message)
        print("Копия базы открыта, ссылочная целостность проверена.")
    assert result.project is not None
    print(
        f"Проверка пройдена ({target.name}): сущностей — {len(result.project['entities'])}, "
        f"отчётов — {len(result.project['reports'])}."
    )
    return 0


def _description(path: Path, json_mode: bool) -> str:
    if path.is_dir():
        projects = sorted(path.glob("*.decui.json"))
        if len(projects) > 1:
            raise ValueError("В папке несколько проектов Studio. Укажите нужный файл .decui.json.")
        if projects:
            path = projects[0]
    if path.name.endswith(".json"):
        from decui_studio.project import StudioProject

        project = StudioProject.read(path)
        return Inspection(project=studio_metadata(project)).to_json() if json_mode else project.describe()
    result = inspect_python(resolve_entrypoint(str(path)).resolve(), check=False)
    assert result.project is not None
    return result.to_json() if json_mode else python_markdown(result.project)


def cmd_describe(args: argparse.Namespace) -> int:
    path = Path(args.file or ".")
    json_mode = getattr(args, "json", False)
    try:
        with _inspection_output(json_mode):
            description = _description(path, json_mode)
    except (Exception, SystemExit) as exc:
        return _failure(json_mode, "describe_error", path, f"Не удалось описать проект «{path}»: {exc}")
    output = getattr(args, "output", None)
    if output is None:
        print(description, end="")
        return 0
    try:
        with output.open("x", encoding="utf-8") as file:
            file.write(description)
    except OSError as exc:
        return _failure(json_mode, "write_error", output, f"Не удалось сохранить описание в «{output}»: {exc}")
    return 0


def cmd_test(args: argparse.Namespace) -> int:
    env = os.environ.copy()
    if sys.platform != "win32" and not env.get("DISPLAY") and not env.get("WAYLAND_DISPLAY"):
        env.setdefault("QT_QPA_PLATFORM", "offscreen")

    raw_args = list(args.pytest_args or [])
    extra_paths = _project_pythonpath_entries(raw_args)
    if extra_paths:
        existing_pp = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = os.pathsep.join(filter(None, (*extra_paths, existing_pp)))

    test_args = [sys.executable, "-m", "pytest"] + raw_args
    return subprocess.call(test_args, env=env)


def build_arguments(target: Path, *, name: str | None = None, dist_dir: Path | None = None) -> list[str]:
    """Build the arguments shared by the CLI and Studio."""
    build_cmd = [
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--onefile",
        "--windowed",
        f"--name={name or target.stem}",
        "--paths",
        str(Path(__file__).resolve().parents[1]),
        "--collect-all",
        "sqlalchemy",
        "--collect-data",
        "decui",
    ]
    if dist_dir is not None:
        build_cmd.extend(["--distpath", str(dist_dir)])
    for hi in _HIDDEN_IMPORTS:
        build_cmd.extend(["--hidden-import", hi])
    build_cmd.append(str(target))
    return build_cmd


def cmd_build(args: argparse.Namespace) -> int:
    target = _resolve_entrypoint(args.file)
    if target is None:
        return 1

    build_cmd = [sys.executable, *build_arguments(target.resolve())]

    print(f"Сборка исполняемого файла для {target}…")
    return subprocess.call(build_cmd)


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="replace")


def studio_main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(
        prog="decui-studio",
        description="Открыть визуальный редактор DECUI Studio",
    )
    parser.add_argument(
        "file",
        nargs="?",
        help="Необязательный путь к каталогу проекта, .decui.json или .py файлу",
    )
    parser.add_argument("--version", action="version", version=f"decui {VERSION}")
    args = parser.parse_args(argv)
    from decui_studio.app import run_studio

    return run_studio(args.file)


def main() -> None:
    _configure_stdio()
    parser = argparse.ArgumentParser(
        prog="decui",
        description="Создание, запуск и проверка приложений DECUI",
        epilog="Первый проект можно создать командой decui new warehouse --template basic.",
    )
    parser.add_argument("--version", action="version", version=f"decui {VERSION}")

    subparsers = parser.add_subparsers(dest="command", help="Команды")

    p_studio = subparsers.add_parser("studio", help="Открыть визуальный редактор DECUI Studio")
    p_studio.add_argument("file", nargs="?", help="Необязательный путь к каталогу проекта, .decui.json или .py файлу")

    p_new = subparsers.add_parser("new", help="Создать проект DECUI")
    p_new.add_argument("name", help="Путь к каталогу нового проекта")
    p_new.add_argument(
        "--template",
        choices=("basic", "orders", "modular"),
        default="orders",
        help="basic — один справочник, orders — заказы и отчёт (по умолчанию), modular — заказы в пакете Python",
    )

    entrypoint_help = "Путь к каталогу проекта или Python-файлу (по умолчанию app.py или main.py)"
    p_run = subparsers.add_parser("run", help="Запустить приложение")
    p_run.add_argument("file", nargs="?", help=entrypoint_help)

    p_check = subparsers.add_parser("check", help="Проверить модели, ссылки и схему базы")
    p_check.add_argument("file", nargs="?", help=entrypoint_help)
    p_check.add_argument("--json", action="store_true", help="Вывести результат и метаданные проекта в JSON")
    p_check.add_argument("--backup", type=Path, help="Проверить обновление схемы на копии резервной базы")

    p_test = subparsers.add_parser("test", help="Запустить тесты через pytest")
    p_test.add_argument("pytest_args", nargs=argparse.REMAINDER, help="Дополнительные аргументы pytest")

    p_build = subparsers.add_parser("build", help="Собрать исполняемый файл")
    p_build.add_argument("file", nargs="?", help=entrypoint_help)
    subparsers.add_parser("docs", help="Открыть локальную справку")
    subparsers.add_parser("doctor", help="Проверить окружение, SQLite и сборку PyInstaller")
    p_describe = subparsers.add_parser("describe", help="Подготовить описание проекта в Markdown или JSON")
    p_describe.add_argument("file", nargs="?", help="Путь к каталогу проекта, .decui.json или Python-файлу")
    p_describe.add_argument("--json", action="store_true", help="Вывести метаданные проекта в JSON")
    p_describe.add_argument("-o", "--output", type=Path, help="Сохранить описание в новый файл (UTF-8)")

    argv = sys.argv[1:]
    if argv[:1] == ["test"] and argv[1:] not in (["-h"], ["--help"]):
        # argparse rejects options before the first positional in a REMAINDER.
        # Let pytest parse its own arguments in their original order.
        args = parser.parse_args(argv[:1])
        args.pytest_args = argv[1:]
    else:
        args = parser.parse_args(argv)

    if args.command == "studio":
        from decui_studio.app import run_studio

        sys.exit(run_studio(args.file))
    elif args.command == "new":
        sys.exit(cmd_new(args))
    elif args.command == "run":
        sys.exit(cmd_run(args))
    elif args.command == "check":
        sys.exit(cmd_check(args))
    elif args.command == "test":
        sys.exit(cmd_test(args))
    elif args.command == "build":
        sys.exit(cmd_build(args))
    elif args.command == "docs":
        sys.exit(cmd_docs())
    elif args.command == "doctor":
        sys.exit(cmd_doctor())
    elif args.command == "describe":
        sys.exit(cmd_describe(args))
    else:
        parser.print_help()
        sys.exit(0)


if __name__ == "__main__":
    main()

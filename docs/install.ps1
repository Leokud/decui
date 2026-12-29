# Установщик DECUI и DECUI Studio для Windows
# Использование (PowerShell):
#   irm https://leokud.github.io/decui/install.ps1 | iex

$ErrorActionPreference = "Stop"
$RepoArchiveUrl = "https://github.com/Leokud/decui/archive/refs/heads/master.zip"

function Write-Info([string]$Message) {
    Write-Host "[decui] $Message" -ForegroundColor Cyan
}

function Write-Warn([string]$Message) {
    Write-Host "[decui] $Message" -ForegroundColor Yellow
}

function Update-SessionPath {
    $machinePath = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
    $extra = @(
        (Join-Path $env:USERPROFILE ".local\bin"),
        (Join-Path $env:USERPROFILE ".cargo\bin")
    )
    $parts = @()
    foreach ($p in ($extra + ($userPath -split ";") + ($machinePath -split ";"))) {
        if ($p -and ($parts -notcontains $p)) {
            $parts += $p
        }
    }
    $env:Path = $parts -join ";"
}

function Install-Uv {
    Update-SessionPath
    $uvCmd = Get-Command uv -ErrorAction SilentlyContinue
    if ($uvCmd) {
        Write-Info "uv уже установлен: $(& uv --version)"
        return
    }

    Write-Info "Устанавливаю uv (менеджер Python и пакетов)..."
    Invoke-RestMethod -Uri "https://astral.sh/uv/install.ps1" | Invoke-Expression
    Update-SessionPath

    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        throw "uv установлен, но не найден в PATH. Перезапустите PowerShell и повторите."
    }
}

function Install-Decui {
    Write-Info "Устанавливаю Python 3.12+ и DECUI (включая DECUI Studio, PySide6, SQLAlchemy, PyInstaller)..."
    & uv tool install --force --python ">=3.12" "decui @ $RepoArchiveUrl"
    if ($LASTEXITCODE -ne 0) {
        throw "Не удалось установить DECUI через uv tool install."
    }
    try {
        & uv tool update-shell | Out-Null
    } catch {
        # Не критично, если оболочка уже настроена
    }
    Update-SessionPath
}

function New-StudioShortcuts {
    $studioExe = Join-Path $env:USERPROFILE ".local\bin\decui-studio.exe"
    if (-not (Test-Path $studioExe)) {
        $cmd = Get-Command decui-studio.exe -ErrorAction SilentlyContinue
        if ($cmd) { $studioExe = $cmd.Source }
    }

    if (-not (Test-Path $studioExe)) {
        Write-Warn "Исполняемый файл decui-studio.exe не найден, ярлыки не созданы."
        return
    }

    $toolBase = (& uv tool dir 2>$null)
    if (-not $toolBase) {
        $toolBase = Join-Path $env:APPDATA "uv\tools"
    }
    $toolDir = Join-Path $toolBase "decui"
    $toolPython = Join-Path $toolDir "Scripts\python.exe"
    $appDataDir = Join-Path $env:LOCALAPPDATA "DECUI"
    $icoPath = Join-Path $appDataDir "decui-studio.ico"

    New-Item -ItemType Directory -Force -Path $appDataDir | Out-Null

    if (Test-Path $toolPython) {
        $pyCode = @'
import pathlib, struct, sys
import decui
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtCore import QByteArray, QBuffer, QIODevice

svg_path = pathlib.Path(decui.__file__).resolve().parent / "ui" / "studio_icon.svg"
out_path = pathlib.Path(sys.argv[1])
if svg_path.is_file():
    renderer = QSvgRenderer(str(svg_path))
    if renderer.isValid():
        img = QImage(256, 256, QImage.Format.Format_RGBA8888)
        img.fill(0)
        p = QPainter(img)
        renderer.render(p)
        p.end()
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        if img.save(buf, "PNG"):
            png = bytes(ba)
            ico = struct.pack("<HHHBBBBHHII", 0, 1, 1, 0, 0, 0, 0, 1, 32, len(png), 22) + png
            out_path.write_bytes(ico)
'@
        try {
            $env:QT_QPA_PLATFORM = "offscreen"
            & $toolPython -c $pyCode $icoPath
            Remove-Item Env:\QT_QPA_PLATFORM -ErrorAction SilentlyContinue
        } catch {
            Write-Warn "Не удалось сгенерировать .ico иконку, используется стандартная."
        }
    }

    $wsh = New-Object -ComObject WScript.Shell
    $startMenuDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
    $desktopDir = [Environment]::GetFolderPath("Desktop")

    $targets = @(
        (Join-Path $startMenuDir "DECUI Studio.lnk"),
        (Join-Path $desktopDir "DECUI Studio.lnk")
    )

    foreach ($lnkPath in $targets) {
        $shortcut = $wsh.CreateShortcut($lnkPath)
        $shortcut.TargetPath = $studioExe
        $shortcut.WorkingDirectory = $env:USERPROFILE
        $shortcut.Description = "Визуальный редактор и конструктор приложений DECUI"
        if (Test-Path $icoPath) {
            $shortcut.IconLocation = "$icoPath,0"
        }
        $shortcut.Save()
    }

    Write-Info "DECUI Studio добавлена в меню «Пуск» и на Рабочий стол."
}

Install-Uv
Install-Decui
New-StudioShortcuts

Write-Host ""
Write-Info "Установка завершена!"
Write-Info "Запуск студии: через ярлык «DECUI Studio» в меню «Пуск» или на Рабочем столе"
Write-Info "Запуск из терминала: decui-studio  или  decui studio"
Write-Info "Проверка окружения:  decui doctor"

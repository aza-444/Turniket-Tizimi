<#
.SYNOPSIS
    Turniket Tizimi - To'liq avtomatik o'rnatuvchi (Python + Paketlar + .exe + Windows Avto-Start).
    Hech narsa o'rnatilmagan toza Windows kompyuterda ham hammasini o'zi yuklab o'rnatadi.
#>

$ErrorActionPreference = "Stop"
$RootDir = $PSScriptRoot
$SystemDir = Join-Path $RootDir "turnstile_system"

# 1. Administrator huquqini tekshirish va so'rash
$IsAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $IsAdmin) {
    Write-Host "[INFO] Administrator huquqi so'ralmoqda..." -ForegroundColor Yellow
    Start-Process powershell.exe -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""
    exit
}

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  TURNIKET TIZIMI - TO'LIQ AVTOMATIK O'RNATISH" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan

function Find-Python3 {
    $candidates = @()
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) { $candidates += $cmd.Source }
    $candidates += @(
        "C:\Program Files\Python311\python.exe",
        "C:\Program Files\Python312\python.exe",
        "$env:LOCALAPPDATA\Programs\Python\Python311\python.exe",
        "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe"
    )
    foreach ($py in $candidates) {
        if ($py -and (Test-Path $py)) {
            try {
                $ver = & $py -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
                if ($ver -match "^3\.(1[0-9]|[2-9][0-9])") {
                    return $py
                }
            } catch {}
        }
    }
    return $null
}

# 2. Python 3.11 ni tekshirish va yo'q bo'lsa avtomatik yuklab o'rnatish
$PythonExe = Find-Python3
if (-not $PythonExe) {
    Write-Host "`n[1/5] Python topilmadi - avtomatik yuklab o'rnatilmoqda..." -ForegroundColor Yellow
    $installed = $false

    if (Get-Command winget -ErrorAction SilentlyContinue) {
        try {
            Write-Host "  -> winget orqali Python 3.11 o'rnatilmoqda..."
            winget install --id Python.Python.3.11 -e --silent --accept-package-agreements --accept-source-agreements
            $env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")
            $PythonExe = Find-Python3
            if ($PythonExe) { $installed = $true }
        } catch {}
    }

    if (-not $installed) {
        $PyInstallerUrl = "https://www.python.org/ftp/python/3.11.9/python-3.11.9-amd64.exe"
        $PySetupPath = Join-Path $env:TEMP "python-3.11.9-amd64.exe"
        Write-Host "  -> python.org dan Python 3.11.9 yuklab olinmoqda..."
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -Uri $PyInstallerUrl -OutFile $PySetupPath -UseBasicParsing
        Write-Host "  -> Python 3.11.9 jim rejimda o'rnatilmoqda (1-2 daqiqa kutib turing)..."
        Start-Process -FilePath $PySetupPath -ArgumentList "/quiet InstallAllUsers=1 PrependPath=1 Include_test=0" -Wait
        Remove-Item $PySetupPath -Force -ErrorAction SilentlyContinue
        $env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")
        $PythonExe = Find-Python3
    }

    if (-not $PythonExe) {
        throw "Python ni avtomatik o'rnatib bo'lmadi! Internet aloqasini tekshiring."
    }
    Write-Host "[OK] Python o'rnatildi: $PythonExe" -ForegroundColor Green
} else {
    Write-Host "`n[1/5] Python topildi: $PythonExe" -ForegroundColor Green
}

# 3. Virtual muhit (.venv) va barcha kerakli paketlarni o'rnatish
Write-Host "`n[2/5] Virtual muhit va Python paketlari o'rnatilmoqda..." -ForegroundColor Yellow
$VenvDir = Join-Path $SystemDir ".venv"
$VenvPy = Join-Path $VenvDir "Scripts\python.exe"

if (-not (Test-Path $VenvPy)) {
    & $PythonExe -m venv $VenvDir
}

& $VenvPy -m pip install --upgrade pip --quiet
& $VenvPy -m pip install -r (Join-Path $SystemDir "requirements.txt")
if (Test-Path (Join-Path $RootDir "requirements.txt")) {
    & $VenvPy -m pip install -r (Join-Path $RootDir "requirements.txt") --quiet
}
Write-Host "[OK] Barcha Python paketlari muvaffaqiyatli o'rnatildi." -ForegroundColor Green

# 4. Ma'lumotlar bazasini tayyorlash va mustaqil .exe / Setup.exe yig'ish
Write-Host "`n[3/5] Ma'lumotlar bazasi tayyorlanmoqda..." -ForegroundColor Yellow
Push-Location $SystemDir
try {
    & $VenvPy manage.py migrate --noinput
    & $VenvPy manage.py collectstatic --noinput

    Write-Host "`n[4/5] Mustaqil TurniketTizimi.exe va Setup.exe yig'ilmoqda..." -ForegroundColor Yellow
    & $VenvPy build_exe.py
} finally {
    Pop-Location
}

# 5. Windows avto-start xizmatini o'rnatish va ishga tushirish
Write-Host "`n[5/5] Windows avto-start xizmati (AtStartup) o'rnatilmoqda..." -ForegroundColor Yellow
$BuiltExe = Join-Path $SystemDir "dist\TurniketTizimi.exe"
if (Test-Path $BuiltExe) {
    # Agar eski python/runserver 8008 portda ishlab turgan bo'lsa to'xtatish
    $oldConns = Get-NetTCPConnection -LocalPort 8008 -State Listen -ErrorAction SilentlyContinue
    foreach ($c in $oldConns) {
        Stop-Process -Id $c.OwningProcess -Force -ErrorAction SilentlyContinue
    }
    Start-Process -FilePath $BuiltExe -ArgumentList "--install" -Wait
    Write-Host "`n[TAYYOR] Turniket Tizimi to'liq o'rnatildi va ishga tushirildi!" -ForegroundColor Green
    Write-Host "Web panel: http://127.0.0.1:8008/" -ForegroundColor Cyan
} else {
    throw "TurniketTizimi.exe yaratilmadi!"
}

Write-Host "`nOynani yopish uchun istalgan tugmani bosing..."
$null = $Host.UI.RawUI.ReadKey("NoEcho,IncludeKeyDown")

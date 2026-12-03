<#
.SYNOPSIS
    Turniket Tizimi - To'liq avtomatik o'rnatuvchi (Python + Paketlar + .exe + Windows Avto-Start).
    Har bir bosqichni aniq tushuntirib boradi va xato chiqsa sababini ko'rsatadi.
#>

$ErrorActionPreference = "Stop"
$RootDir = $PSScriptRoot
$SystemDir = Join-Path $RootDir "turnstile_system"
$LogFile = Join-Path $RootDir "install_log.txt"
$CurrentStep = "Boshlash"

# 1. Administrator huquqini tekshirish va so'rash
$IsAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $IsAdmin) {
    Write-Host "[INFO] Administrator huquqi so'ralmoqda (UAC oynasida 'Yes' ni bosing)..." -ForegroundColor Yellow
    Start-Process powershell.exe -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""
    exit
}

try { Start-Transcript -Path $LogFile -Force | Out-Null } catch {}

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  TURNIKET TIZIMI - TO'LIQ AVTOMATIK O'RNATISH" -ForegroundColor Cyan
Write-Host "  Publisher: Aziz B" -ForegroundColor White
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "Jarayon logi: $LogFile`n" -ForegroundColor DarkGray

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

try {
    # 2. Python 3.11 ni tekshirish va yo'q bo'lsa avtomatik yuklab o'rnatish
    $CurrentStep = "[1/5] Python 3.11 ni tekshirish va o'rnatish"
    $PythonExe = Find-Python3
    if (-not $PythonExe) {
        Write-Host "[1/5] Kompyuterda Python topilmadi - avtomatik yuklab o'rnatilmoqda..." -ForegroundColor Yellow
        $installed = $false

        if (Get-Command winget -ErrorAction SilentlyContinue) {
            try {
                Write-Host "  -> winget orqali Python 3.11 yuklab olinmoqda..."
                winget install --id Python.Python.3.11 -e --silent --accept-package-agreements --accept-source-agreements
                $env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")
                $PythonExe = Find-Python3
                if ($PythonExe) { $installed = $true }
            } catch {
                Write-Host "  -> winget orqali o'rnatilmadi, to'g'ridan-to'g'ri python.org dan yuklanadi..." -ForegroundColor DarkYellow
            }
        }

        if (-not $installed) {
            $PyInstallerUrl = "https://www.python.org/ftp/python/3.11.9/python-3.11.9-amd64.exe"
            $PySetupPath = Join-Path $env:TEMP "python-3.11.9-amd64.exe"
            Write-Host "  -> python.org saytidan Python 3.11.9 yuklab olinmoqda (~25 MB)..."
            [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
            Invoke-WebRequest -Uri $PyInstallerUrl -OutFile $PySetupPath -UseBasicParsing
            Write-Host "  -> Python 3.11.9 avtomatik o'rnatilmoqda (1-2 daqiqa kutib turing)..."
            $procPy = Start-Process -FilePath $PySetupPath -ArgumentList "/quiet InstallAllUsers=1 PrependPath=1 Include_test=0" -Wait -PassThru
            Remove-Item $PySetupPath -Force -ErrorAction SilentlyContinue
            if ($procPy.ExitCode -ne 0) {
                throw "Python o'rnatuvchi xato kodi qaytardi: $($procPy.ExitCode)"
            }
            $env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")
            $PythonExe = Find-Python3
        }

        if (-not $PythonExe) {
            throw "Python 3.11 ni yuklab o'rnatib bo'lmadi. Internet aloqasini tekshiring."
        }
        Write-Host "[OK] Python muvaffaqiyatli o'rnatildi: $PythonExe" -ForegroundColor Green
    } else {
        Write-Host "[1/5] Python topildi: $PythonExe" -ForegroundColor Green
    }

    # 3. Virtual muhit (.venv) va barcha kerakli paketlarni o'rnatish
    $CurrentStep = "[2/5] Virtual muhit (.venv) va kutubxonalarni o'rnatish"
    Write-Host "`n$CurrentStep..." -ForegroundColor Yellow
    $VenvDir = Join-Path $SystemDir ".venv"
    $VenvPy = Join-Path $VenvDir "Scripts\python.exe"

    if (-not (Test-Path $VenvPy)) {
        Write-Host "  -> .venv virtual muhiti yaratilmoqda..."
        & $PythonExe -m venv $VenvDir
        if ($LASTEXITCODE -ne 0) { throw "Virtual muhit (.venv) yaratib bo'lmadi." }
    }

    Write-Host "  -> pip yangilanmoqda va Django, Waitress, WhiteNoise, PyInstaller o'rnatilmoqda..."
    & $VenvPy -m pip install --upgrade pip
    & $VenvPy -m pip install -r (Join-Path $SystemDir "requirements.txt")
    if ($LASTEXITCODE -ne 0) { throw "turnstile_system/requirements.txt paketlarini o'rnatishda xatolik (internetni tekshiring)." }

    if (Test-Path (Join-Path $RootDir "requirements.txt")) {
        Write-Host "  -> Telegram bot paketlari o'rnatilmoqda..."
        & $VenvPy -m pip install -r (Join-Path $RootDir "requirements.txt")
        if ($LASTEXITCODE -ne 0) { Write-Host "  -> Ogohlantirish: qo'shimcha bot paketlarida xato, asosiy tizim davom etadi." -ForegroundColor DarkYellow }
    }
    Write-Host "[OK] Barcha Python paketlari o'rnatildi." -ForegroundColor Green

    # 4. Ma'lumotlar bazasi va mustaqil .exe / Setup.exe yig'ish
    $CurrentStep = "[3/5] Ma'lumotlar bazasini tayyorlash (migrate & collectstatic)"
    Write-Host "`n$CurrentStep..." -ForegroundColor Yellow
    Push-Location $SystemDir
    try {
        & $VenvPy manage.py migrate --noinput
        if ($LASTEXITCODE -ne 0) { throw "Baza migratsiyasida (manage.py migrate) xatolik yuz berdi." }

        & $VenvPy manage.py collectstatic --noinput
        if ($LASTEXITCODE -ne 0) { throw "Statik fayllarni yig'ishda (collectstatic) xatolik yuz berdi." }
        Write-Host "[OK] Baza va statik fayllar tayyor." -ForegroundColor Green

        $CurrentStep = "[4/5] Mustaqil TurniketTizimi.exe va Setup.exe yig'ish"
        Write-Host "`n$CurrentStep (1-2 daqiqa davom etadi)..." -ForegroundColor Yellow
        & $VenvPy build_exe.py
        if ($LASTEXITCODE -ne 0) { throw "PyInstaller orqali TurniketTizimi.exe yig'ishda xatolik yuz berdi." }
        Write-Host "[OK] Tayyor .exe va Setup.exe yaratildi." -ForegroundColor Green
    } finally {
        Pop-Location
    }

    # 5. Windows avto-start xizmatini o'rnatish va ishga tushirish
    $CurrentStep = "[5/5] Windows avto-start xizmatini o'rnatish va ishga tushirish"
    Write-Host "`n$CurrentStep..." -ForegroundColor Yellow
    $BuiltExe = Join-Path $SystemDir "dist\TurniketTizimi.exe"
    if (-not (Test-Path $BuiltExe)) {
        throw "TurniketTizimi.exe fayli topilmadi: $BuiltExe"
    }

    $oldConns = Get-NetTCPConnection -LocalPort 8008 -State Listen -ErrorAction SilentlyContinue
    foreach ($c in $oldConns) {
        Stop-Process -Id $c.OwningProcess -Force -ErrorAction SilentlyContinue
    }
    $procInst = Start-Process -FilePath $BuiltExe -ArgumentList "--install" -Wait -PassThru
    if ($procInst.ExitCode -ne 0) {
        throw "TurniketTizimi.exe --install xato kodi qaytardi: $($procInst.ExitCode)"
    }

    Write-Host "`n============================================================" -ForegroundColor Green
    Write-Host "  [MUVAFFAQIYATLI] BARCHA BOSQICHLAR TUGALLANDI!" -ForegroundColor Green
    Write-Host "  Web boshqaruv paneli: http://127.0.0.1:8008/" -ForegroundColor Cyan
    Write-Host "  Dastur papkasi:       C:\TurniketTizimi\" -ForegroundColor Cyan
    Write-Host "============================================================" -ForegroundColor Green
} catch {
    Write-Host "`n============================================================" -ForegroundColor Red
    Write-Host "  [XATOLIK] O'RNATISH TO'XTADI!" -ForegroundColor Red
    Write-Host "  Qaysi bosqichda: $CurrentStep" -ForegroundColor Yellow
    Write-Host "  Xatolik sababi:  $($_.Exception.Message)" -ForegroundColor White
    Write-Host "  Batafsil log:    $LogFile" -ForegroundColor Gray
    Write-Host "============================================================" -ForegroundColor Red
} finally {
    try { Stop-Transcript | Out-Null } catch {}
}

Write-Host "`nOynani yopish uchun istalgan tugmani bosing..."
$null = $Host.UI.RawUI.ReadKey("NoEcho,IncludeKeyDown")

# renamekor 빌드 스크립트
# 사용법: .\build.ps1

# [주의] build 폴더 전체를 지운 뒤 GUI EXE 만 만든다(일괄처리기는 batch.spec 별도).
$ErrorActionPreference = "Stop"
$ProjectDir = $PSScriptRoot

Write-Host "=== renamekor 빌드 시작 ===" -ForegroundColor Cyan

Set-Location $ProjectDir

# 1. 이전 빌드 정리
Write-Host "[1/4] 이전 빌드 정리..." -ForegroundColor Yellow
if (Test-Path "dist\renamekor") { Remove-Item "dist\renamekor" -Recurse -Force }
if (Test-Path "build")           { Remove-Item "build"          -Recurse -Force }

# 2. PyInstaller 빌드
Write-Host "[2/4] PyInstaller 빌드..." -ForegroundColor Yellow
python -m PyInstaller renamekor.spec --noconfirm
if (-not $?) { Write-Host "빌드 실패!" -ForegroundColor Red; exit 1 }

# 3. 빌드 결과 확인
$distPath = "dist\renamekor"
$exePath  = "$distPath\renamekor.exe"
if (-not (Test-Path $exePath)) {
    Write-Host "EXE 생성 실패!" -ForegroundColor Red; exit 1
}
$sizeMB = [math]::Round((Get-ChildItem $distPath -Recurse | Measure-Object Length -Sum).Sum / 1MB, 1)
Write-Host "  빌드 크기: ${sizeMB} MB" -ForegroundColor Green

# 4. 압축 ZIP 생성 (설치파일 대용)
Write-Host "[3/4] ZIP 패키지 생성..." -ForegroundColor Yellow
# [수정] 압축 파일 이름의 버전 (지금 v1.0.0 으로 남아 있다)
$zipName = "renamekor_v1.0.0_win64.zip"
if (Test-Path $zipName) { Remove-Item $zipName -Force }
Compress-Archive -Path $distPath -DestinationPath $zipName -CompressionLevel Optimal
$zipSizeMB = [math]::Round((Get-Item $zipName).Length / 1MB, 1)
Write-Host "  ZIP: $zipName (${zipSizeMB} MB)" -ForegroundColor Green

# 5. NSIS 설치파일 (NSIS가 설치돼 있으면)
Write-Host "[4/4] NSIS 설치파일 생성..." -ForegroundColor Yellow
$nsisExe = @(
    "C:\Program Files (x86)\NSIS\makensis.exe",
    "C:\Program Files\NSIS\makensis.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1

if ($nsisExe) {
    & $nsisExe "installer.nsi"
    Write-Host "  인스톨러 생성 완료" -ForegroundColor Green
} else {
    Write-Host "  NSIS 미설치 — ZIP만 생성됨" -ForegroundColor DarkYellow
    Write-Host "  NSIS 설치: https://nsis.sourceforge.io/Download" -ForegroundColor DarkYellow
}

Write-Host ""
Write-Host "=== 빌드 완료 ===" -ForegroundColor Cyan
Write-Host "  EXE: $exePath"
Write-Host "  ZIP: $zipName"
Write-Host ""
Write-Host "바로 실행하려면:" -ForegroundColor White
Write-Host "  .\dist\renamekor\renamekor.exe" -ForegroundColor Green

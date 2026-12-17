# First-time setup on Windows. Run in PowerShell:
#
#   powershell -ExecutionPolicy Bypass -File scripts\setup-windows.ps1
#
# The project runs inside WSL 2 (Ubuntu) with Docker Desktop. This script checks both, clones the
# repository inside Ubuntu (so the shell scripts keep Linux line endings) and runs setup-linux.sh there.
# Native programs (wsl, docker) report errors through $LASTEXITCODE; "Stop" would turn their stderr
# output into terminating errors in Windows PowerShell 5.1.
$ErrorActionPreference = "Continue"
$Repo = "https://github.com/susheel7860/competitive-analysis-workflow"
$Dir  = "competitive-analysis-workflow"

# 1. WSL with Ubuntu
$distros = (wsl.exe --list --quiet 2>$null) -replace "`0", "" | Where-Object { $_ -match "Ubuntu" }
if (-not $distros) {
    Write-Host "==> Installing WSL 2 with Ubuntu (needs administrator rights)."
    Start-Process wsl.exe -ArgumentList "--install -d Ubuntu" -Verb RunAs -Wait
    Write-Host "Restart Windows, open 'Ubuntu' once to create your Linux user, then run this script again."
    exit 0
}
$Distro = ($distros | Select-Object -First 1).Trim()

# 2. Docker Desktop with the WSL engine
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Write-Host "Docker Desktop is not installed. Install it (keep 'Use WSL 2 based engine' on):"
    Write-Host "  winget install -e --id Docker.DockerDesktop"
    Write-Host "  or https://www.docker.com/products/docker-desktop/"
    Write-Host "Then start Docker Desktop, enable Settings > Resources > WSL integration > $Distro, and run this script again."
    exit 1
}
wsl.exe -d $Distro --exec docker info *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Docker is not reachable from $Distro. Start Docker Desktop and enable"
    Write-Host "Settings > Resources > WSL integration > $Distro, then run this script again."
    exit 1
}

# 3. Clone inside Ubuntu and run the Linux setup there
Write-Host "==> Cloning into ~/$Dir inside $Distro and starting (you may be asked for your Linux password)."
$cmd = "set -e; command -v git >/dev/null || (sudo apt-get update -qq && sudo apt-get install -y -qq git); " +
       "cd ~; [ -d $Dir ] || git clone $Repo $Dir; cd $Dir; ./scripts/setup-linux.sh"
# --exec passes the arguments as-is (no second round of shell parsing).
wsl.exe -d $Distro --exec bash -lc $cmd
if ($LASTEXITCODE -eq 0) {
    Write-Host ""
    Write-Host "Done. Open http://localhost:8000/docs in your browser."
    Write-Host "The project is at \\wsl$\$Distro\home\<your-user>\$Dir ; edit .env there, then in Ubuntu run:"
    Write-Host "  cd ~/$Dir && ./scripts/run_all.sh --stop && ./scripts/run_all.sh"
}

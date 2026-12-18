# sage.ps1 - run SageMath (Docker image sagemath/sagemath:latest) in the current folder, mounted at /work.
#   .\sage.ps1 solve.sage [args]        run a script
#   .\sage.ps1 -c "print(factor(2^64+1))"   one-liner
#   .\sage.ps1                           interactive
# Needs Docker Desktop running. Run it from the challenge folder (that folder is what gets mounted).
# Runs as root inside the container so it can write into the mount; leftovers like *.sage.py are safe to delete.
# ASCII ONLY.
$ErrorActionPreference = 'Stop'
$here = (Get-Location).ProviderPath
$tty = @()
if (-not [Console]::IsInputRedirected) { $tty = @('-t') }
& docker run --rm -i @tty -u 0:0 -e HOME=/tmp -v "${here}:/work" -w /work --entrypoint /home/sage/sage/sage sagemath/sagemath:latest @args
exit $LASTEXITCODE

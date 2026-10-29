# Corre el bot en la PC escuchando sin pausa (respuesta inmediata).
# Usar en lugar de GitHub Actions, no a la vez: los dos leerian los mismos mensajes.
# Requiere .env (copiar de .env.example) y datos/flota.json.
Set-Location $PSScriptRoot
while ($true) {
    python -m bot --continuo
    Write-Host "El bot se corto; reinicio en 30 s..."
    Start-Sleep -Seconds 30
}

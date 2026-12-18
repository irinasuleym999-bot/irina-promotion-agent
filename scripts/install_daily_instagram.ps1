$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Python = (Get-Command python.exe -ErrorAction Stop).Source
$TaskName = "IrinaAgent-Instagram-Daily-Research"

$Action = New-ScheduledTaskAction -Execute $Python -Argument "`"$RepoRoot\scripts\instagram_collect.py`"" -WorkingDirectory $RepoRoot
$Trigger = New-ScheduledTaskTrigger -Daily -At "10:00"
$Principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 45) -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Principal $Principal -Settings $Settings -Description "Daily local Playwright collection of public Instagram posts into a human-approval queue." -Force | Out-Null

Write-Host ""
Write-Host "Готово: ежедневный поиск Instagram запланирован на 10:00." -ForegroundColor Green
Write-Host "Задача запускается только когда пользователь вошёл в Windows."
Write-Host "Компьютер должен быть включён, а профиль Instagram доступен."
Write-Host "Задание: $TaskName"
Write-Host "Проверка: Get-ScheduledTask -TaskName $TaskName"

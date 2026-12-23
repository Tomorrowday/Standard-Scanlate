param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('uv', 'python_deps', 'frontend', 'playwright', 'app')]
    [string]$Kind,
    [int]$ExitCode = 1
)

$ErrorActionPreference = 'SilentlyContinue'

Write-Host ''
Write-Host '============================================================'

switch ($Kind) {
    'uv' {
        Write-Host 'ОШИБКА: НЕ УДАЛОСЬ СКАЧАТЬ МЕНЕДЖЕР ЗАВИСИМОСТЕЙ UV'
        Write-Host '============================================================'
        Write-Host 'Причина: скорее всего нет доступа к GitHub/интернету или загрузку'
        Write-Host 'блокирует антивирус.'
        Write-Host ''
        Write-Host 'Что сделать:'
        Write-Host '  1. Проверьте подключение к интернету, отключите VPN/прокси, если они мешают.'
        Write-Host '  2. Добавьте папку программы в исключения антивируса.'
        Write-Host '  3. Запустите start.bat ещё раз.'
        Write-Host '  4. Если не помогло, установите uv вручную: https://docs.astral.sh/uv/'
    }
    'python_deps' {
        Write-Host 'ОШИБКА: НЕ УДАЛОСЬ УСТАНОВИТЬ PYTHON-ЗАВИСИМОСТИ'
        Write-Host '============================================================'
        Write-Host 'Причина: обычно это обрыв интернета, блокировка загрузки антивирусом,'
        Write-Host 'нехватка места на диске или повреждённая папка .venv.'
        Write-Host ''
        Write-Host 'Что сделать:'
        Write-Host '  1. Проверьте интернет и отключите VPN/прокси, если они мешают загрузке.'
        Write-Host '  2. Убедитесь, что на диске есть хотя бы 6 ГБ свободного места.'
        Write-Host '  3. Добавьте папку программы в исключения антивируса.'
        Write-Host '  4. Запустите start.bat ещё раз.'
        Write-Host '  5. Если ошибка повторяется, удалите папку .venv и снова запустите start.bat -'
        Write-Host '     зависимости скачаются заново.'
    }
    'frontend' {
        Write-Host 'ОШИБКА: НЕ УДАЛОСЬ ПОДГОТОВИТЬ ИНТЕРФЕЙС ПРОГРАММЫ'
        Write-Host '============================================================'
        Write-Host 'Причина: не найдены собранные файлы интерфейса, а собрать их не получилось.'
        Write-Host 'Обычно так бывает, если архив распакован не полностью, файлы перенесены'
        Write-Host 'отдельно от остальных или не установлен Node.js 20+.'
        Write-Host ''
        Write-Host 'Что сделать:'
        Write-Host '  1. Скачайте release-архив Standard Scanlate заново и полностью распакуйте его.'
        Write-Host '  2. Запускайте start.bat из корня распакованной папки, не переносите файлы по одному.'
        Write-Host '  3. Если запускаете из git-клона, установите Node.js 20+ или соберите интерфейс:'
        Write-Host '     npm run install:frontend и затем npm run build.'
    }
    'playwright' {
        Write-Host 'ОШИБКА: НЕ УДАЛОСЬ УСТАНОВИТЬ CHROMIUM ДЛЯ PLAYWRIGHT'
        Write-Host '============================================================'
        Write-Host 'Причина: Chromium не скачался или не распаковался. Обычно мешают'
        Write-Host 'интернет/VPN/прокси, антивирус, нехватка места на диске или'
        Write-Host 'повреждённая папка загрузок Playwright.'
        Write-Host ''
        Write-Host 'Что сделать:'
        Write-Host '  1. Проверьте интернет, отключите VPN/прокси и повторите запуск start.bat.'
        Write-Host '  2. Проверьте, что на диске C: есть свободное место.'
        Write-Host '  3. Добавьте папку программы и папку %LOCALAPPDATA%\ms-playwright'
        Write-Host '     в исключения антивируса.'
        Write-Host '  4. Если браузер скачался не полностью, удалите папку %LOCALAPPDATA%\ms-playwright'
        Write-Host '     и снова запустите start.bat.'
    }
    'app' {
        Write-Host 'ОШИБКА: STANDARD SCANLATE НЕ СМОГ ЗАПУСТИТЬСЯ'
        Write-Host '============================================================'
        Write-Host ("Причина и подробности — в сообщениях выше (код выхода: {0})." -f $ExitCode)
        Write-Host ''
        Write-Host 'Что сделать:'
        Write-Host '  1. Закройте другие окна Standard Scanlate: возможно, порт 8765 уже занят.'
        Write-Host '  2. Если выше есть WinError 1114/126 или c10.dll — установите/обновите'
        Write-Host '     Microsoft Visual C++ Redistributable 2015-2022 (x64):'
        Write-Host '     https://aka.ms/vs/17/release/vc_redist.x64.exe'
        Write-Host '     затем перезагрузите Windows.'
        Write-Host '  3. Если выше ошибка про отсутствующие модули или пакеты — удалите папку'
        Write-Host '     .venv и снова запустите start.bat.'
        Write-Host '  4. Перезапустите start.bat. Если ошибка повторяется, приложите текст ошибки'
        Write-Host '     выше к issue на GitHub.'
    }
}

Write-Host '============================================================'
exit 0

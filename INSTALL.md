# Встановлення: інструкція для Claude Code

Цей файл читає агент. Людина лише вставила в Claude Code один рядок і чекає. Зроби все сам, нічого не проси робити руками, крім підтвердження дозволів. Git і акаунт GitHub не потрібні.

## Windows

1. Завантаж набір у `C:\montage` (коротка тека без кирилиці в шляху — це важливо для розпізнавання мовлення). Якщо тека вже є, це оновлення: файли набору перезапиши, теки `work`, `bin`, `models` не чіпай.

```powershell
$zip = "$env:TEMP\claude-montage-kit.zip"; $tmp = "$env:TEMP\claude-montage-kit-unzip"
Invoke-WebRequest "https://github.com/vasyl-sm/claude-montage-kit/archive/refs/heads/main.zip" -OutFile $zip -UseBasicParsing
if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
Expand-Archive $zip $tmp
New-Item -ItemType Directory -Force C:\montage | Out-Null
Copy-Item "$tmp\claude-montage-kit-main\*" C:\montage -Recurse -Force
Remove-Item $zip -Force; Remove-Item $tmp -Recurse -Force
```

2. Запусти встановлення у фоні (завантажується модель на 1,6 ГБ, це кілька хвилин):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File C:\montage\install\windows.ps1
```

Скрипт сам ставить ffmpeg, Python, numpy, Node.js, whisper.cpp і модель. Відеокарту визначає сам: з NVIDIA розпізнавання йде на відеокарті, з AMD чи Intel — на процесорі; кодування відео в будь-якому разі піде через відеокарту, якщо вона це вміє.

3. Якщо скрипт упав, прочитай помилку й полагодь сам. Типові випадки:
   - «Python … термінал його ще не бачить»: запусти скрипт ще раз у новому процесі PowerShell;
   - немає `winget`: постав ffmpeg, Python і Node.js іншим способом (офіційні інсталятори) і запусти скрипт знову;
   - whisper не запускається: `powershell -ExecutionPolicy Bypass -File C:\montage\install\windows.ps1 -Cpu`.

4. Перевір: `cd C:\montage; python -m montage doctor` — усі рядки мають бути з ✓.

## macOS

```bash
mkdir -p ~/montage && curl -L https://github.com/vasyl-sm/claude-montage-kit/archive/refs/heads/main.tar.gz | tar -xz --strip-components 1 -C ~/montage && bash ~/montage/install/mac.sh
```

Потрібен Homebrew. Якщо його немає, скажи людині поставити його з <https://brew.sh> і продовж.

## Після встановлення

1. Прочитай `CLAUDE.md` у теці набору: це правила монтажу. Далі працюй за ними.
2. Додай теку набору до робочих тек цієї сесії, якщо можеш; усі команди запускай із неї.
3. Скажи людині коротко, без технічних деталей:
   - що все встановлено і де лежить набір;
   - що наступного разу досить відкрити цю теку в Claude Code;
   - що тепер можна написати, яке відео змонтувати, і дай один приклад запиту з `README.md`.

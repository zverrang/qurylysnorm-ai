# HANDOFF — QurylysNorm AI · 3D-прогулка по квартире

Обновлено: 2026-12-07
Рабочая папка: `C:\Documents\Проект по умолчанию\qurylysnorm-ai`
Прод: <https://qurylysnorm-ai.streamlit.app>
Репозиторий: <https://github.com/zverrang/qurylysnorm-ai>

Этот файл — единственная точка входа для следующего ИИ/разработчика. Прочитай его целиком, потом открой `static/tour3d.html` и `streamlit_app.py` в указанных ниже местах.

---

## 1. Что уже работает

- Вход теперь двухшаговый: логин/пароль Streamlit → **экран двери** (`static/hero3d.html?stage=door`: та же модель, камера съезжает с орбиты к входной двери) → нажатие на дверь → рабочая страница. Автоматического перехода после пароля нет.
- Дом на экране входа (`static/hero3d.html`) — из `origin/main`, но камера переделана в **постоянное вращение** (витрина, ~39 с на оборот); ползунок мыши слегка наклоняет камеру.
- Рабочая страница: **сцена `static/tour3d.html?scene=live` — полноэкранный фон на весь экран** (не полоса в 340 px). Интерфейс лежит поверх затемнённой вуали; при смене раздела все кнопки прячутся и камера едет по квартире на весь экран, затем интерфейс возвращается.
- Смена раздела перезагружает кадр сцены с `&from=<прошлая комната>`: камера начинает в предыдущей комнате и идёт по коридору в новую. См. раздел 10.
- Камера начинает снаружи, подходит к входной двери, дверь открывается, камера останавливается у порога. Появляется кнопка **«Кіру үшін басыңыз» / «Нажмите, чтобы войти»**. Пока посетитель не нажмёт, камера ждёт; после нажатия входит в коридор и идёт в комнату открытого раздела.
- Разделы (`st.segmented_control`) = комнаты:
  - `check` → кабинет `study`
  - `history` → спальня `bedroom`
  - `chat` → гостиная `living`
  - `base` → кухня-столовая `dining`
- При переключении раздела камера идёт из текущей комнаты в новую по коридору: покачивание (bob), лёгкий крен (roll), поворот головы (yaw), плавное приближение к финальному ракурсу.
- Если кликнуть раздел во время ходьбы: камера либо перестраивается из коридора (`directWalk`), либо запоминает комнату в очереди и идёт туда после текущего маршрута. HUD переключается сразу.
- Интро проигрывается один раз на вход (токен в URL + `sessionStorage.qnIntroSeen`). Повторный вход после logout получает новый токен и снова проигрывает интро; обычный reload страницы — нет.
- `prefers-reduced-motion`: без интро и ходьбы, сразу статичный кадр нужной комнаты; переключение разделов меняет кадр без анимации.
- Мобильная ширина 377 px проверена: горизонтального скролла нет, HUD и точки комнат синхронизированы, ошибок в консоли нет.
- Модель квартиры детальная: стены 2.72 м, проёмы, двери с наличниками и латунными ручками, окна, кухня, санузел, спальня, кабинет, гостиная, растения, светильники, картины, плинтусы, тени, текстуры.
- Старый код до объединения с `origin/main` сохранён в ветке `walkthrough-old` (`8f3be4e`). Временный worktree `..\qurylysnorm-origin` содержит чистый `origin/main` до нашей работы; его можно удалить, когда больше не нужен.

Текущий code-checkpoint: `b425f90` — «Cinematic walk-through band: click-to-enter door, section-driven camera, detailed flat». После коммита этого файла точный HEAD смотри `git log -1 --oneline`.

---

## 2. Файлы

### `C:\Documents\Проект по умолчанию\qurylysnorm-ai\static\tour3d.html`

Главный файл прогулки (≈1430 строк). Внутри:

- Three.js r170 из `static/vendor/three.module.min.js`.
- Два режима по `?scene=`:
  - `scene=login` — запасной/старый режим, сейчас не используется на странице входа (там remote `hero3d.html`).
  - `scene=rooms` — рабочая 3D-полоса.
- Вся геометрия квартиры: `buildFlat()`, `door()`, `wallRun()`, кухня, спальня, кабинет, гостиная, санузел, декор.
- Комнаты и маршруты:
  - `ROOMS` — финальные `eye`/`focus`, у `study` есть промежуточная точка `via`.
  - `NODE` — точки `junction`/`door` для перехода между комнатами.
  - `VIEW_ROOMS = ["study", "bedroom", "living", "dining"]` — порядок кнопок разделов.
  - `buildPath()`, `directWalk()`, `goTo()`, `canRetarget()`, `updateRooms()`.
- Интро и дверь:
  - `INTRO = params.get("intro") || ""` — одноразовый токен, не флаг.
  - `sessionStorage.qnIntroSeen` хранит последний проигранный токен.
  - `entryDoor.rotation.y` меняется `-0.58 → -1.55`.
  - `showEnter(true/false)` показывает кнопку и временно ставит `window.frameElement.style.pointerEvents = "auto"` (в родительской странице iframe обычно `pointer-events:none`, чтобы колесо мыши не застревало в 3D).
  - `resumeIntro()` — нажатие кнопки/клик по полосе/Enter/Space; ставит `walk.entered` и продолжаёт маршрут.
- Синхронизация с Streamlit:
  - `navRoom()` читает `window.parent.document`, ищет группу `[data-testid="stButtonGroup"]` ровно с 4 кнопками, смотрит `aria-checked`; порядок = `VIEW_ROOMS`.
  - `watchNav()` — `MutationObserver` + rAF; всегда активен.
  - Кросс-доменный fallback: если родитель недоступен, сцена не падает, просто не переключается.
- HUD: бренд, 4 точки, название комнаты; позиция и язык берутся из `lang=kk|ru`.

### `C:\Documents\Проект по умолчанию\qurylysnorm-ai\streamlit_app.py`

Точки интеграции:

- `VIEW_ROOMS = {...}` рядом с `VIEWS` (строка ≈ 40).
- CSS-блок `/* --- 3D tour band on the working page --- */` (около строки 128): делает iframe full-width, добавляет рамку, тень, высоту `clamp(...)`, отключает `pointer-events` (кроме момента ожидания у двери).
- `ss.setdefault("tour_from", None)` (около строки 331).
- При успешном логине: `ss.hero_intro = pysecrets.token_hex(4)` (около строки 448), затем `st.rerun()`.
- `_on_nav()` (около строки 485): если раздел меняется, записывает комнату, из которой уходим, в `ss.tour_from`.
- После `st.segmented_control("nav", ...)` (около строки 521):
  - собирает URL `app/static/tour3d.html?scene=rooms&lang=...&intro=<token>&from=<room>`;
  - вставляет `st_iframe(..., height=340, scrolling=False)`;
  - сразу очищает `ss.tour_from = None`.

### `static/hero3d.html`

3D-домик на экране входа из нового `origin/main`. Не изменён. Если понадобится наш более детальный интерьер на логине — используй `static/tour3d.html` как основу или ветку `walkthrough-old`, но не ломай текущий экран входа.

### `static/plan3d.html`

3D-модель проверенного плана из remote. Не изменён. Вставляется через `plan3d_src(rec, ss.imgs)`.

### Ключевые координаты

Модель 10.4 × 7.2 м. Вход в стене `z=0`, проём `x 4.35–5.25`; коридор `x 4.0–5.6`.

- Гостиная: `x<4.0, z<3.8`; диван `(2.35,1.42)`, ТВ на `z=3.55`.
- Dining: `x<4.0, z 3.8–5.4`; стол `(2.0,4.45)` 1.3×0.8, стулья `(1.03/2.97,4.45)`, sideboard `(1.15,5.19)`.
- Study: `x>5.6, z>3.8`; спальня: `x>5.6, z<3.8`; санузел: `z>5.4`.
- Двери room-to-corridor: living `z=4.0 x2.05–2.95`, dining `z=4.0 x4.5–5.3`, bath `z=4.0 x6.15–7.0`, bedroom `z=5.6 x1.5–2.4`, study `z=5.6 x5.0–5.9`, dining→bath `x=5.4 z2.6–3.45`.

Финальные кадры:

```js
living:  eye [3.70, 2.90]  focus [2.10, 1.00, 1.25]
dining:  eye [3.75, 3.95]  focus [1.45, 1.02, 4.80]
study:   eye [8.20, 6.45]  focus [9.55, 1.00, 5.10]  via [6.90, 5.60]
bedroom: eye [5.82, 2.95]  focus [8.05, 1.00, 1.15]
```

---

## 3. Локальный запуск

```powershell
cd "C:\Documents\Проект по умолчанию\qurylysnorm-ai"
.\.venv\Scripts\python.exe -m streamlit run streamlit_app.py --server.headless true --server.port 8501
```

Проверка: <http://localhost:8501>

Локальные секреты: `.streamlit/secrets.toml` (gitignored). В `[users]` есть тестовые логины; не коммить файл и не перезаписывай его.

Если локальный Streamlit уже запущен и висит на старой версии — перезапусти процесс. В рабочей сессии был запущен процесс на порту 8501.

---

## 4. Обязательные проверки перед каждым пушем

```powershell
cd "C:\Documents\Проект по умолчанию\qurylysnorm-ai"

# 1. JS-синтаксис модуля внутри HTML
$html = Get-Content -Raw static\tour3d.html
$m = [regex]::Match($html, '(?s)<script type="module">(.*?)</script>')
Set-Content -Encoding utf8 "$env:TEMP\qn_tour_check.mjs" $m.Groups[1].Value
node --check "$env:TEMP\qn_tour_check.mjs"

# 2. Python и smoke-тест
.\.venv\Scripts\python.exe -m py_compile streamlit_app.py
.\.venv\Scripts\python.exe tests\smoke_test.py
```

Ожидаемо: `node --check` молчит, затем `smoke test: OK`, `py_compile` без ошибок.

Ручной сценарий в браузере (обязательно после правок сцены):

1. Очистить `sessionStorage`, войти тестовым пользователем.
2. Дождаться, пока камера подойдёт к двери; проверить кнопку входа, клик; проверить, что камера вошла и доехала до комнаты.
3. Переключить все 4 раздела; проверить HUD, точки, отсутствие ошибок в консоли.
4. Кликнуть раздел во время ходьбы; проверить, что камера корректно перестраивается.
5. Reload: интро не должно повторяться.
6. Проверить ширину ~377 px: нет горизонтального скролла, кнопка входа не перекрывает HUD.
7. В DevTools включить `prefers-reduced-motion: reduce`: сцена статична, разделы переключаются.

---

## 5. Деплой на живой сайт

Ключ: `C:\Users\zverr\.ssh\qurylysnorm_deploy` (deploy key, только push; приватный ключ не коммитить).

```powershell
cd "C:\Documents\Проект по умолчанию\qurylysnorm-ai"
$env:GIT_SSH_COMMAND='ssh -i "C:/Users/zverr/.ssh/qurylysnorm_deploy" -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new'

git status --short
git add -A
git commit -m "Короткое описание изменения"
git push origin HEAD:main
```

`HEAD:main` — потому что локальная рабочая ветка может называться `cinematic-tour`; пуш идёт в `main`, Streamlit Cloud сам пересобирает приложение. После пуша:

```powershell
git branch -f main HEAD   # синхронизировать локальный main (если ты не на main)
git log -1 --oneline
```

Правило проекта: **каждое изменение = проверки → commit → push в `main` → дождаться пересборки → проверить прод.** Не делать force-push. Не пушить секреты и `.streamlit/secrets.toml`.

Проверка прода: открыть <https://qurylysnorm-ai.streamlit.app>, войти, пройти сценарий из раздела 4. Streamlit Cloud пересобирает приложение 1–3 минуты; если старое поведение — проверить статус деплоя в панели Streamlit Cloud и обновить страницу с очисткой кэша.

---

## 6. Текущий git-контекст

- `origin/main` = наш code-checkpoint `b425f90` (на момент написания; проверь `git log`).
- Локальная ветка `cinematic-tour` = база `origin/main` (`6a61d2f`) + наша фича.
- Локальный `main` синхронизирован с code-checkpoint.
- `walkthrough-old` = `8f3be4e` — старая реализация до merge с remote (только для справки).
- `qurylysnorm-origin` — временный worktree с чистым `origin/main` до нашей фичи.

Если `origin/main` снова ушёл вперёд:

```powershell
git fetch origin
git switch cinematic-tour
git rebase origin/main        # или merge, но не force-push
# разрешить конфликты в streamlit_app.py / static/tour3d.html
```

Не перезаписывай новые remote-функции: историю, `plan3d`, слайдер «до/после», compliance index, анимации после расчёта.

---

## 7. Известные ограничения и следующие шаги

- На ширине 377 px четыре раздела переносятся на две строки (`Тексеру/Тарих/Сұрақ` и `База` под ними). Это стиль нового remote; при желании сократить подписи или оставить только иконки на мобильном.
- Экран входа использует remote-домик `hero3d.html`, а не наш детальный интерьер. Если нужен детальный домик на логине — объединять осторожно, не ломая новый remote.
- В `static/tour3d.html` остались неиспользуемые login-ветки (`MODE === "login"`); их можно удалить после того, как экран входа окончательно закрепится на `hero3d.html`.
- `prefers-reduced-motion` и desktop-ширину после появления click-gate стоит перепроверить в реальном браузере (QA-страницы для десктопа удалены).
- Временный worktree `..\qurylysnorm-origin` можно удалить: `git worktree remove "C:\Documents\Проект по умолчанию\qurylysnorm-origin"`.

---

## 8. Быстрая диагностика

- **Нет сцены за интерфейсом** — открой iframe напрямую: `http://localhost:8501/app/static/tour3d.html?scene=live&lang=kk`; проверь консоль и `static/vendor/three.module.min.js`.
- **Интерфейс не вернулся после проезда** — на `<html>` залип класс `qn-cine`; сцена снимает его по завершении маршрута, а также аварийно через 12 с (`cineAt`); старый экземпляр сцены не должен гасить класс (`pagehide` убран намеренно).
- **Переход рваный/дёргается** — смена раздела пересоздаёт iframe сцены (Streamlit монтирует новый элемент), это ожидаемо; проход начинается после загрузки кадра, длительность считается по реальному времени (`dt` не зажат до 0.05 с).
- **Дверь на экране входа не реагирует** — сцена `hero3d.html?stage=door` нажимает скрытую кнопку `door-enter` в родителе (same-origin); проверь, что она есть в DOM (`st.button("door-enter", key="door_enter")`) и `.st-key-door_enter` скрыт только через CSS.
- **Камера не переключается** — проверь, что в родителе есть `[data-testid="stButtonGroup"]` с 4 кнопками и `aria-checked`; в DevTools выполни `document.querySelectorAll('[data-testid="stButtonGroup"]')`.
- **После смены раздела камера стартует не из той комнаты** — смотри `ss.tour_from` и `_on_nav`; `from=` должен быть комнатой предыдущего раздела.
- **Сцена дёргается при reload** — `boot` ждёт родительский nav до 1400 мс и скрывает canvas до готовности; не убирай `booting` без необходимости.
- **Ошибка 403/404 на `/app/static/tour3d.html`** — файл не закоммичен или Streamlit Cloud ещё пересобирается. На Streamlit Cloud статика живёт по `/~/+/app/static/...`, а не по `/app/static/...`.

---

## 9. Главное правило для следующего ИИ

Не оставляй изменения только локально. После любой правки:

1. Прогнать проверки из раздела 4.
2. Обновить этот `HANDOFF.md`, если изменились маршруты, точки, параметры URL или логика.
3. Сделать commit и push в `main`.
4. Дождаться пересборки и проверить прод.
5. Записать в ответ пользователю путь к изменённому файлу и что именно задеплоено.

---

## 10. Новый вход и полноэкранная сцена (2026-12-07, DeepSeek Harness)

Три стадии, состояние в `ss.stage`:

| stage | Что видно | Как выйти |
|---|---|---|
| `login` | `static/hero3d.html` (дом крутится) + карточка `Кіру` | верный пароль → `stage="door"`, `ss.boot=<token>`, `st.rerun()` |
| `door` | `static/hero3d.html?stage=door` на весь экран — та же модель, что крутилась на логине; камера съезжает с орбиты к входной двери | клик по двери/`#cta` → JS нажимает скрытую `st.button("door-enter", key="door_enter")` → `stage="app"` |
| `app` | `static/tour3d.html?scene=live` — 3D на весь экран фоном + интерфейс поверх; после двери сначала проезд в квартиру от порога (`&enter=1`), интерфейс проявляется по его окончании | — |

Вход в макете `static/hero3d.html` (`stage=door`) — в модели дорисован портал с дверной створкой у входа в квартиру (`ENTRY` x≈4.85, z=7.2, высота 2.12 м, латунная ручка) и тёплый свет у двери; камера за 2.9 с переезжает с позиции орбиты к двери, створка подсвечивается при наведении и открывается при клике. Тексты kk/ru, кнопка `#cta` + Enter/Space. Отладка: `window.__qn` (`stage`, `settled`, `doorOnScreen`, `hit(x,y)`, `enter()`, `pos`, `triangles`).

Режимы `static/tour3d.html`:

- `scene=live` — полноэкранный фон. `boot` (новый токен) = пройти от двери в комнату раздела; `from=<room>` = пройти из предыдущей комнаты в новую; иначе статичный кадр.
- Во время прохода сцена ставит `<html class="qn-cine">` в родителе: CSS прячет все `stElementContainer` (кроме самой сцены), шапку и сайдбар; по завершении снимает класс. Аварийный сброс — 12 с (`cineAt`).
- `scene=rooms` — старый режим полосы (оставлен для совместимости), `scene=login` — не используется.

Слои CSS (важно не перепутать — iframe сцены живёт **внутри** `stMain`):

1. `[data-testid="stElementContainer"]:has(iframe[src*="scene=live"])` — `position:fixed; inset:0; z-index:1`.
2. `[data-testid="stMain"]::before` — вуаль `rgba(11,10,9,.85)` + `backdrop-filter: blur(3px)`, `z-index:2`.
3. `[data-testid="stElementContainer"]:not(:has(iframe[src*="scene=live"]))` — интерфейс, `z-index:3`.

Поэтому нельзя вешать `opacity/z-index` на `stMain` или `stMainBlockContainer`: это делает их stacking context и ломает порядок слоёв.

Проверки перед пушем — те же (раздел 4) плюс `node --check` для `static/hero3d.html` и `static/tour3d.html`.

**Вход в квартиру после двери.** Кнопка двери ставит `ss.enter_walk`, раннер добавляет в URL сцены `&enter=1`. Сцена сразу вешает в родителя непрозрачный оверлей `#qn-entry-cover` со стоп-кадром `static/rooms/entry.jpg`, ставит камеру в проём (4.8; 1.10) и после первого отрисованного кадра едет `directWalk(start)`; на старте проезда оверлей плавно гаснет (`cine(true)`), по прибытии `cine(false)` снимает `qn-cine` — интерфейс проявляется за 0.6 с. Стоп-кадр проёма снимается через `?pose=entry` (в этом режиме HUD скрыт, сцена статична).

QA-скрипты (вне репозитория, `C:\Documents\deepseek-harness\default-workspace\_qa\`): `final_visual.py` (весь сценарий + скриншоты), `walk_check.py` (таймлайн `qn-cine` и комнат), `probe_cine.py` (внутреннее состояние сцены через `window.__qnLive`), `preview.py` (отдельная сцена), `layers.py` (разбор слоёв и фона).

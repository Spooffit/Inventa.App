# Inventa

Информационная система учёта оборудования организации. В проекте Django реализованы одиннадцать прикладных таблиц. Схема создаётся [начальной миграцией](inventory/migrations/0001_initial.py).

[Открыть демонстрационный стенд Inventa](https://inventa-6jtq.onrender.com/) - холодный старт требует около 1 минуты.

| Пользователь | Пароль | Раздел для проверки |
| --- | --- | --- |
| `demo_admin` | Inv-E21C0028BC46C6397B6A5824C75B6231BCF9A977 | Inv-E21C0028BC46C6397B6A5824C75B6231BCF9A977 |
| `demo_specialist` | Inv-308650DFC25E2DDFACB78DC5E623C47035677510 | Inv-308650DFC25E2DDFACB78DC5E623C47035677510 |
| `demo_employee` | Inv-925C3BE0DA0A410E0F92603FD89985BD9D196C9F | Inv-925C3BE0DA0A410E0F92603FD89985BD9D196C9F |

## Локальный запуск

Нужны Python 3.13 и PostgreSQL. Подготовьте пустую базу и роль с правами на создание таблиц в ней. Выполните в PowerShell из каталога приложения.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:DJANGO_SECRET_KEY = .\.venv\Scripts\python.exe -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
$env:DJANGO_DEBUG = "1"
$env:PGDATABASE = "inventa"
$env:PGUSER = "inventa"
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py setup_roles
.\.venv\Scripts\python.exe manage.py createsuperuser
.\.venv\Scripts\python.exe manage.py runserver
```

По умолчанию подключение идёт к `127.0.0.1:5432`. Для другого сервера задайте `PGHOST` и `PGPORT`. Если для локальной роли нужен пароль, передайте его через `PGPASSWORD`. Секреты и пароль передаются через окружение.

## Запуск в Docker

Создайте пустую PostgreSQL и задайте в локальном файле `.env.docker` случайный `DJANGO_SECRET_KEY` и параметры подключения `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGPASSWORD`. Вместо параметров `PG*` можно указать `DATABASE_URL`. Для PostgreSQL на компьютере с Docker Desktop используйте `PGHOST=host.docker.internal`.

```powershell
docker build -t inventa .
docker run --rm -p 127.0.0.1:8000:8000 --env-file .env.docker inventa
```

Контейнер применяет миграции, настраивает роли и запускает Gunicorn. Сайт доступен по адресу [http://localhost:8000/](http://localhost:8000/), проверка подключения к базе — по пути `/health/`. Для собственного домена задайте `DJANGO_ALLOWED_HOSTS`.

## Восстановление из SQL

В каталоге [`database`](database/) лежат [схема PostgreSQL 17](database/schema.sql) и [синтетические демонстрационные данные](database/demo-data.sql). Схема включает прикладные таблицы, ограничения, миграции Django и разрешения трёх ролей. Восстановление выполняйте в новой пустой базе.

После настройки локального окружения из предыдущего раздела создайте пустую базу `inventa_restore` с владельцем `inventa`. С `psql` версии 17 выполните:

```powershell
$env:PGDATABASE = "inventa_restore"
psql -X -v ON_ERROR_STOP=1 -f database/schema.sql -f database/demo-data.sql
.\.venv\Scripts\python.exe manage.py migrate --noinput
.\.venv\Scripts\python.exe manage.py changepassword demo_admin
.\.venv\Scripts\python.exe manage.py changepassword demo_specialist
.\.venv\Scripts\python.exe manage.py changepassword demo_employee
.\.venv\Scripts\python.exe manage.py runserver
```

Команды `changepassword` предлагают задать пароль для каждой восстановленной записи. Для запуска с пустой схемой достаточно применить `database/schema.sql` и создать локального администратора через `createsuperuser`.

## Развёртывание на Render с Neon

1. Создайте проект Neon Free и выделенную базу для демонстрации. В окне **Connect** скопируйте прямую строку подключения PostgreSQL с параметрами TLS.
2. Подключите Git-репозиторий приложения в Render через **New → Blueprint** и выберите [render.yaml](render.yaml). Укажите строку Neon в переменной `DATABASE_URL`. Render сам создаст `DJANGO_SECRET_KEY`.
3. Дождитесь запуска сервиса и откройте его адрес `*.onrender.com`. Точка `/health/` возвращает `200`, когда приложение подключено к PostgreSQL.

Blueprint использует Python 3.13, Gunicorn и WhiteNoise. При сборке устанавливаются зависимости и собираются статические файлы. На Render Free миграции и настройка ролей выполняются перед запуском Gunicorn. Для собственного домена добавьте его имя в `DJANGO_ALLOWED_HOSTS`.

Документация [Render Blueprint](https://render.com/docs/blueprint-spec) и [подключение Django к Neon](https://neon.com/docs/guides/django).

## Демонстрационные данные

Из каталога приложения запустите `python manage.py seed_demo` после миграций. Для локальной базы используйте настройки из раздела запуска и задайте три пароля из примера ниже. Для демонстрационной базы Neon выполните команды из PowerShell 7 с активным виртуальным окружением.

```powershell
$env:DATABASE_URL = Read-Host -MaskInput 'Строка подключения Neon'
$env:DJANGO_SECRET_KEY = python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
$env:INVENTA_DEMO_ADMIN_PASSWORD = Read-Host -MaskInput 'Пароль администратора'
$env:INVENTA_DEMO_SPECIALIST_PASSWORD = Read-Host -MaskInput 'Пароль специалиста'
$env:INVENTA_DEMO_EMPLOYEE_PASSWORD = Read-Host -MaskInput 'Пароль сотрудника'
python manage.py migrate --noinput
python manage.py seed_demo
```

Команда создаёт три единицы оборудования, проведённые операции, ожидающую заявку, закрытую ведомость, вложение и обращения. Повторный запуск сохраняет созданные записи, последующие правки и пароли. Подсказки по переменным окружения есть в [.env.example](.env.example). Django читает переменные из окружения процесса.

## Публичный раздел

По адресу `/` открывается главная страница Inventa. В меню доступны десять страниц, включая инструкции по учёту, печатные образцы бланков, частые вопросы и обратную связь. Страницы и форма доступны гостям.

Форма сохраняет обращения в очередь «Обратная связь» в Django Admin. Администратор видит данные отправителя и статус обращения. Вход в рабочий кабинет доступен через `/login/`, переход в назначенный кабинет — через `/account/`.

## Роли и кабинеты

После миграций выполните `setup_roles`. Команда настраивает права трёх групп и сохраняет их участников при повторном запуске. Создайте учётные записи в Django Admin и назначьте группы.

- **Администратор** работает в `/admin/`. Для делегированной учётной записи суперпользователь назначает группу «Администратор» и включает признак персонала. Администратор управляет справочниками, обратной связью и учётными записями специалистов и сотрудников. Роли и права доступны ему для просмотра.
- **Специалист по учёту** входит через `/login/` и работает с реестром, регистрацией оборудования, журналом, заявками и инвентаризациями.
- **Сотрудник** входит через `/login/`, подаёт заявки и просматривает закреплённое оборудование, свои заявки, историю и печатные акты.

В админке обращения «Новое» можно отметить обработанными, а обработанные — архивировать массовым действием. Акт выдачи или возврата открывается для печати в журнале или разделе «Мои акты». Там же доступна выгрузка DOCX.

## Вложения к оборудованию

Карточка открывается по инвентарному номеру в реестре или в разделе «Моё оборудование». Специалист добавляет и скачивает файлы из карточки. Сотрудник скачивает вложения к оборудованию, которое закреплено за ним на момент запроса.

Приложение принимает JPEG, PNG и PDF размером до 2 МиБ. Для изображений действует лимит в 24 мегапикселя. PDF принимается без шифрования. Сервер проверяет содержимое файла с помощью Pillow или pypdf и хранит исходные байты в PostgreSQL.

## Выгрузка документов

- Акт выдачи или возврата формируется из [шаблона Word](inventory/document_templates/transfer_act.docx) через docxtpl. Специалист скачивает акты из журнала, сотрудник — из журнала или раздела «Мои акты» для операций со своим участием.
- В карточке закрытой инвентаризации специалист скачивает ведомость XLSX. В неё входят реквизиты проверки, итоги наличия и строки, сохранённые в ведомости при открытии и заполнении.

## Бизнес-операции

Серверные функции находятся в `inventory.services`. Каждая принимает текущего пользователя Django в параметре `actor`. Права назначаются через группы Django. Ошибки правил учёта возвращаются как `ValidationError` с кодом, ошибки доступа — как `PermissionDenied`.

| Сценарий | Функции | Разрешения Django |
| --- | --- | --- |
| Постановка на учёт | `register_equipment` | `inventory.add_equipment` |
| Подача заявки | `submit_issue_request`, `submit_return_request` | `inventory.add_equipmentrequest` |
| Выдача и возврат | `issue_equipment`, `return_equipment` | `inventory.change_equipmentrequest` и `inventory.change_equipment` |
| Отказ по заявке | `reject_request` | `inventory.change_equipmentrequest` |
| Перемещение и списание | `move_equipment`, `retire_equipment` | `inventory.change_equipment` |
| Журнал операций | `operation_history` | `inventory.view_equipmentoperation`. Полная история доступна с правом `inventory.change_equipment`, сотрудник видит операции со своим участием. |
| Инвентаризация | `open_inventory`, `record_inventory_result`, `close_inventory` | Соответственно `inventory.add_inventory`, `inventory.change_inventoryitem`, `inventory.change_inventory` |

При проведении операции карточка, запись журнала и решение по заявке сохраняются атомарно. Инвентаризация фиксирует состав оборудования в месте размещения на момент открытия и закрывается после проверки каждой строки.

## Проверка схемы и бизнес-операций

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe manage.py test inventory
.\.venv\Scripts\python.exe manage.py sqlmigrate inventory 0001
```

Тесты Django создают отдельную базу `test_<PGDATABASE>`. Запускайте их с локальной тестовой ролью и правом `CREATEDB`. Проверки ограничений выполняются на PostgreSQL.

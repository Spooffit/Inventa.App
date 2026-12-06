import os

from django.core.exceptions import ImproperlyConfigured
from psycopg import ProgrammingError
from psycopg.conninfo import conninfo_to_dict


def database_settings(url):
    engine = "django.db.backends.postgresql"
    if not url:
        return {
            "ENGINE": engine,
            "NAME": os.environ.get("PGDATABASE", "inventa"),
            "USER": os.environ.get("PGUSER", "inventa"),
            "PASSWORD": os.environ.get("PGPASSWORD", ""),
            "HOST": os.environ.get("PGHOST", "127.0.0.1"),
            "PORT": os.environ.get("PGPORT", "5432"),
        }

    if not url.startswith(("postgresql://", "postgres://")):
        raise ImproperlyConfigured(
            "DATABASE_URL должна быть ссылкой PostgreSQL."
        )
    try:
        options = conninfo_to_dict(url)
    except ProgrammingError:
        raise ImproperlyConfigured(
            "Некорректная строка DATABASE_URL."
        ) from None
    if not all(options.get(field) for field in ("host", "dbname", "user")):
        raise ImproperlyConfigured(
            "В DATABASE_URL укажите сервер, базу данных и пользователя."
        )

    options.setdefault("sslmode", "require")
    options.setdefault("connect_timeout", "10")
    return {
        "ENGINE": engine,
        "NAME": options.pop("dbname"),
        "USER": options.pop("user"),
        "PASSWORD": options.pop("password", ""),
        "HOST": options.pop("host"),
        "PORT": options.pop("port", ""),
        "OPTIONS": options,
        "DISABLE_SERVER_SIDE_CURSORS": True,
    }

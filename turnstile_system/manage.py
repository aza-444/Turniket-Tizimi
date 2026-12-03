#!/usr/bin/env python
"""Django boshqaruv buyruqlari."""
import os
import sys


def main():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "turnstile_project.settings")
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Django import qilib bo'lmadi. Virtual muhit faollashtirilganmi?"
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()

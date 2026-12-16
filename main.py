"""Точка входа для хостингов (Bothost, Render, VPS): запуск `python main.py`."""
import asyncio

from bot.__main__ import main

if __name__ == "__main__":
    asyncio.run(main())

"""Шаблон приватных ключей API.

Скопируйте этот файл в secrets.py и впишите свои ключи:

    cp core/secrets.example.py core/secrets.py

Где взять ключи (у обоих есть бесплатный тариф):
  • MapTiler      — https://cloud.maptiler.com/account/keys/
  • Thunderforest — https://manage.thunderforest.com/dashboard

Без ключей стили MapTiler и Thunderforest не появятся в списке.
Остальные 8 стилей карт работают без регистрации.
"""

API_KEYS = {
    "maptiler":      "",
    "thunderforest": "",
}


# Прокси по умолчанию, например socks5://login:password@host:port ("" — без него).
DEFAULT_PROXY = ""

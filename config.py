# Токен Telegram бота (получить у @BotFather)
TELEGRAM_BOT_TOKEN = "8686291358:AAHF5H7zBQBWr1NeogGtkVZa8gpfpujDRaA"

# Chat ID для отправки уведомлений (получить у @userinfobot)
CHAT_ID = "321389681"

# Ключевые слова для фильтрации закупок (названия, которые отслеживаем)
KEYWORDS = [
    "безбагетная",
    "табличка",
    "стенд", "диспенсер", "для перчаток", "оргстекло", "мебель", "бумага",
    # Добавьте свои ключевые слова
]

# Интервал проверки (в минутах)
CHECK_INTERVAL = 60

# URL API для котировочных сессий
API_URL = "https://api.zakupki.mos.ru/api/v2/auction/public/search"

# URL сайта для парсинга (если API недоступен)
WEBSITE_URL = "https://zakupki.mos.ru/purchase/list"

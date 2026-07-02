import logging
import json
import requests
import hashlib
from datetime import datetime
from typing import List, Dict, Set
from telegram import Update, Bot
from telegram.ext import Application, CommandHandler, ContextTypes
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from bs4 import BeautifulSoup

from config import (
    TELEGRAM_BOT_TOKEN, 
    CHAT_ID, 
    KEYWORDS, 
    CHECK_INTERVAL,
    API_URL,
    WEBSITE_URL
)

# Настройка логирования
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Хранилище уже отправленных закупок (чтобы не дублировать)
sent_purchases: Set[str] = set()


class MoskZakupkiMonitor:
    """Мониторинг котировочных сессий на zakupki.mos.ru"""
    
    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept": "application/json, text/html, */*",
            "Accept-Language": "ru-RU,ru;q=0.9",
        })
    
    def get_purchases_from_api(self) -> List[Dict]:
        """Получение списка закупок через API"""
        try:
            # Фильтр для активных котировочных сессий
            filter_params = {
                "typeIn": {"values": [1]},  # 1 = Котировочная сессия
                "auctionSpecificFilter": {
                    "stateIdIn": [19000002],  # Активные сессии
                    "initialDuration": [3, 6, 24]
                },
                "nameLike": {"contains": True}
            }
            
            params = {
                "page": 1,
                "perPage": 50,
                "sortField": "publishDate",
                "sortDesc": True,
                "filter": json.dumps(filter_params, ensure_ascii=False)
            }
            
            response = self.session.get(API_URL, params=params, timeout=30)
            response.raise_for_status()
            
            data = response.json()
            return data.get("items", [])
            
        except Exception as e:
            logger.error(f"Ошибка при получении данных через API: {e}")
            return []
    
    def get_purchases_from_website(self) -> List[Dict]:
        """Получение списка закупок через парсинг сайта (fallback)"""
        try:
            url = f"{WEBSITE_URL}?page=1&perPage=50&sortField=publishDate&sortDesc=true"
            
            # Добавляем фильтр для активных котировочных сессий
            filter_params = {
                "typeIn": {"values": [1]},
                "auctionSpecificFilter": {
                    "stateIdIn": [19000002],
                    "initialDuration": [3, 6, 24]
                }
            }
            
            params = {
                "filter": json.dumps(filter_params, ensure_ascii=False),
                "state": json.dumps({"currentTab": 8}, ensure_ascii=False)
            }
            
            response = self.session.get(url, params=params, timeout=30)
            response.raise_for_status()
            
            # Парсим HTML
            soup = BeautifulSoup(response.text, 'html.parser')
            purchases = []
            
            # Ищем карточки закупок (структура может меняться, нужно адаптировать)
            purchase_cards = soup.find_all('div', class_='purchase-card')
            
            for card in purchase_cards:
                try:
                    title_elem = card.find('a', class_='purchase-title')
                    if not title_elem:
                        continue
                    
                    title = title_elem.get_text(strip=True)
                    link = title_elem.get('href', '')
                    if link and not link.startswith('http'):
                        link = f"https://zakupki.mos.ru{link}"
                    
                    # Извлекаем номер закупки
                    number_elem = card.find('span', class_='purchase-number')
                    number = number_elem.get_text(strip=True) if number_elem else "N/A"
                    
                    # Извлекаем цену
                    price_elem = card.find('span', class_='purchase-price')
                    price = price_elem.get_text(strip=True) if price_elem else "N/A"
                    
                    purchases.append({
                        "id": hashlib.md5(link.encode()).hexdigest(),
                        "number": number,
                        "title": title,
                        "price": price,
                        "link": link,
                        "publishDate": datetime.now().isoformat()
                    })
                except Exception as e:
                    logger.error(f"Ошибка парсинга карточки: {e}")
                    continue
            
            return purchases
            
        except Exception as e:
            logger.error(f"Ошибка при парсинге сайта: {e}")
            return []
    
    def filter_by_keywords(self, purchases: List[Dict]) -> List[Dict]:
        """Фильтрация закупок по ключевым словам"""
        filtered = []
        for purchase in purchases:
            title = purchase.get("title", "").lower()
            for keyword in KEYWORDS:
                if keyword.lower() in title:
                    filtered.append(purchase)
                    break
        return filtered
    
    def check_new_purchases(self) -> List[Dict]:
        """Проверка новых закупок"""
        # Пытаемся получить данные через API
        purchases = self.get_purchases_from_api()
        
        # Если API не работает, используем парсинг сайта
        if not purchases:
            logger.info("API недоступен, используем парсинг сайта")
            purchases = self.get_purchases_from_website()
        
        # Фильтруем по ключевым словам
        filtered = self.filter_by_keywords(purchases)
        
        # Находим новые закупки
        new_purchases = []
        for purchase in filtered:
            purchase_id = purchase.get("id") or purchase.get("number")
            if purchase_id and purchase_id not in sent_purchases:
                new_purchases.append(purchase)
                sent_purchases.add(purchase_id)
        
        return new_purchases


async def send_notification(bot: Bot, purchases: List[Dict]):
    """Отправка уведомления в Telegram"""
    if not purchases:
        return
    
    message = "🔔 *Новые котировочные сессии!*\n\n"
    
    for purchase in purchases[:10]:  # Ограничиваем до 10 за раз
        title = purchase.get("title", "Без названия")
        number = purchase.get("number", "N/A")
        price = purchase.get("price", "N/A")
        link = purchase.get("link", "")
        
        message += f"📋 *{title}*\n"
        message += f"🔢 Номер: {number}\n"
        message += f"💰 Цена: {price}\n"
        if link:
            message += f"🔗 [Подробнее]({link})\n"
        message += "\n"
    
    try:
        await bot.send_message(
            chat_id=CHAT_ID,
            text=message,
            parse_mode='Markdown',
            disable_web_page_preview=True
        )
        logger.info(f"Отправлено уведомление о {len(purchases)} новых закупках")
    except Exception as e:
        logger.error(f"Ошибка отправки уведомления: {e}")


async def check_purchases(context: ContextTypes.DEFAULT_TYPE):
    """Периодическая проверка закупок"""
    logger.info("Запуск проверки закупок...")
    
    monitor = MoskZakupkiMonitor()
    new_purchases = monitor.check_new_purchases()
    
    if new_purchases:
        logger.info(f"Найдено {len(new_purchases)} новых закупок")
        await send_notification(context.bot, new_purchases)
    else:
        logger.info("Новых закупок не найдено")


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда /start"""
    await update.message.reply_text(
        "👋 Привет! Я бот для мониторинга котировочных сессий на zakupki.mos.ru\n\n"
        "Я проверяю новые закупки каждый час и отправляю уведомления.\n\n"
        "Команды:\n"
        "/start - Запуск бота\n"
        "/check - Проверить новые закупки сейчас\n"
        "/status - Статус бота"
    )


async def manual_check(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда /check - ручная проверка"""
    await update.message.reply_text("⏳ Проверяю новые закупки...")
    
    monitor = MoskZakupkiMonitor()
    new_purchases = monitor.check_new_purchases()
    
    if new_purchases:
        await send_notification(context.bot, new_purchases)
        await update.message.reply_text(f"✅ Найдено {len(new_purchases)} новых закупок")
    else:
        await update.message.reply_text("ℹ️ Новых закупок не найдено")


async def status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда /status - статус бота"""
    await update.message.reply_text(
        f"🤖 Статус бота:\n"
        f"📊 Отслеживается закупок: {len(sent_purchases)}\n"
        f"🔑 Ключевых слов: {len(KEYWORDS)}\n"
        f"⏱ Интервал проверки: {CHECK_INTERVAL} мин"
    )


def main():
    """Запуск бота"""
    # Создаем приложение
    application = Application.builder().token(TELEGRAM_BOT_TOKEN).build()
    
    # Регистрируем обработчики команд
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("check", manual_check))
    application.add_handler(CommandHandler("status", status))
    
    # Настраиваем планировщик
    scheduler = AsyncIOScheduler()
    scheduler.add_job(
        check_purchases,
        'interval',
        minutes=CHECK_INTERVAL,
        args=[ContextTypes.DEFAULT_TYPE(application.bot, None)]
    )
    scheduler.start()
    
    # Запускаем бота
    logger.info("Бот запущен!")
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == '__main__':
    main()
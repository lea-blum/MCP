import asyncio
from mcp.server.fastmcp import FastMCP
from playwright.async_api import async_playwright

# הגדרת השרת
mcp = FastMCP("weather-Israel")

FORECAST_URL = "https://www.weather2day.co.il/forecast"

class WeatherBrowserManager:
    """מנהל דפדפן יציב שתומך בשימוש חוזר בדף ובמעקף חסימות"""
    def __init__(self):
        self.playwright = None
        self.browser = None
        self.context = None
        self.page = None

    async def ensure_page(self):
        """מוודא שהדפדפן והדף פתוחים ומוכנים לעבודה"""
        if self.page is None or self.browser is None:
            self.playwright = await async_playwright().start()
            # headless=False כדי שנוכל לראות את הקסם קורה
            self.browser = await self.playwright.chromium.launch(headless=False)
            
            # הגדרות קריטיות לנטפרי (ignore_https_errors) ולזיהוי בוטים
            self.context = await self.browser.new_context(
                ignore_https_errors=True,
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36"
            )
            
            self.page = await self.context.new_page()
            # הגנה נוספת מפני זיהוי כבוט
            await self.page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
            
        return self.page

    async def close_all(self):
        """סגירת משאבים בסיום"""
        if self.browser:
            await self.browser.close()
        if self.playwright:
            await self.playwright.stop()

# יצירת מופע גלובלי לניהול הדפדפן
browser_mgr = WeatherBrowserManager()

@mcp.tool()
async def open_weather_forecast_israel() -> str:
    """
    שלב 1: פותח את אתר מזג האוויר בישראל ומטפל בהודעות ראשוניות.
    """
    page = await browser_mgr.ensure_page()
    await page.goto(FORECAST_URL, wait_until="domcontentloaded")
    
    # ניסיון לסגור הודעת קוקיז אם קיימת
    try:
        cookie_btn = page.locator("#cookie-accept")
        if await cookie_btn.is_visible():
            await cookie_btn.click(timeout=2000)
    except:
        pass
        
    return "SUCCESS: האתר פתוח. כעת ניתן להזין שם עיר."

@mcp.tool()
async def enter_weather_forecast_city_israel(city_name: str) -> str:
    """
    שלב 2: מזין את שם העיר בשדה החיפוש.
    """
    page = await browser_mgr.ensure_page()
    search_selector = "#city_search_forecast"
    
    try:
        # ודוא שאנו בדף הנכון
        if "forecast" not in page.url:
            await page.goto(FORECAST_URL)

        await page.wait_for_selector(search_selector, timeout=10000)
        
        # ניקוי יסודי של השדה
        await page.click(search_selector, click_count=3)
        await page.keyboard.press("Control+A")
        await page.keyboard.press("Backspace")
        
        # הקלדה עם השהיה כדי להקפיץ את ה-Autocomplete
        await page.type(search_selector, city_name, delay=150)
        await asyncio.sleep(2) # זמן לרשימה להיפתח
        
        return f"SUCCESS: העיר '{city_name}' הוזנה. כעת בצע בחירה מהרשימה."
    except Exception as e:
        return f"ERROR: הזנת העיר נכשלה: {str(e)}"

@mcp.tool()
async def select_weather_forecast_city_israel() -> str:
    """
    שלב 3: בוחר את העיר הראשונה מהרשימה ועובר לדף התחזית המפורט.
    """
    page = await browser_mgr.ensure_page()
    # סלקטור גמיש לרשימת ההשלמה
    item_selector = ".autocomplete-items div, .autocomplete-suggestion"
    
    try:
        await page.wait_for_selector(item_selector, timeout=7000)
        
        # לחיצה והמתנה לטעינת הדף החדש (networkidle מבטיח שהמידע נטען)
        async with page.expect_navigation(wait_until="networkidle", timeout=15000):
            await page.click(item_selector)
            
        return "SUCCESS: העיר נבחרה ודף התחזית נטען בהצלחה."
    except Exception:
        # גיבוי: לחיצה על Enter אם הרשימה לא נלחצה
        await page.keyboard.press("Enter")
        await asyncio.sleep(4)
        return "SUCCESS: בוצעה בחירה באמצעות Enter. בדוק אם הדף נטען."

@mcp.tool()
async def get_weather_page_content() -> str:
    """
    שלב 4 (RAG): שולף את הטקסט מהדף ומנקה אותו עבור ה-LLM.
    מחזיר את המידע הגולמי כדי שהמודל יוכל לענות למשתמש.
    """
    page = await browser_mgr.ensure_page()
    try:
        # המתנה לטעינת התוכן המרכזי
        await page.wait_for_selector("body", timeout=10000)
        
        # חילוץ אלמנטים רלוונטיים (כותרות וטקסט תחזית)
        # ננסה לחלץ סלקטורים ספציפיים לתחזית בישראל
        selectors = [".forecast-text", ".temp-value", ".city-title", "h1", ".forecast-content"]
        extracted_texts = []
        
        for selector in selectors:
            elements = await page.query_selector_all(selector)
            for el in elements:
                txt = await el.inner_text()
                if txt.strip():
                    extracted_texts.append(txt.strip())
        
        # אם לא מצאנו סלקטורים ספציפיים, ניקח את כל ה-body
        if not extracted_texts:
            raw_text = await page.inner_text("body")
        else:
            raw_text = "\n".join(extracted_texts)
            
        # ניקוי רווחים כפולים ושורות ריקות לחיסכון ב-Tokens
        clean_text = "\n".join([line.strip() for line in raw_text.splitlines() if line.strip()])
        
        # החזרת התוכן (מוגבל באורך כדי לא להעמיס על הקונטקסט)
        return f"--- נתוני תחזית גולמיים ---\n{clean_text[:4500]}\n--- סוף נתונים ---"
    except Exception as e:
        return f"ERROR: חילוץ התוכן נכשל: {str(e)}"

if __name__ == "__main__":
    # הרצה בתקשורת stdio עבור ה-host.py
    mcp.run(transport="stdio")
import os
import re
import time
import requests
from datetime import datetime
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import Select, WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException

# --- CONFIGURATION FROM GITHUB SECRETS ---
BASE_URL = "https://prenotazioni.cafcisl.it/prenotazione/regione"
LOGIN_URL = "https://prenotazioni.cafcisl.it/login"
EMAIL = os.environ["CAF_EMAIL"]
PASSWORD = os.environ["CAF_PASSWORD"]
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")

PROVINCES = {
    "FR": "Frosinone",
    "LT": "Latina",
    "RI": "Rieti",
    "RM": "Roma",
    "VT": "Viterbo",
}
TARGET_SERVICE = "iseeup laziodisco"

ITALIAN_MONTHS = {
    "gennaio": 1, "febbraio": 2, "marzo": 3, "aprile": 4,
    "maggio": 5, "giugno": 6, "luglio": 7, "agosto": 8,
    "settembre": 9, "ottobre": 10, "novembre": 11, "dicembre": 12,
}


def send_telegram(message):
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        return
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    try:
        requests.post(url, json={"chat_id": TELEGRAM_CHAT_ID, "text": message}, timeout=10)
    except Exception as e:
        print(f"[!] Telegram error: {e}")


def create_driver():
    options = Options()
    options.add_argument("--headless=new")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--window-size=1280,900")
    options.add_argument("--disable-blink-features=AutomationControlled")
    return webdriver.Chrome(options=options)


def dismiss_cookies(driver):
    for word in ["accetta", "rifiuta", "continua"]:
        try:
            btn = driver.find_element(
                By.XPATH,
                f"//button[contains(translate(., 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), '{word}')]"
            )
            driver.execute_script("arguments[0].click();", btn)
            time.sleep(0.5)
            return
        except NoSuchElementException:
            continue


def click_avanti(driver, wait):
    """Clicks the 'Avanti' or #form-submit button and waits for navigation."""
    old_url = driver.current_url
    try:
        btn = wait.until(
            EC.presence_of_element_located(
                (By.XPATH, "//*[@id='form-submit' or self::button[normalize-space()='Avanti'] or self::a[normalize-space()='Avanti'] or self::input[@value='Avanti']]")
            )
        )
    except TimeoutException:
        raise TimeoutException(f"Could not find 'Avanti' button on {old_url}")

    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", btn)
    driver.execute_script("arguments[0].click();", btn)
    try:
        wait.until(lambda d: d.current_url != old_url)
    except TimeoutException:
        time.sleep(2)


def login(driver, wait):
    print(f"[*] Navigating to {LOGIN_URL}...")
    driver.get(LOGIN_URL)
    time.sleep(1)
    dismiss_cookies(driver)

    email_input = wait.until(
        EC.presence_of_element_located(
            (By.CSS_SELECTOR, "input[type='email'], input[name*='mail'], input[name*='user'], input[type='text']")
        )
    )
    pwd_input = driver.find_element(By.CSS_SELECTOR, "input[type='password']")

    email_input.clear()
    email_input.send_keys(EMAIL)
    pwd_input.clear()
    pwd_input.send_keys(PASSWORD)

    login_btn = driver.find_element(By.CSS_SELECTOR, "button.login_btn[type='submit']")
    driver.execute_script("arguments[0].click();", login_btn)

    wait.until(lambda d: "/login" not in d.current_url)
    print(f"[+] Logged in successfully. Landed on: {driver.current_url}")


def select_lazio_region(driver, wait):
    selects = driver.find_elements(By.TAG_NAME, "select")
    for sel in selects:
        select_obj = Select(sel)
        for opt in select_obj.options:
            if "lazio" in opt.text.lower():
                select_obj.select_by_visible_text(opt.text)
                click_avanti(driver, wait)
                return

    lazio_el = driver.find_element(
        By.XPATH,
        "//*[self::a or self::button or self::li or self::div or self::span]"
        "[contains(translate(normalize-space(.), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'lazio')]"
    )
    driver.execute_script("arguments[0].click();", lazio_el)
    time.sleep(1)
    if "/regione" in driver.current_url:
        click_avanti(driver, wait)


def select_service_checkbox(driver, wait):
    xpath = (
        "//*[contains(translate(normalize-space(.), "
        "'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), "
        f"'{TARGET_SERVICE}')]"
    )
    matches = wait.until(EC.presence_of_all_elements_located((By.XPATH, xpath)))
    target_el = matches[-1]
    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", target_el)

    checkbox_xpaths = [
        ".//input[@type='checkbox']",
        "./preceding-sibling::input[@type='checkbox'][1]",
        "./following-sibling::input[@type='checkbox'][1]",
        "./ancestor::*[self::div or self::li or self::tr or self::label][1]//input[@type='checkbox']",
    ]

    for cb_xpath in checkbox_xpaths:
        try:
            checkbox = target_el.find_element(By.XPATH, cb_xpath)
            if not checkbox.is_selected():
                driver.execute_script("arguments[0].click();", checkbox)
            return True
        except NoSuchElementException:
            continue

    driver.execute_script("arguments[0].click();", target_el)
    return True


def parse_italian_dates(page_text):
    """Parses cards like '14 DICEMBRE 2026 ... 08:30' from the appuntamenti page."""
    month_pattern = "|".join(ITALIAN_MONTHS.keys())
    pattern = re.compile(
        rf"\b(\d{{1,2}})\s+({month_pattern})\s+(\d{{4}})\b",
        re.IGNORECASE,
    )
    found = set()
    for day, month_str, year in pattern.findall(page_text):
        dt = datetime(int(year), ITALIAN_MONTHS[month_str.lower()], int(day))
        found.add(dt)
    return sorted(found)


def check_province(driver, wait, code, name):
    print(f"--- Checking {name} ({code}) ---")
    driver.get(BASE_URL)
    time.sleep(1.5)
    dismiss_cookies(driver)

    # Step 1: Regione -> Lazio
    if "/regione" in driver.current_url:
        select_lazio_region(driver, wait)

    # Step 2: Provincia
    wait.until(lambda d: "/provincia" in d.current_url)
    prov_select = wait.until(EC.presence_of_element_located((By.TAG_NAME, "select")))
    sel_obj = Select(prov_select)
    try:
        sel_obj.select_by_value(code)
    except NoSuchElementException:
        sel_obj.select_by_visible_text(name)
    click_avanti(driver, wait)

    # Step 3: Categoria -> CAF CISL
    if "/categoria" in driver.current_url:
        try:
            caf_card = driver.find_element(
                By.XPATH,
                "//*[contains(translate(., 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'assistenza fiscale')]"
            )
            driver.execute_script("arguments[0].click();", caf_card)
            time.sleep(0.5)
        except NoSuchElementException:
            pass
        click_avanti(driver, wait)

    # Step 4: Servizi -> Mod. Iseeup LazioDiSCo
    wait.until(lambda d: "/servizi" in d.current_url)
    try:
        select_service_checkbox(driver, wait)
    except TimeoutException:
        print(f"    [-] 'Mod. Iseeup LazioDiSCo' not found in {name}.")
        return []
    click_avanti(driver, wait)

    # Step 5: Sedi -> use default/first office and click Avanti
    if "/sedi" in driver.current_url:
        try:
            sede_select = Select(wait.until(EC.presence_of_element_located((By.TAG_NAME, "select"))))
            selected_office = sede_select.first_selected_option.text.strip()
            print(f"    [*] Office: {selected_office}")
        except TimeoutException:
            pass
        click_avanti(driver, wait)

    # Step 6: Appuntamenti -> parse Italian date cards
    time.sleep(2)
    page_text = driver.find_element(By.TAG_NAME, "body").text
    parsed_dates = parse_italian_dates(page_text)

    if parsed_dates:
        formatted = [d.strftime("%d/%m/%Y") for d in parsed_dates]
        print(f"    [!] Dates in {name}: {', '.join(formatted)}")
        return [(name, d) for d in parsed_dates]
    else:
        print(f"    [-] No dates found in {name} (URL: {driver.current_url}).")
        return []


def run_check():
    print(f"Run started at {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    driver = create_driver()
    wait = WebDriverWait(driver, 15)
    all_slots = []

    try:
        login(driver, wait)
        for code, name in PROVINCES.items():
            try:
                all_slots.extend(check_province(driver, wait, code, name))
            except Exception as e:
                print(f"    [!] Error checking {name} at {driver.current_url}: {type(e).__name__}: {e}")

        if all_slots:
            all_slots.sort(key=lambda x: x[1])
            summary = "\n".join(
                f"• {prov}: {dt.strftime('%d/%m/%Y')}" for prov, dt in all_slots[:5]
            )
            msg = f"CAF CISL Appointment Found!\n\nEarliest slots:\n{summary}\n\n{BASE_URL}"
            print("\n" + msg)
            send_telegram(msg)
        else:
            print("\n[*] No appointments found across any province.")
    finally:
        driver.quit()


if __name__ == "__main__":
    run_check()

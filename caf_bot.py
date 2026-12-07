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
SEDI_URL = "https://prenotazioni.cafcisl.it/prenotazione/sedi"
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
    """Clicks 'Avanti', #form-submit, or any submit button and waits for navigation."""
    old_url = driver.current_url
    xpath = (
        "//*[@id='form-submit' "
        "or @type='submit' "
        "or self::button[contains(translate(normalize-space(.), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'avanti')] "
        "or self::a[contains(translate(normalize-space(.), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'avanti')]]"
    )
    try:
        btns = wait.until(EC.presence_of_all_elements_located((By.XPATH, xpath)))
        btn = btns[-1]
    except TimeoutException:
        raise TimeoutException(f"Could not find 'Avanti'/submit button on {old_url}")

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
    old_url = driver.current_url

    for sel in driver.find_elements(By.TAG_NAME, "select"):
        select_obj = Select(sel)
        for opt in select_obj.options:
            if "lazio" in opt.text.lower():
                select_obj.select_by_visible_text(opt.text)
                time.sleep(0.5)
                if driver.current_url == old_url:
                    try:
                        click_avanti(driver, wait)
                    except TimeoutException:
                        sel.submit()
                        time.sleep(2)
                return

    exact_xpaths = [
        "//a[translate(normalize-space(.), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz')='lazio']",
        "//button[translate(normalize-space(.), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz')='lazio']",
        "//*[translate(normalize-space(.), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz')='lazio']",
        "//*[@title='Lazio' or @data-regione='Lazio' or @data-name='Lazio']",
    ]
    for xp in exact_xpaths:
        matches = driver.find_elements(By.XPATH, xp)
        if matches:
            el = matches[-1]
            driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", el)
            driver.execute_script("arguments[0].click();", el)
            time.sleep(2)
            if driver.current_url == old_url:
                try:
                    click_avanti(driver, wait)
                except TimeoutException:
                    pass
            return

    buttons = [b.text.strip() for b in driver.find_elements(By.TAG_NAME, "button") if b.text.strip()]
    links = [a.text.strip() for a in driver.find_elements(By.TAG_NAME, "a") if a.text.strip()]
    selects = [s.get_attribute("id") or s.get_attribute("name") for s in driver.find_elements(By.TAG_NAME, "select")]
    raise RuntimeError(f"Could not select Lazio on {old_url}. Selects={selects}, Buttons={buttons[:10]}, Links={links[:15]}")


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

    # Step 5: Sedi -> collect ALL offices in this province
    wait.until(lambda d: "/sedi" in d.current_url)
    sede_el = wait.until(EC.presence_of_element_located((By.TAG_NAME, "select")))
    sede_select = Select(sede_el)
    offices = [
        (opt.get_attribute("value"), opt.text.strip())
        for opt in sede_select.options
        if opt.get_attribute("value") and opt.text.strip()
    ]
    print(f"    [*] Found {len(offices)} office(s) in {name}.")

    province_slots = []

    # Step 6: Loop through every office and check appointments
    for idx, (office_val, office_name) in enumerate(offices):
        if idx > 0:
            driver.get(SEDI_URL)
            wait.until(lambda d: "/sedi" in d.current_url)

        sede_el = wait.until(EC.presence_of_element_located((By.TAG_NAME, "select")))
        Select(sede_el).select_by_value(office_val)
        click_avanti(driver, wait)

        time.sleep(1.5)
        page_text = driver.find_element(By.TAG_NAME, "body").text
        parsed_dates = parse_italian_dates(page_text)

        if parsed_dates:
            formatted = [d.strftime("%d/%m/%Y") for d in parsed_dates]
            print(f"    [!] {office_name}: {', '.join(formatted)}")
            for d in parsed_dates:
                province_slots.append((f"{name} - {office_name}", d))
        else:
            print(f"    [-] {office_name}: No dates.")

    return province_slots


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
                f"• {loc}: {dt.strftime('%d/%m/%Y')}" for loc, dt in all_slots[:10]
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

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


def wait_and_click_submit(driver, wait):
    submit_btn = wait.until(EC.presence_of_element_located((By.ID, "form-submit")))
    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", submit_btn)
    driver.execute_script("arguments[0].click();", submit_btn)
    try:
        wait.until(EC.staleness_of(submit_btn))
    except TimeoutException:
        time.sleep(2)


def login(driver, wait):
    print(f"[*] Navigating directly to {LOGIN_URL}...")
    driver.get(LOGIN_URL)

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


def check_province(driver, wait, code, name):
    print(f"--- Checking {name} ({code}) ---")
    driver.get(BASE_URL)
    time.sleep(2)
    print(f"    [DEBUG] Current URL: {driver.current_url}")
    print(f"    [DEBUG] Page Title: {driver.title}")

    try:
        dropdown_el = wait.until(EC.presence_of_element_located((By.ID, "lista-province")))
    except TimeoutException:
        body_preview = driver.find_element(By.TAG_NAME, "body").text[:300].replace("\n", " | ")
        print(f"    [!] Timeout waiting for #lista-province. Page text: {body_preview}")
        return []

    Select(dropdown_el).select_by_value(code)
    print(f"    [DEBUG] Selected {name}, clicking first submit...")
    wait_and_click_submit(driver, wait)
    print(f"    [DEBUG] After 1st submit URL: {driver.current_url}")

    wait_and_click_submit(driver, wait)
    print(f"    [DEBUG] After 2nd submit URL: {driver.current_url}")

    try:
        select_service_checkbox(driver, wait)
    except TimeoutException:
        print(f"    [-] 'Iseeup LazioDiSCo' not found in {name}.")
        return []

    try:
        wait_and_click_submit(driver, wait)
    except TimeoutException:
        pass

    time.sleep(2)
    page_text = driver.find_element(By.TAG_NAME, "body").text
    found_dates = re.findall(r"\b\d{2}/\d{2}/\d{4}\b", page_text)

    if found_dates:
        parsed_dates = sorted({datetime.strptime(d, "%d/%m/%Y") for d in found_dates})
        formatted = [d.strftime("%d/%m/%Y") for d in parsed_dates]
        print(f"    [!] Dates in {name}: {', '.join(formatted)}")
        return [(name, d) for d in parsed_dates]
    else:
        print(f"    [-] No dates in {name}.")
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

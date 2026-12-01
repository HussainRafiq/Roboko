"""Selenium implementation of `Page` (Chrome)."""

from __future__ import annotations

import time

from selenium import webdriver
from selenium.common.exceptions import (
    ElementClickInterceptedException,
    NoSuchElementException,
    WebDriverException,
)
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import Select

from .base import Page, StepError

SNAPSHOT_JS = """
const MAX = arguments[0];
const sel = 'a,button,input,select,textarea,summary,[role=button],[role=link],[role=checkbox],'
  + '[role=tab],[role=menuitem],[onclick],[contenteditable=true]';
const visible = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
  return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
document.querySelectorAll('[data-tp-idx]').forEach(e => e.removeAttribute('data-tp-idx'));
const out = []; let i = 0;
for (const e of document.querySelectorAll(sel)) {
  if (i >= MAX) break; if (!visible(e)) continue;
  e.setAttribute('data-tp-idx', i);
  const type = (e.getAttribute('type') || '').toLowerCase();
  out.push({ i, tag: e.tagName.toLowerCase(), type,
    text: (e.innerText || (type === 'password' ? '' : e.value) || '').trim().replace(/\\s+/g, ' ').slice(0, 80),
    name: e.getAttribute('name') || '', id: e.id || '', placeholder: e.getAttribute('placeholder') || '',
    aria: e.getAttribute('aria-label') || '', testid: e.getAttribute('data-testid') || '',
    href: e.tagName === 'A' ? (e.getAttribute('href') || '') : '', disabled: !!e.disabled });
  i++;
}
return { url: location.href, title: document.title, elements: out,
         text: (document.body.innerText || '').slice(0, 1500) };
"""

KEYS = {"ENTER": Keys.ENTER, "TAB": Keys.TAB, "ESCAPE": Keys.ESCAPE, "ESC": Keys.ESCAPE}


def make_chrome(headless: bool = True, window: str = "1366,900") -> webdriver.Chrome:
    opts = webdriver.ChromeOptions()
    if headless:
        opts.add_argument("--headless=new")
    for arg in ("--no-sandbox", "--disable-dev-shm-usage", f"--window-size={window}"):
        opts.add_argument(arg)
    return webdriver.Chrome(options=opts)  # Selenium Manager fetches the driver


class SeleniumPage(Page):
    def __init__(self, driver, *, timeout: float = 10, settle: float = 0.4, max_elements: int = 80):
        self.driver, self.timeout, self.settle, self.max_elements = driver, timeout, settle, max_elements

    def _find(self, target: dict):
        locs = []
        if target.get("idx") is not None:
            locs.append({"by": "css", "value": f'[data-tp-idx="{target["idx"]}"]'})
        locs += target.get("locators", [])
        deadline = time.time() + self.timeout
        while True:
            for loc in locs:
                by = By.XPATH if loc["by"] == "xpath" else By.CSS_SELECTOR
                try:
                    for el in self.driver.find_elements(by, loc["value"]):
                        if el.is_displayed():
                            return el
                except WebDriverException:
                    continue
            if time.time() > deadline:
                raise StepError(f"Element not found with any locator: {locs}")
            time.sleep(0.25)

    def reset(self):
        self.driver.delete_all_cookies()
        self.driver.get("about:blank")

    def goto(self, url):
        self.driver.get(url)
        time.sleep(self.settle)

    def snapshot(self):
        return self.driver.execute_script(SNAPSHOT_JS, self.max_elements)

    def click(self, target):
        el = self._find(target)
        self.driver.execute_script("arguments[0].scrollIntoView({block:'center'})", el)
        try:
            el.click()
        except ElementClickInterceptedException:
            self.driver.execute_script("arguments[0].click()", el)
        time.sleep(self.settle)

    def type_text(self, target, text):
        el = self._find(target)
        try:
            el.clear()
        except WebDriverException:
            pass
        el.send_keys(Keys.CONTROL, "a", Keys.BACKSPACE)
        el.send_keys(text)

    def select(self, target, option):
        sel = Select(self._find(target))
        try:
            sel.select_by_visible_text(option)
        except NoSuchElementException:
            sel.select_by_value(option)

    def press(self, key):
        self.driver.switch_to.active_element.send_keys(KEYS.get(key.upper(), key))
        time.sleep(self.settle)

    def visible_text(self):
        return self.driver.find_element(By.TAG_NAME, "body").text

    def current_url(self):
        return self.driver.current_url

    def screenshot(self, path):
        self.driver.save_screenshot(path)

    def close(self):
        self.driver.quit()

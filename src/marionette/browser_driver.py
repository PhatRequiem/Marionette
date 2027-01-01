"""One isolated public page per invocation, using the optional Selenium environment."""
import json
import os
from pathlib import Path
import sys

from selenium import webdriver
from selenium.common.exceptions import WebDriverException
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.support.ui import WebDriverWait

if not __package__:
    import _checkout

from marionette.browser_network import public_proxy, valid_url

# Only this fixed script runs through Selenium. The model supplies no code or selectors.
EXTRACT = """
const root = document.querySelector('main, [role=main]') || document.querySelector('article') || document.body;
const search = location.hostname === 'www.bing.com' && location.pathname === '/search';
const anchors = search ? document.querySelectorAll('#b_results .b_algo h2 a[href]') : root.querySelectorAll('a[href]');
const links = [];
const seen = new Set();
for (const a of anchors) {
    const label = (a.innerText || a.getAttribute('aria-label') || '').trim();
    if (a.protocol !== 'https:' || !label || seen.has(a.href) || a.href.length > 1500) continue;
    seen.add(a.href);
    links.push([label.slice(0,160), a.href]);
    if (links.length >= 100) break;
}
return {url:location.href, title:document.title.slice(0,180),
        text:(root?.innerText || '').slice(0,60000), links};
"""


def options(directory, proxy, visible):
    opts = webdriver.ChromeOptions()
    opts.binary_location = '/usr/lib/chromium/chromium'
    opts.page_load_strategy = 'eager'
    if not visible:
        opts.add_argument('--headless=new')
    for flag in (
        '--user-data-dir=' + str(directory / 'profile'), '--incognito', '--remote-debugging-pipe',
        '--proxy-server=' + proxy, '--proxy-bypass-list=<-loopback>',
        '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1', '--disable-quic',
        '--force-webrtc-ip-handling-policy=disable_non_proxied_udp',
        '--disable-background-networking', '--disable-sync', '--disable-extensions',
        '--disable-default-apps', '--no-first-run', '--no-default-browser-check',
        '--password-store=basic', '--window-size=1280,900', '--disable-gpu',
    ):
        opts.add_argument(flag)
    opts.add_experimental_option('excludeSwitches', ['disable-popup-blocking'])
    opts.add_experimental_option('prefs', {
        'credentials_enable_service': False, 'profile.password_manager_enabled': False,
        'autofill.profile_enabled': False, 'autofill.credit_card_enabled': False,
        'profile.default_content_setting_values.notifications': 2,
        'profile.default_content_setting_values.geolocation': 2,
        'profile.default_content_setting_values.media_stream_mic': 2,
        'profile.default_content_setting_values.media_stream_camera': 2,
    })
    return opts


def visit(url, visible):
    if not valid_url(url):
        raise ValueError
    with public_proxy() as proxy:
        service = Service(executable_path='/usr/bin/chromedriver')
        with webdriver.Chrome(service=service, options=options(Path.cwd(), proxy, visible)) as driver:
            driver.set_page_load_timeout(15)
            driver.set_script_timeout(5)
            driver.execute_cdp_cmd('Browser.setDownloadBehavior', {'behavior': 'deny'})
            driver.execute_cdp_cmd('Network.enable', {})
            driver.execute_cdp_cmd('Network.setBlockedURLs', {'urls': ['file:*', 'ftp:*', 'http:*']})
            driver.get(url)

            def readable(browser):
                page = browser.execute_script(EXTRACT)
                if not valid_url(page['url']):
                    raise ValueError
                if '/search?' in url and url.startswith('https://www.bing.com/') and not page['links']:
                    return False
                return page if page['text'].strip() else False

            return WebDriverWait(driver, 7).until(readable)


if __name__ == '__main__':
    try:
        result = visit(json.load(sys.stdin)['url'], os.environ.get('MARIONETTE_BROWSER') == 'visible')
    except (WebDriverException, OSError, ValueError, KeyError, TypeError) as exc:
        result = {'error': type(exc).__name__}
    print(json.dumps(result))

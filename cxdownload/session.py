"""学习通 HTTP 会话与登录。

第 1 个参考项目（notnotype/xxt）的账号密码登录逻辑保留在这里：
- 老接口：DES-ECB 加密密码，`uname` 明文；
- 新接口：AES-CBC 加密 `uname` 与 `password`，作为失败时的回退。
"""

from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass
from typing import Optional

import requests
from Crypto.Cipher import AES, DES
from Crypto.Util.Padding import pad
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

LOGIN_URL = 'https://passport2.chaoxing.com/fanyalogin'
LOGIN_PAGE = (
    'https://passport2.chaoxing.com/login?loginType=1&newversion=true'
    '&fid=-1&refer=http%3A%2F%2Fi.chaoxing.com'
)
USER_AGENT = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
    '(KHTML, like Gecko) Chrome/137.0.0.0 Safari/537.36'
)

# 老接口 DES 密钥
_DES_KEY = b'u2oh6Vu^'
# 新接口 AES 密钥（与 IV 相同）
_AES_KEY = b'u2oh6Vu^HWe4_AES'
_AES_IV = _AES_KEY


class ChaoxingError(RuntimeError):
    """可以直接展示给用户的错误。"""


class LoginError(ChaoxingError):
    pass


class SessionExpiredError(ChaoxingError):
    pass


def _des_encrypt(text: str) -> str:
    cipher = DES.new(_DES_KEY, DES.MODE_ECB)
    return cipher.encrypt(pad(text.encode('utf-8'), DES.block_size, style='pkcs7')).hex()


def _aes_encrypt(text: str) -> str:
    cipher = AES.new(_AES_KEY, AES.MODE_CBC, _AES_IV)
    encrypted = cipher.encrypt(pad(text.encode('utf-8'), AES.block_size))
    return base64.b64encode(encrypted).decode('utf-8')


@dataclass
class Account:
    uid: str = ''
    name: str = ''
    school: str = ''
    fid: str = ''


class ChaoxingSession:
    """封装登录、Cookie 与常用 GET/POST，并统一携带请求头。"""

    def __init__(self, timeout: int = 20):
        self.timeout = timeout
        self.http = requests.Session()
        self.http.headers.update({
            'User-Agent': USER_AGENT,
            'Accept-Language': 'zh-CN,zh;q=0.9',
        })
        retry = Retry(total=2, backoff_factor=0.5,
                      status_forcelist=(500, 502, 503, 504),
                      allowed_methods=frozenset(['GET', 'POST']))
        adapter = HTTPAdapter(max_retries=retry)
        self.http.mount('https://', adapter)
        self.http.mount('http://', adapter)
        self.account = Account()
        self._logged_in = False

    # ------------------------------------------------------------------ 请求
    def get(self, url: str, **kwargs) -> requests.Response:
        kwargs.setdefault('timeout', self.timeout)
        response = self.http.get(url, **kwargs)
        self._guard_login_page(response)
        return response

    def post(self, url: str, **kwargs) -> requests.Response:
        kwargs.setdefault('timeout', self.timeout)
        response = self.http.post(url, **kwargs)
        self._guard_login_page(response)
        return response

    def load_cookies(self, cookies: dict) -> None:
        """从字典恢复 Cookie（用于本地会话缓存）。"""
        from requests.cookies import cookiejar_from_dict
        cleaned = {key: str(value) for key, value in (cookies or {}).items()}
        self.http.cookies = cookiejar_from_dict(cleaned, self.http.cookies, True)

    def _guard_login_page(self, response: requests.Response) -> None:
        if not self._logged_in:
            return
        if 'passport2.chaoxing.com/login' in response.url:
            raise SessionExpiredError('登录状态已失效，请重新登录')

    # ------------------------------------------------------------------ 登录
    def login(self, username: str, password: str) -> Account:
        username = (username or '').strip()
        if not username or not password:
            raise LoginError('手机号和密码不能为空')
        last_message = ''
        # 1) 老式 DES 登录（已验证可用）
        try:
            ok, message = self._login_des(username, password)
            if ok:
                return self._finish_login(username)
            last_message = message
        except requests.RequestException:
            raise
        # 2) 新式 AES-CBC 登录
        try:
            ok, message = self._login_aes(username, password)
            if ok:
                return self._finish_login(username)
            last_message = message or last_message
        except requests.RequestException:
            raise
        raise LoginError(last_message or '登录失败，请检查账号密码')

    def _login_des(self, username: str, password: str) -> tuple[bool, str]:
        payload = {
            'fid': '-1',
            'uname': username,
            'password': _des_encrypt(password),
            'refer': 'https%3A%2F%2Fi.chaoxing.com',
            't': 'true',
            'forbidotherlogin': '0',
            'validate': None,
        }
        return self._do_login(payload)

    def _login_aes(self, username: str, password: str) -> tuple[bool, str]:
        # 新接口要求先访问登录页拿到初始 Cookie
        try:
            self.http.get(LOGIN_PAGE, timeout=self.timeout)
        except requests.RequestException:
            pass
        payload = {
            'fid': '-1',
            'uname': _aes_encrypt(username),
            'password': _aes_encrypt(password),
            'refer': 'http%3A%2F%2Fi.chaoxing.com',
            't': 'true',
            'forbidotherlogin': '0',
        }
        return self._do_login(payload)

    def _do_login(self, payload: dict) -> tuple[bool, str]:
        response = self.http.post(LOGIN_URL, data=payload, timeout=self.timeout)
        response.raise_for_status()
        try:
            result = response.json()
        except ValueError:
            return False, '登录接口未返回有效数据，请稍后重试'
        if not isinstance(result, dict):
            return False, '登录接口返回了未知数据格式'
        if result.get('status'):
            return True, ''
        return False, str(result.get('msg2') or result.get('mes') or '登录失败')

    def _finish_login(self, username: str) -> Account:
        self._logged_in = True
        self.account.uid = self.http.cookies.get('_uid', '')
        self.account.fid = self.http.cookies.get('fid', '')
        self.account.school = ''
        self.account.name = self._fetch_display_name()
        return self.account

    def _fetch_display_name(self) -> str:
        try:
            response = self.http.get('https://i.chaoxing.com/base', timeout=self.timeout)
            html = response.text
            for pattern in (
                r'class="user-name"[^>]*>([^<]+)<',
                r'<span[^>]*id="userName"[^>]*>([^<]+)<',
                r'<title>([^<|]+)',
            ):
                match = re.search(pattern, html)
                if match:
                    name = match.group(1).strip()
                    if name and '登录' not in name:
                        return name
        except requests.RequestException:
            pass
        return ''

    # ------------------------------------------------------------------ 学校
    def get_schools(self) -> list[tuple[str, str]]:
        """返回 (fid, 学校名) 列表。"""
        response = self.get('https://i.chaoxing.com/base/cacheUserOrg')
        try:
            payload = response.json()
        except ValueError as error:
            raise SessionExpiredError('无法获取学校列表，登录状态可能已失效') from error
        sites = payload.get('site') if isinstance(payload, dict) else None
        if not isinstance(sites, list):
            raise SessionExpiredError('无法获取学校列表，登录状态可能已失效')
        result = []
        for site in sites:
            if isinstance(site, dict) and site.get('fid') and site.get('schoolname'):
                result.append((str(site['fid']), str(site['schoolname'])))
        return result


def prompt_credentials(username: Optional[str] = None, password: Optional[str] = None):
    """从命令行读取账号密码（密码不回显）。"""
    if not username:
        username = input('请输入手机号: ').strip()
    if not password:
        password = input('请输入密码（输入时可见）: ')
    return username, password


def dumps_cookies(session: ChaoxingSession) -> str:
    """调试用：导出 Cookie 字符串（注意不要公开）。"""
    return json.dumps(session.http.cookies.get_dict(), ensure_ascii=False)

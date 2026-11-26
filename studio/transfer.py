"""Editable LAN client. Every connection verifies a SHA-256 certificate pin
before sending credentials. This module never starts a listener on import.
"""
from dataclasses import dataclass
import hashlib
import hmac
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import ssl
import threading
from urllib.parse import parse_qs, quote, urlsplit
from uuid import uuid4

MAX_FILE_BYTES = 512 * 1024 * 1024
MAX_JSON_BYTES = 2 * 1024 * 1024
CHUNK = 256 * 1024


class TransferError(ValueError):
    pass


class TransferCancelled(TransferError):
    pass


def private_address(value):
    try:
        address = ipaddress.ip_address(value)
    except ValueError as exc:
        raise TransferError('请填写本机或同一局域网的 IP 地址，不使用域名。') from exc
    if address.is_unspecified or address.is_multicast or not (address.is_private or address.is_loopback):
        raise TransferError('只允许本机与局域网地址，不能使用公网或通配地址。')
    return str(address)


def normalize_pin(value):
    pin = re.sub(r'[:\s]', '', value).lower()
    if not re.fullmatch(r'[0-9a-f]{64}', pin):
        raise TransferError('请填写接收方显示的完整 SHA-256 证书指纹。')
    return pin


def safe_filename(value):
    if (not isinstance(value, str) or not value or value in ('.', '..')
            or value != value.strip() or value.endswith('.')
            or re.search(r'[<>:"/\\|?*\x00-\x1f\x7f]', value)
            or len(value.encode('utf-8')) > 240):
        raise TransferError('对方返回了不安全的文件名。')
    stem = value.split('.')[0].upper()
    if stem in {'CON', 'PRN', 'AUX', 'NUL'} or re.fullmatch(r'(COM|LPT)[1-9]', stem):
        raise TransferError('文件名与系统设备名冲突。')
    return value


@dataclass(frozen=True)
class Peer:
    host: str
    port: int
    token: str
    pin: str

    @classmethod
    def parse(cls, url, fingerprint):
        try:
            parsed = urlsplit(url.strip())
            if (parsed.scheme != 'https' or parsed.username is not None or parsed.password is not None
                    or parsed.path not in ('', '/') or parsed.query):
                raise TransferError('请使用接收方给出的完整 HTTPS 连接地址。')
            host = private_address(parsed.hostname or '')
            port = parsed.port or 443
            fragment = parse_qs(parsed.fragment, strict_parsing=True)
            tokens = fragment.get('t', [])
            if len(tokens) != 1 or set(fragment) != {'t'} or not re.fullmatch(r'[A-Za-z0-9_-]{16,256}', tokens[0]):
                raise TransferError('连接地址缺少有效的会话令牌。')
        except (ValueError, TypeError) as exc:
            if isinstance(exc, TransferError):
                raise
            raise TransferError('连接地址格式不正确。') from exc
        return cls(host, port, tokens[0], normalize_pin(fingerprint))


class TransferClient:
    def __init__(self, peer, *, timeout=10, max_file_bytes=MAX_FILE_BYTES):
        self.peer = peer
        self.timeout = timeout
        self.max_file_bytes = max_file_bytes
        self.cancel_event = threading.Event()
        self._connection_lock = threading.Lock()
        self._active_connection = None

    def cancel(self):
        self.cancel_event.set()
        with self._connection_lock:
            connection = self._active_connection
        if connection is not None:
            sock = getattr(connection, 'sock', None)
            if sock is not None:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            connection.close()

    def _release(self, connection):
        with self._connection_lock:
            if self._active_connection is connection:
                self._active_connection = None
        connection.close()

    def _check_cancel(self):
        if self.cancel_event.is_set():
            raise TransferCancelled('传输已取消；原文件未改变，未完成下载保留为 .part。')

    def _connect(self):
        self._check_cancel()
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        # Self-signed ephemeral certificates use an out-of-band SHA-256 pin.
        # Do NOT send any HTTP headers or credentials before checking that pin.
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        connection = http.client.HTTPSConnection(self.peer.host, self.peer.port,
                                                  timeout=self.timeout, context=context)
        with self._connection_lock:
            if self._active_connection is not None:
                raise TransferError('请等待当前传输结束后再操作。')
            self._active_connection = connection
        try:
            self._check_cancel()
            connection.connect()
            self._check_cancel()
            actual = hashlib.sha256(connection.sock.getpeercert(binary_form=True)).hexdigest()
            if not hmac.compare_digest(actual, self.peer.pin):
                raise TransferError('证书指纹不匹配，未发送配对码、令牌或文件。请向接收方重新核对。')
            return connection
        except Exception:
            self._release(connection)
            raise

    def _headers(self):
        return {'X-Session-Token': self.peer.token}

    @staticmethod
    def _json_response(response):
        data = response.read(MAX_JSON_BYTES + 1)
        if len(data) > MAX_JSON_BYTES:
            raise TransferError('对方响应超过允许大小。')
        try:
            result = json.loads(data)
        except (ValueError, UnicodeError) as exc:
            raise TransferError('对方返回了无效响应。') from exc
        if not isinstance(result, dict):
            raise TransferError('对方返回了无效响应。')
        if not 200 <= response.status < 300:
            detail = str(result.get('error') or result.get('message') or '')[:300]
            raise TransferError(f'对方拒绝请求（HTTP {response.status}）：{detail}')
        return result

    def _json_request(self, method, route, body=None):
        connection = self._connect()
        try:
            headers = self._headers()
            if body is not None:
                body = json.dumps(body).encode('utf-8')
                headers['Content-Type'] = 'application/json'
            self._check_cancel()
            connection.request(method, route, body=body, headers=headers)
            result = self._json_response(connection.getresponse())
            self._check_cancel()
            return result
        finally:
            self._release(connection)

    def pair(self, code):
        if not isinstance(code, str) or not code.strip() or len(code) > 64:
            raise TransferError('请填写接收方显示的配对码。')
        result = self._json_request('POST', '/pair', {'code': code.strip()})
        if result.get('paired') is not True:
            raise TransferError('对方未确认配对。')
        return result

    def list_files(self):
        result = self._json_request('GET', '/api/files')
        files = result.get('files')
        if not isinstance(files, list) or len(files) > 10000:
            raise TransferError('对方的文件列表无效。')
        clean = []
        identifiers = set()
        for item in files:
            if (not isinstance(item, dict) or not isinstance(item.get('id'), str)
                    or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', item['id'])
                    or type(item.get('size')) is not int or not 0 <= item['size'] <= self.max_file_bytes):
                raise TransferError('对方文件条目无效或超过单文件限制。')
            if item['id'] in identifiers:
                raise TransferError('对方文件标识重复，请重新分享。')
            identifiers.add(item['id'])
            clean.append({'id': item['id'], 'name': safe_filename(item.get('name')), 'size': item['size']})
        return clean

    def upload(self, path, progress=None):
        source = Path(path)
        if not source.is_file():
            raise TransferError('请选择一个存在的普通文件。')
        name = safe_filename(source.name)
        with source.open('rb') as stream:
            size = os.fstat(stream.fileno()).st_size
            if size > self.max_file_bytes:
                raise TransferError('文件超过 512 MiB 限制。')
            connection = self._connect()
            try:
                headers = dict(self._headers(), **{'Content-Length': str(size),
                               'Content-Type': 'application/octet-stream', 'X-File-Name': quote(name, safe='')})
                connection.putrequest('POST', '/upload')
                for key, value in headers.items():
                    connection.putheader(key, value)
                connection.endheaders()
                sent = 0
                while sent < size:
                    self._check_cancel()
                    block = stream.read(min(CHUNK, size - sent))
                    if not block:
                        raise TransferError('文件在传输时发生变化，请重新发送。')
                    connection.send(block)
                    sent += len(block)
                    if progress:
                        progress(sent, size)
                if stream.read(1):
                    raise TransferError('文件在传输时发生变化，请重新发送。')
                result = self._json_response(connection.getresponse())
                self._check_cancel()
                if result.get('size') != size:
                    raise TransferError('对方确认的文件大小不一致。')
                return result
            finally:
                self._release(connection)

    def download(self, item, directory, progress=None):
        name = safe_filename(item.get('name'))
        opaque_id = item.get('id', '')
        expected = item.get('size')
        if not isinstance(opaque_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', opaque_id):
            raise TransferError('无效的远端文件标识。')
        if type(expected) is not int or not 0 <= expected <= self.max_file_bytes:
            raise TransferError('远端文件大小无效或超出限制。')
        folder = Path(directory).resolve()
        folder.mkdir(parents=True, exist_ok=True)
        temporary = folder / ('.zhujian-' + uuid4().hex + '.part')
        connection = self._connect()
        try:
            connection.request('GET', '/download/' + opaque_id, headers=self._headers())
            response = connection.getresponse()
            if response.status != 200:
                self._json_response(response)
                raise TransferError('对方未返回可下载文件。')
            if response.getheader('Content-Length') != str(expected):
                raise TransferError('文件大小已改变，请刷新文件列表。')
            if response.getheader('Transfer-Encoding'):
                raise TransferError('下载不接受不确定长度的响应。')
            received = 0
            with temporary.open('xb') as stream:
                while received < expected:
                    self._check_cancel()
                    block = response.read(min(CHUNK, expected-received))
                    if not block:
                        raise TransferError('连接中断，未完成文件保留为 .part。')
                    received += len(block)
                    stream.write(block)
                    if progress:
                        progress(received, expected)
                stream.flush()
                os.fsync(stream.fileno())
            self._check_cancel()
            # Windows rename is atomic and refuses an existing destination.
            if os.name != 'nt':
                raise TransferError('此桌面版仅支持 Windows 文件发布语义。')
            for number in range(1, 10001):
                target = folder / (name if number == 1 else f'{Path(name).stem} ({number}){Path(name).suffix}')
                try:
                    os.rename(temporary, target)
                    return target
                except FileExistsError:
                    continue
            raise TransferError('同名文件过多，请选择其他接收目录。')
        finally:
            self._release(connection)


def available_addresses():
    """Local interface candidates; no connection or service is started."""
    result = ['127.0.0.1']
    try:
        addresses = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
        for item in addresses:
            try:
                value = private_address(item[4][0])
            except TransferError:
                continue
            if value not in result:
                result.append(value)
    except OSError:
        pass
    return result


def create_receiver(inbox, session_root):
    from lan_transfer import LanTransferServer
    from studio.capabilities import install
    install()
    class Receiver(LanTransferServer):
        def _cleanup_tracked_locked(self):
            # Project policy prohibits bulk deletion. Session files are retained
            # in the app data directory; session tokens still expire normally.
            pass
    return Receiver(inbox, session_root=session_root)

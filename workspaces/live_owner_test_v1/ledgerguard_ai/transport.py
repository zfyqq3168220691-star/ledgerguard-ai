"""Adapted from the audited Stage 4 transport, independent of its Agent protocol."""
import http.client
import ipaddress
import json
import socket
import ssl
import threading
import time
from .contracts import AIError

HOST = 'api.deepseek.com'
PATH = '/chat/completions'
MAX_RESPONSE = 131072
_dns = threading.BoundedSemaphore(1)

def public_addresses(found):
    addresses = list(dict.fromkeys(x[4][0] for x in found))
    if not addresses or any(not ipaddress.ip_address(x).is_global or ipaddress.ip_address(x).is_multicast for x in addresses):
        raise AIError('DESTINATION_BLOCKED')
    return addresses

class OfficialTransport:
    def send(self, key, payload, timeout):
        return self._request(key,'POST',PATH,json.dumps(payload,ensure_ascii=False).encode('utf8'),timeout)

    def balance(self,key,timeout=10):
        return self._request(key,'GET','/user/balance',None,timeout)

    def _request(self,key,method,path,body,timeout):
        if (method,path) not in (('POST',PATH),('GET','/user/balance')):raise AIError('DESTINATION_BLOCKED')
        deadline = time.monotonic() + timeout
        if not _dns.acquire(blocking=False): raise AIError('DNS_BUSY')
        done = threading.Event(); found = []
        def lookup():
            try: found.extend(socket.getaddrinfo(HOST, 443, type=socket.SOCK_STREAM))
            except OSError: pass
            finally: _dns.release(); done.set()
        threading.Thread(target=lookup, daemon=True).start()
        if not done.wait(min(3, timeout)): raise AIError('TIMEOUT')
        addresses = public_addresses(found)
        class Pinned(http.client.HTTPSConnection):
            def connect(self):
                left = deadline-time.monotonic()
                if left <= 0: raise TimeoutError()
                raw = socket.create_connection((addresses[0], 443), left)
                self.sock = raw
                try:
                    left = deadline-time.monotonic()
                    if left <= 0: raise TimeoutError()
                    raw.settimeout(left)
                    # Publish the TLS socket before handshake so the total-deadline
                    # timer can interrupt both handshake and response reads.
                    self.sock = self._context.wrap_socket(raw, server_hostname=HOST, do_handshake_on_connect=False)
                    self.sock.settimeout(max(.001, deadline-time.monotonic()))
                    self.sock.do_handshake()
                except Exception:
                    raw.close()
                    if self.sock: self.sock.close()
                    raise
        remaining = deadline-time.monotonic()
        if remaining <= 0: raise AIError('TIMEOUT')
        conn = Pinned(HOST, timeout=remaining, context=ssl.create_default_context())
        sent = False
        def abort():
            if conn.sock:
                try: conn.sock.shutdown(socket.SHUT_RDWR)
                except OSError: pass
            conn.close()
        timer = threading.Timer(remaining, abort); timer.daemon = True; timer.start()
        try:
            sent = True  # Conservative: an interrupted request may have been processed.
            conn.request(method, path, body=body,
                         headers={'Authorization': 'Bearer '+key, 'Content-Type': 'application/json', 'Accept-Encoding': 'identity'})
            response = conn.getresponse(); body = response.read(MAX_RESPONSE+1)
            if time.monotonic() > deadline: raise AIError('TIMEOUT', sent=True)
            if len(body) > MAX_RESPONSE: raise AIError('RESPONSE_TOO_LARGE', sent=True)
            if response.status != 200:
                code = {401: 'AUTHENTICATION_FAILED', 402: 'CREDIT_EXHAUSTED', 403: 'ACCESS_DENIED', 404: 'MODEL_UNAVAILABLE', 429: 'RATE_LIMITED'}
                raise AIError(code.get(response.status, 'PROVIDER_UNAVAILABLE' if response.status >= 500 else 'PROVIDER_REJECTED'), sent=True)
            try: return json.loads(body)
            except (ValueError, UnicodeError): raise AIError('INVALID_RESPONSE', sent=True) from None
        except AIError: raise
        except (socket.timeout, TimeoutError): raise AIError('TIMEOUT', sent=sent) from None
        except Exception:
            raise AIError('TIMEOUT' if time.monotonic()>=deadline else 'NETWORK_ERROR', sent=sent) from None
        finally: timer.cancel(); conn.close()

"""--allow mode: Host/Origin must be an IP literal (or localhost) on the server port. Run: python test_lan_host.py"""
from p1p2 import lan_host_ok

assert lan_host_ok('192.168.100.149:8941', 8941) and lan_host_ok('localhost:8941', 8941) and lan_host_ok('[::1]:8941', 8941)
assert not lan_host_ok('evil.example:8941', 8941)      # DNS rebinding uses a domain name
assert not lan_host_ok('192.168.100.149:80', 8941) and not lan_host_ok(None, 8941)
print('OK')

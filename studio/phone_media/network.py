"""Validate receiver bind addresses, including an installed Tailscale interface."""
import ipaddress
import os
from pathlib import Path
import shutil
import subprocess


def validate_receiver_address(address):
    ip = ipaddress.ip_address(address)
    if ip.version != 4 or ip.is_unspecified or ip.is_multicast:
        raise ValueError('Choose a local private or Tailscale IPv4 address')
    if ip in ipaddress.ip_network('100.64.0.0/10'):
        executable = shutil.which('tailscale')
        if not executable and os.name == 'nt':
            candidate = Path(os.environ.get('ProgramFiles', r'C:\Program Files')) / 'Tailscale' / 'tailscale.exe'
            if candidate.is_file():
                executable = str(candidate)
        if not executable:
            raise ValueError('Tailscale is not installed or not in PATH')
        try:
            result = subprocess.run([executable, 'ip', '-4'], capture_output=True,
                                    text=True, timeout=5, check=True)
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError('Tailscale is not connected') from exc
        if str(ip) not in result.stdout.split():
            raise ValueError('Address is not assigned to this Tailscale device')
        return str(ip)
    if not ip.is_private or ip.is_link_local or ip.is_reserved:
        raise ValueError('Choose a local private or Tailscale IPv4 address')
    return str(ip)

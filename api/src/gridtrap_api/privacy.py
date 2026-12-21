"""Anonimização de IP na borda pública.

IP é dado pessoal na LGPD (art. 5º, I) quando identifica um assinante. O banco guarda o
endereço completo para análise interna; a API pública expõe apenas a rede (/24 em IPv4,
/48 em IPv6), que é suficiente para o mapa e para estatísticas por ASN e país.
"""

from __future__ import annotations

from ipaddress import IPv4Address, IPv6Address, ip_interface, ip_network


def mask_ip(ip: str | IPv4Address | IPv6Address, v4_prefix: int = 24, v6_prefix: int = 48) -> str:
    address = ip_interface(str(ip)).ip
    if isinstance(address, IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    prefix = v4_prefix if address.version == 4 else v6_prefix
    return str(ip_network(f"{address}/{prefix}", strict=False))

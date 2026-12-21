#!/bin/sh
# Bloqueia toda conexão nova que parte do container do sensor, exceto para o Redis.
#
# A rede "exposed" precisa ser uma bridge comum para publicar as portas 502, 2404 e 20000,
# e toda bridge comum tem rota para a internet. Sem esta regra, um sensor comprometido
# poderia baixar ferramentas ou atacar terceiros a partir do IP do honeypot.
#
# DOCKER-USER (cadeia FORWARD) cobre o tráfego para fora e para outros containers; INPUT
# cobre o tráfego do container para o próprio host. Os endereços vêm do docker-compose.yml.
#
# Uso: sensor-egress.sh apply | remove | status
set -eu

SENSOR_IPS="${SENSOR_IPS:-10.230.10.10 10.230.11.10}"
REDIS_IP="${REDIS_IP:-10.230.11.20}"
REDIS_PORT="${REDIS_PORT:-6379}"
CHAIN="GRIDTRAP-SENSOR-EGRESS"
PARENTS="DOCKER-USER INPUT"

apply() {
    # Sem br_netfilter, o tráfego entre containers da mesma bridge não passa pelo iptables
    # e o sensor alcançaria o ingestor direto na rede "ingest".
    modprobe br_netfilter
    sysctl -q -w net.bridge.bridge-nf-call-iptables=1

    iptables -N "$CHAIN" 2>/dev/null || iptables -F "$CHAIN"
    iptables -A "$CHAIN" -m conntrack --ctstate ESTABLISHED,RELATED -j RETURN
    iptables -A "$CHAIN" -d "$REDIS_IP" -p tcp --dport "$REDIS_PORT" -j RETURN
    iptables -A "$CHAIN" -m limit --limit 6/min -j LOG --log-prefix "gridtrap-egress: "
    iptables -A "$CHAIN" -j DROP

    for parent in $PARENTS; do
        for ip in $SENSOR_IPS; do
            iptables -C "$parent" -s "$ip" -j "$CHAIN" 2>/dev/null \
                || iptables -I "$parent" 1 -s "$ip" -j "$CHAIN"
        done
    done
}

remove() {
    for parent in $PARENTS; do
        for ip in $SENSOR_IPS; do
            while iptables -D "$parent" -s "$ip" -j "$CHAIN" 2>/dev/null; do :; done
        done
    done
    iptables -F "$CHAIN" 2>/dev/null || true
    iptables -X "$CHAIN" 2>/dev/null || true
}

status() {
    for parent in $PARENTS; do
        iptables -S "$parent" | grep -F -- "-j $CHAIN" || echo "sem desvio em $parent"
    done
    iptables -L "$CHAIN" -v -n
}

case "${1:-}" in
    apply) apply ;;
    remove) remove ;;
    status) status ;;
    *) echo "uso: $0 apply | remove | status" >&2; exit 2 ;;
esac

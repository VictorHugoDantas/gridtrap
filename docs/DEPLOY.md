# Deploy em host isolado

Roteiro para colocar o GridTrap na internet. O host recebe tráfego hostil por definição: ele não pode ter acesso a nenhum outro sistema seu, e o sensor não pode iniciar conexões para fora.

## Requisitos

- VPS com virtualização completa (KVM), IPv4 público próprio e Ubuntu 24.04 LTS. 2 vCPU e 4 GB de RAM bastam para o stack inteiro.
- Linux nativo. No Docker Desktop (Windows e macOS), as conexões chegam por um proxy e o sensor registra o IP do gateway, não o do atacante.
- Uma máquina dedicada. Nada de chaves de outros projetos, VPN corporativa ou acesso à sua rede doméstica.
- Ler os termos de uso do provedor. Alguns pedem aviso prévio para honeypots ou limitam varreduras recebidas.

## Portas

| Porta | Origem permitida | Serviço |
|---|---|---|
| 502/tcp | qualquer | Modbus/TCP |
| 2404/tcp | qualquer | IEC 60870-5-104 |
| 20000/tcp | qualquer | DNP3 |
| 22/tcp | só o seu IP | SSH de administração |

Configure isso no firewall do provedor, antes do primeiro boot. Todo o resto fica fechado, inclusive IPv6: o sensor atende apenas IPv4. API e painel escutam só em `127.0.0.1` e são acessados por túnel SSH.

Um RTU de verdade não responde HTTP nem SSH para a internet. Deixar o painel ou o SSH abertos no mesmo IP denunciaria o honeypot para qualquer varredura que cruze portas.

## 1. Host

```bash
sudo apt update && sudo apt full-upgrade -y
sudo apt install -y unattended-upgrades git
sudo dpkg-reconfigure -plow unattended-upgrades
```

Em `/etc/ssh/sshd_config.d/10-gridtrap.conf`:

```
PasswordAuthentication no
PermitRootLogin no
KbdInteractiveAuthentication no
```

Teste o login por chave numa segunda sessão antes de aplicar: `sudo systemctl reload ssh`.

## 2. Docker

Instale o Docker Engine pelo repositório oficial (docs.docker.com/engine/install/ubuntu), não pelo pacote `docker.io` da distribuição. Depois:

```bash
sudo cp deploy/docker/daemon.json /etc/docker/daemon.json
sudo systemctl restart docker
```

O `daemon.json` desliga o `userland-proxy`. Com ele ligado, algumas conexões às portas publicadas (hairpin, IPv6) passam por um processo intermediário e chegam ao container com o IP do host como origem. Também limita o tamanho dos logs, que crescem rápido num honeypot.

## 3. Código e configuração

```bash
sudo git clone https://github.com/VictorHugoDantas/gridtrap.git /opt/gridtrap
cd /opt/gridtrap
sudo cp .env.example .env && sudo chmod 600 .env
```

No `.env`, gere cada senha com `openssl rand -hex 24` (inclusive `CLASSIFIER_DB_PASSWORD`), defina `GRIDTRAP_SENSOR_ID` (por exemplo `vps-fra-01`) e preencha as credenciais do GeoLite2. Depois baixe as bases do GeoLite2 e o modelo local do classificador (cerca de 3,3 GB):

```bash
sudo docker compose --profile geoip run --rm geoipupdate
sudo docker compose --profile llm run --rm ollama-pull
```

Sem GPU, o Qwen3.5 4B leva em média 40 s por atividade ambígua e precisa de uns 5 GB de RAM livres; o serviço `ollama` tem limite de 8 GB. Com menos folga, `GRIDTRAP_CLASSIFIER_MODEL=gemma4:e2b` é cerca de cinco vezes mais rápido, com resumos mais genéricos (ADR 0024); baixe-o com o mesmo job. Num VPS com pouca memória, defina `GRIDTRAP_LLM_CALLS_PER_HOUR=0`: o classificador fica só com regras e cache.

## 4. Subir o stack

```bash
sudo docker compose up -d --build
sudo docker compose ps
```

## 5. Bloqueio de egresso do sensor

```bash
sudo cp deploy/firewall/gridtrap-sensor-egress.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now gridtrap-sensor-egress
sudo sh deploy/firewall/sensor-egress.sh status
```

A unit roda depois do Docker e é reaplicada a cada reinício dele. As regras dependem dos endereços fixos do `docker-compose.yml` (`10.230.10.10` e `10.230.11.10` para o sensor, `10.230.11.20` para o Redis). Ao mudar esses endereços, mude também o script.

## 6. Verificações

Do seu computador, contra o IP do VPS:

```bash
python sensor/scripts/simulate_attack.py --protocol modbus --port 502 --host <IP-do-VPS>
python sensor/scripts/simulate_attack.py --protocol iec104 --host <IP-do-VPS>
python sensor/scripts/simulate_attack.py --protocol dnp3 --host <IP-do-VPS>
```

O Modbus precisa de `--port 502`: sem ela, o simulador usa a 5020, que é a porta do sensor rodando fora do Docker.

No VPS:

```bash
# A origem registrada precisa ser o seu IP público, não um 172.x ou 10.x.
sudo docker compose exec postgis psql -U gridtrap -c \
  "SELECT protocol, src_ip, category FROM sensor_event ORDER BY observed_at DESC LIMIT 5"

# O sensor não pode abrir conexão para fora: o comando deve falhar por timeout.
sudo docker compose exec sensor python -c \
  "import socket; socket.create_connection(('1.1.1.1', 443), 5)"

# Contadores do bloqueio: pacotes descartados aparecem na linha DROP.
sudo sh deploy/firewall/sensor-egress.sh status
```

O mesmo teste de egresso roda a cada push no job `egress` do CI.

## 7. Painel

```bash
ssh -L 8080:127.0.0.1:8080 usuario@<IP-do-VPS>
```

Com o túnel aberto, o painel fica em `http://localhost:8080`. A origem `http://localhost:8080` já está no `GRIDTRAP_ALLOWED_ORIGINS` padrão.

## Operação

| Tarefa | Comando |
|---|---|
| Logs do sensor | `sudo docker compose logs -f sensor` |
| Ciclos do classificador | `sudo docker compose logs -f classifier` |
| Atividades com falha | `sudo docker compose exec postgis psql -U gridtrap -c "SELECT id, attempts, last_error FROM activity WHERE status = 'failed'"` |
| Atualizar | `git pull && sudo docker compose up -d --build` |
| Backup do banco | `sudo docker compose exec postgis pg_dump -U gridtrap -Fc gridtrap > gridtrap.dump` |
| Atualizar GeoLite2 | `sudo docker compose --profile geoip run --rm geoipupdate && sudo docker compose restart ingestor` |
| Pacotes descartados pelo egresso | `sudo journalctl -k --grep gridtrap-egress` |

Depois de um reboot, confira `sudo sh deploy/firewall/sensor-egress.sh status`. Se a unit não tiver subido, o sensor volta a ter rota para a internet.

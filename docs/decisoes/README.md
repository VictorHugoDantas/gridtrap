# Registros de decisão

Formato: contexto, decisão, alternativas consideradas e consequências.

| # | Decisão |
|---|---|
| [0001](0001-parser-modbus-proprio.md) | Parser Modbus próprio no servidor; pymodbus apenas como cliente de teste |
| [0002](0002-sensor-sem-dependencias.md) | Sensor com dependências mínimas e sem enriquecimento |
| [0003](0003-fabricante-ficticio.md) | Fabricante fictício na identificação do dispositivo |
| [0004](0004-eventos-jsonl-e-sinks.md) | Eventos enfileirados e entregues fora do event loop |
| [0005](0005-ciclo-de-varredura-ornstein-uhlenbeck.md) | Medições em ciclo de varredura com processo de Ornstein-Uhlenbeck |
| [0006](0006-redis-streams-at-least-once.md) | Redis Streams com entrega at-least-once e idempotência no banco |
| [0007](0007-geoip-offline.md) | GeoIP e ASN offline com GeoLite2 em memória |
| [0008](0008-postgis-geography.md) | Modelo de dados no PostGIS |
| [0009](0009-segmentacao-e-acl.md) | Segmentação de rede e ACL mínima no Redis |
| [0010](0010-fan-out-pubsub-websocket.md) | Feed ao vivo com Redis Pub/Sub entre workers e WebSocket até o navegador |
| [0011](0011-anonimizacao-de-ip.md) | IP mascarado na API pública e lista de campos permitidos |
| [0012](0012-api-somente-leitura.md) | API com acesso somente leitura e fora da rede do sensor |
| [0013](0013-paginacao-keyset.md) | Paginação keyset em vez de OFFSET |
| [0014](0014-mapa-source-unico-webgl.md) | Mapa com um único source GeoJSON e camadas WebGL |
| [0015](0015-estado-ao-vivo-fora-do-react.md) | Estado ao vivo fora do React e reconexão com backoff |
| [0016](0016-nginx-mesma-origem-e-csp.md) | Front servido por nginx na mesma origem da API, com CSP restrita |
| [0017](0017-sensor-iec104.md) | Sensor IEC 60870-5-104 com máquina de estados APCI própria |
| [0018](0018-sensor-dnp3.md) | Sensor DNP3 com enlace, transporte e aplicação validados camada a camada |
| [0019](0019-deploy-host-isolado-e-egresso.md) | Deploy em host Linux isolado, com egresso do sensor bloqueado no iptables |
| [0020](0020-atividade-por-origem-e-janela.md) | Classificar atividades (sessões da mesma origem em janela temporal), não sessões nem eventos |
| [0021](0021-regras-antes-do-modelo-e-cache.md) | Regras determinísticas antes do modelo e cache por assinatura de comandos |
| [0022](0022-modelo-isolado-e-saida-validada.md) | Modelo de linguagem com entrada não confiável e saída validada |
| [0023](0023-classificador-como-servico-proprio.md) | Classificador como serviço próprio, com role e saída de rede dedicados |
| [0024](0024-modelo-local-no-ollama.md) | Modelo local no Ollama, com técnicas e intenção possível vindas dos passos |
| [0025](0025-demonstracao-estatica-separada.md) | Demonstração estática no GitHub Pages, separada do honeypot |

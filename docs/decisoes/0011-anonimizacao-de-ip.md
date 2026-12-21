# 0011: IP mascarado na API pública e lista de campos permitidos

**Status:** aceita

## Contexto

O endereço IP é dado pessoal na LGPD (art. 5º, I) quando permite identificar um assinante. Um IP residencial que aparece varrendo a porta 502 pode ser de um dispositivo infectado, cujo dono nem sabe do ataque. Publicar esse endereço num mapa aberto expõe a pessoa errada e não acrescenta nada ao que o mapa quer mostrar.

## Decisão

- O banco guarda o IP completo, para análise interna e para eventuais notificações de abuso ao provedor.
- A API pública expõe só a rede: `/24` em IPv4 e `/48` em IPv6, no campo `src_network`. Em IPv6, clientes residenciais costumam receber `/56` ou `/64`, e `/48` é o maior bloco normalmente atribuído a um único site, então a máscara sempre cobre o cliente inteiro.
- Endereços IPv4 mapeados em IPv6 (`::ffff:a.b.c.d`) são convertidos para IPv4 antes da máscara, para não caírem na regra do `/48`.
- A porta de origem também não sai na API: ela não serve ao mapa e ajuda a correlacionar uma conexão específica.
- Os modelos de resposta (`schemas.py`) são listas de campos permitidos, com `extra="ignore"`. O que não está declarado ali não sai da API, mesmo que exista no banco ou no canal ao vivo. Se o ingestor passar a publicar um campo novo, ele não vaza por acidente.
- No feed ao vivo, a máscara é aplicada uma vez por mensagem, no hub, antes do broadcast.

## Alternativas consideradas

- **Hash do IP:** o espaço IPv4 tem cerca de 4 bilhões de endereços. Um hash sem segredo se reverte por força bruta em segundos numa GPU. Com segredo (HMAC), viraria um pseudônimo estável, útil para correlação, mas que ainda permite seguir um mesmo dispositivo ao longo do tempo.
- **Mostrar o IP completo, como muitos mapas de ataque fazem:** facilita a vida de quem quer bloquear endereços, mas o público do projeto não opera firewall. Quem precisa de lista de bloqueio usa feeds próprios.
- **Mascarar no ingestor e não guardar o IP completo:** perderia a contagem de origens distintas e a possibilidade de reportar abuso.

## Consequências

- As estatísticas contam origens distintas pelo IP completo dentro do banco. A API devolve só o número, nunca a lista.
- O mapa agrupa por coordenada, que já é o centroide da cidade (ADR 0007). Nem a coordenada identifica o endereço.
- O prefixo é configurável em `ApiConfig`, caso a política mude.

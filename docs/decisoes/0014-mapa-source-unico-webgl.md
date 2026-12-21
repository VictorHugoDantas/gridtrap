# 0014: Mapa com um único source GeoJSON e camadas WebGL

**Status:** aceita

## Contexto

O mapa mostra o histórico agregado das últimas 24 h, os arcos de cada origem até o sensor e os eventos que chegam pelo feed ao vivo. Numa varredura, o feed entrega dezenas de eventos por segundo. O mapa também não pode vazar para terceiros quem o está olhando.

## Decisão

- Um único source GeoJSON (`attacks`) com todas as features. Cada uma carrega um `kind` (`history`, `arc`, `live`, `sensor`), e as camadas filtram por ele: `heatmap` e `circle` para o histórico, `line` para os arcos, dois `circle` para os eventos ao vivo e um para o sensor.
- Nenhum ataque vira componente DOM. A coleção é remontada por `buildAttackCollection` e entregue com `setData()` num laço fixo de 200 ms, que só roda enquanto há mudança pendente ou evento ao vivo ainda visível.
- Os eventos ao vivo esmaecem pela idade (`opacity` calculada na feature) e saem do mapa depois de 30 s.
- Arcos em círculo máximo, interpolados por slerp. As longitudes são desdobradas para o arco não atravessar o mapa inteiro quando cruza o antimeridiano. No máximo 120 arcos, das origens com mais eventos.
- Mapa-base local: terra e fronteiras do Natural Earth 110m (`world-atlas`), convertidos de TopoJSON no próprio bundle. O estilo não tem `glyphs`, `sprite` nem nenhuma URL. Um teste percorre o estilo e as camadas e falha se aparecer `http`.
- Globo como projeção padrão, com alternância para Mercator. O zoom inicial de cada projeção é calculado a partir da área livre do mapa.

## Alternativas consideradas

- **`<Marker>` por evento:** cada marcador é um elemento DOM posicionado pelo navegador a cada quadro. Com centenas de pontos, o layout domina o tempo de quadro e o heatmap teria de ser feito à parte.
- **Um source por camada:** funciona, mas cada `setData()` serializa e envia dados ao worker separadamente. Com um só, a atualização é uma operação e as camadas nunca ficam dessincronizadas.
- **`setData()` a cada evento:** o worker do MapLibre reprocessa o GeoJSON inteiro a cada chamada. Num pico de eventos, isso enfileira trabalho mais rápido do que ele consegue processar.
- **Tiles vetoriais de um provedor (MapTiler, Carto, OpenFreeMap):** visual mais rico, mas cada visitante faria requisições a terceiros, com o IP dele e o `Referer` do painel. Também exigiria chave de API ou dependeria da disponibilidade de um serviço externo.

## Consequências

- O mapa-base não tem rótulos de cidades nem estradas. Para um mapa de ataques em escala mundial, não fazem falta.
- Sem `glyphs`, nenhuma camada pode usar `text-field`. Os nomes de lugar aparecem nos painéis, que são HTML.
- O clique no mapa usa `queryRenderedFeatures` nas camadas de pontos e abre o painel de detalhe.
- `map.isStyleLoaded()` fica falso enquanto o worker processa um `setData()`, e um `once("load")` registrado depois do carregamento nunca dispara. A troca de projeção usa uma flag própria, marcada no `load`.

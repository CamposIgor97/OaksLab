# API local de diagnóstico

A API v1 permite consultar OaksLab sem controlar a área de trabalho. É somente
leitura e usa os relatórios de suporte em `data/measure/`. A cada requisição lê
o último arquivo completo, publicado atomicamente pelo bot a cada 5 segundos.
O servidor HTTP não depende do loop de ações nem do navegador: se o bot travar,
ele continua respondendo e informa que os dados ficaram antigos.

## Uso rápido

Na pasta do projeto, com o ambiente Python ativo:

```powershell
python -m core.debug_api health
python -m core.debug_api instances
python -m core.debug_api doctor conta1
python -m core.debug_api snapshot conta1
python -m core.debug_api actions conta1
```

O app inicia a API automaticamente. Também é possível iniciar um servidor
independente, inclusive com uma versão anterior do bot ainda aberta:

```powershell
python -m core.debug_api serve
```

Deixe esse comando aberto; Ctrl+C encerra o servidor que ele iniciou. Uma segunda
execução reutiliza a API do mesmo projeto, sem abrir outro navegador. A API
independente continua disponível quando o app fecha. Uma API iniciada pelo app
fecha junto com ele. Não há serviço do Windows nem alteração na inicialização
do sistema. `--data-dir CAMINHO` permite usar uma pasta de dados de teste.

## HTTP e autenticação

O endereço usa exclusivamente `127.0.0.1`, com porta livre escolhida pelo sistema.
`data/debug-api.json` contém `base_url`, token Bearer, PID e identificador do
servidor. O cliente acima descobre esses dados automaticamente. O token muda
quando um novo servidor inicia; trate esse arquivo como credencial local.
`data/` permanece ignorado pelo Git.

Exemplo para ferramentas que usam HTTP diretamente:

```powershell
$api = Get-Content data/debug-api.json -Raw | ConvertFrom-Json
$headers = @{Authorization = "Bearer $($api.token)"}
Invoke-RestMethod "$($api.base_url)/v1/instances/conta1/diagnosis" -Headers $headers
```

| Método e rota | Resposta |
|---|---|
| `GET /v1/health` | Saúde da API, PID, versão, quantidade de relatórios recentes/antigos |
| `GET /v1/instances` | Contas, status observado, ação pendente, bloqueio, PID do bot |
| `GET /v1/instances/{id}` | Relatório completo de suporte |
| `GET /v1/instances/{id}/actions` | Até 40 tentativas recentes e seus resultados |
| `GET /v1/instances/{id}/diagnosis` | Bloqueios observados, última falha e esperas das tarefas |
| `GET /v1/openapi.json` | Contrato OpenAPI 3.0.3 |

Todas as rotas exigem Bearer. Não há CORS. Requisições com `Origin`, Host inesperado,
token errado, caminhos arbitrários e métodos de escrita são recusadas. O cliente
ignora proxies do ambiente e não segue redirecionamentos. A API não serve config,
logs brutos, perfis, cookies, armazenamento do navegador nem gravações de tráfego.
As seções de suporte são explícitas e campos de credencial passam por redação.

## Interpretar o resultado

Cada relatório traz `available`, `observed_at`, `age_seconds` e `stale`.
Mais de 30 segundos sem observação, ou um horário futuro incompatível, significa
estado desconhecido. `health.status = ok` afirma apenas que a API respondeu;
não afirma que o bot está online ou progredindo. Arquivo ausente ou ilegível
produz um erro de observação, sem inventar um estado atual.

`data` contém economia, política efetiva de XP, reserva, lotes adaptativos,
estoques, tarefas, tentativas e versão do código do bot. Nas versões com a sonda
de navegador, também inclui:

- `browser`: visibilidade, mapa/menu/confirmação/login abertos, corpos visíveis,
  e se o controle em uso está visível, habilitado ou coberto por outro elemento.
- `access`: ação, controle, duração pendente, bloqueio e última falha.
- `capture`: corpos acompanhados, resultados pendentes e contadores de captura;
  `targets_seen` conta alvos observados e `expired_unattempted` conta os que
  expiraram na fila sem uma tentativa confirmada pela camada de acesso.
- `game`: hunt, Centro e nível/HP do Pokémon ativo, sem nome de usuário.

A sonda observa apenas seletores fixos, sem clicar, ler senhas ou copiar texto
da página. Tem limite de 2 segundos e roda separadamente da ação em andamento.
Se indisponível, o relatório informa isso; o diagnóstico não afirma que o mapa
está fechado. Campos novos ficam disponíveis depois de reiniciar o app atualizado.

`doctor` aponta evidências como `telemetry_stale`, `access_halted`, `action_slow`,
`restock_budget_blocked`, `map_open` e `repeated_action_failure`. Mapa aberto pode
ser uma navegação normal: consulte a ação pendente antes de concluir que travou.
Essa primeira versão não pausa, retoma, compra, captura, fecha menus ou reinicia
contas pela API. Não faz upload e não abre acesso de outra máquina.

## Validação

```powershell
$env:QT_QPA_PLATFORM = 'minimal'
python -m pytest -q tests/test_debug_api.py
$env:OAKSLAB_BROWSER_TESTS = '1'
python -m pytest -q tests/test_access_browser.py -k debug_probe
```

Os testes HTTP usam arquivos temporários e localhost. O teste da sonda usa uma
página local com todas as requisições externas bloqueadas, sem abrir conta real.

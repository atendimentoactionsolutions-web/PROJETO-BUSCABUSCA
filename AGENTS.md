# Memória Operacional e Guardrails — O Fornecedor (`PROJETO-BUSCABUSCA`)

Este arquivo é carregado automaticamente em **todas as sessões** e auditorias diárias deste projeto.
**Objetivo central:** proteger o negócio e os clientes pagantes contra erros de preço, divergências de catálogo, perda de fornecedores/comunidades, quedas de WhatsApp ou perda de dados de contas.

---

## 1. Regras Inegociáveis de Escopo e Deploy

- **Escopo exclusivo:** alterar **SOMENTE** `PROJETO-BUSCABUSCA` (`/opt/disparador-fornecedores` na VPS). **NUNCA** mexer em `mundo-apple-buscador`.
- **Fluxo obrigatório de deploy:** **SEMPRE `local → GitHub (commit + push) → VPS`**. Nunca editar código diretamente na VPS sem commitar no GitHub antes.
- **Segurança de segredos:** nunca commitar chaves, senhas, tokens, `api_v1_key.txt`, `session_secret.txt`, `usuarios_acesso.json`, `accounts.db` ou dados de runtime no GitHub.
- **Marca e domínio:** **O Fornecedor** — domínio principal `https://ofornecedor.tech/` (`www.ofornecedor.tech`, `ofornecedor.srv2058756.hstgr.cloud` e `buscabusca.srv2058756.hstgr.cloud` fazem redirect `301` para `https://ofornecedor.tech/`).
- **Banco de contas blindado:** o SQLite de usuários fica **fora** da pasta de código, em `/var/lib/ofornecedor-db/accounts.db` (via `OFORNECEDOR_DB_DIR=/var/lib/ofornecedor-db` em `/etc/systemd/system/disparador-pxt.service.d/accounts-db.conf`) com backups automáticos em `/var/lib/ofornecedor-db/backups/`. **NUNCA apagar, sobrescrever ou resetar este banco em deploys.**

---

## 2. Regras de Acesso, Login e Preço (DFU)

- **Master (`/admin`):** usuário `cledson` (`role: master`, **SEM DFU**). Único perfil com acesso ao painel `/admin` para criar, pausar/reativar, alterar senha, definir vencimento e excluir contas de clientes.
- **DFU exclusivo:** usuário `admin` (`role: user`, **ÚNICO login com DFU**). Bloqueado de acessar `/admin`.
- **Demais contas (clientes):** todas **SEM DFU**, recebem preço base puro, sem limite de dispositivos simultâneos, bloqueio automático no vencimento, visual limpo (somente buscador).
- **UI limpa:** **NUNCA** exibir selos, textos ou menções a "DFU" na interface do usuário nem poluir a tela de login.
- **Compatibilidade local:** chamadas diretas de `127.0.0.1` na VPS (sem `X-Forwarded-For` / `X-Real-IP` do Nginx) continuam recebendo `200` em `/api/products` com preço base para integrações locais.

---

## 3. Arquitetura dos Robôs (Prática, Ágil e Sem Pesar a VPS)

| Robô | Arquivo / Thread | Intervalo | Função |
| --- | --- | --- | --- |
| **Guardião de Cores + IA** | `color_guardian.py` / `color_guardian_worker` | `5 min` (`300s`) | Bloqueia cores inexistentes por modelo, corrige pulseira vs caixa e aprende novos modelos Apple via Gemini (`gemini-3.5-flash`). |
| **Vistoria Anti-Erros** | `price_guardian.py` / `guardian_sweep_worker` | `5 min` (`300s`) | Remove preços/modelos inválidos, move seminovos fora do lugar, limpa duplicatas e grava removidos na quarentena diária (`quarentena_guardiao.json`). |
| **Monitor de Catálogo** | `painel.py` / `catalog_monitor_worker` | `5 min` (`300s`) | Acompanha retenções e integridade geral do catálogo. |
| **Monitor de Inclusão** | `painel.py` / `capture_monitor_worker` | `5 min` (`300s`) | Compara ofertas confirmadas com o catálogo, alerta ausências e sinaliza fontes que ainda aguardam revisão. |
| **Revisão / Atualização** | `daily_review.py` / `daily_review_worker` | `5 min` (`300s`) | Reprocessa listas do dia respeitando `quarentena_guardiao.json` para não ressuscitar erro já limpo. |
| **Auditor de Cobertura** | `coverage_guardian.py` / `coverage_guardian_worker` | `5 min` (`300s`) | Confere 100% dos grupos/comunidades (`@g.us`), canais (`@newsletter`) e contatos privados, fila de captura e silêncio > 25 min (`08h–17h`). Recuperação `/api/scan-archived` com cooldown de `30 min`. |

- **Performance obrigatória:** manter cache em memória de `/api/products` (separado `base` vs `dfu`, invalidado em `save_produtos()`), compressão `gzip`, `ETag`/`304 Not Modified`, atualização do navegador a cada `120s` (pausada em aba oculta) e botão manual **Atualizar**.

---

## 4. Histórico de Bugs Críticos Já Corrigidos (PROIBIDO REGREDIR)

1. **Queda falsa do WhatsApp em loop:** healthcheck `/usr/local/bin/healthcheck-buscador.sh` deve checar `/api/ping` (leve, `< 5ms`, timeout `15s`, 3 falhas seguidas antes de reiniciar) — nunca bater em endpoint pesado.
2. **Separação iPad Wi-Fi vs Wi-Fi + Cellular:** manter seções distintas e ordenadas em `web/catalog.js` e nomes canônicos em `parser_listas.py`.
3. **Watch Ultra 4 Burgundy (pulseira vs caixa) e Watch S12 GPS (4 cores Aluminum):** `BLACK TI BURGUNDY ALP LOOP` → caixa `PRETO` (`Black Titanium`); `WHITE GOLD` em Watch S12 → `DOURADO`.
4. **Cabo-de-guerra entre robôs (ex: `34 → 33 → 34` iPhones Novos):** `guardian_sweep_worker` grava removidos em `quarentena_guardiao.json` (por dia) e `daily_review_worker` nunca reinserirá item em quarentena.
5. **Hash de senha portável (macOS LibreSSL vs Linux):** usar `hashlib.pbkdf2_hmac("sha256", ..., 200_000)` em `access_control.py` (nunca `hashlib.scrypt`).
6. **Comunidades ignoradas no scan (`leaveBlockedMembership is not defined`):** manter `activeLeaveBlockedMembership` no escopo de módulo em `whatsapp_bridge.js` e `blacklisted` explícito em `/api/groups` para que `coverage_guardian.py` audite 100% dos grupos válidos (`0 fora do radar`) sem falsos alertas em itens da `GROUP_BLACKLIST`.
7. **Reset 00:00 + Janela 06:00 + Regra "na dúvida descarta" (mensagens e 1ª linha):**
   - `00:00` BRT zera `produtos_dia.json` e `quarentena_guardiao.json` (arquivando o dia anterior).
   - `00:00–05:59` BRT: captura bloqueada; `06:00` BRT em diante (até `18:00`): captura listas e legendas em texto. Não baixar nem interpretar imagens; mensagens com imagem ficam pendentes para revisão.
   - Qualquer oferta confusa, ambígua, incompleta, misturando Novo/Seminovo ou com sinal de não-original (`1ª linha`, `primeira linha`, `segunda linha`, `réplica`, `paralelo`, `similar`, `OEM`, `genérico`, `Foxconn`, `original china`, `clone`, `fake`) é descartada no parser e bloqueada em `price_guardian.py` (`NAO_ORIGINAL_BLOQUEADO`).

8. **Correções de fornecedor e evidência (27/11/2026):** preservar `messageId`, origem, horário e `editKey`; na releitura usar somente a versão vigente da mensagem, mesmo quando a edição elimina variantes ou fica sem oferta válida. Uma entrega antiga não pode ressuscitar a versão substituída. Não usar texto reescrito por IA como evidência de preço/configuração. RAM e SSD de Macs devem constar no bloco original.
9. **MacBook Pro M6:** modelo existe. Ficha Apple `https://support.apple.com/en-us/148300` e `https://www.apple.com/macbook-pro/liquid-retina-xdr-display/specs/` conferidas em 27/11/2026: M6 base, 14 polegadas, RAM 16/24/32GB, SSD 1/2/4TB. Não extrapolar configurações de outros chips; nunca preencher RAM ausente.
10. **Consenso de preços de iPhone:** comparar dia/modelo/capacidade/cor/condição/tipo de SIM, contando cada fornecedor uma vez. Reter desvio absoluto de pelo menos `max(R$ 800, 8%)` quando pelo menos três outros fornecedores e 75% dos pares concordarem dentro de 4% da mediana. Não substituir o preço pela mediana nem classificar como seminovo apenas pelo preço. Correção explícita passa novamente por todas as validações. Divergência por consenso nunca aciona reclassificação automática para seminovo; registros legados marcados automaticamente como seminovo precisam de evidência no texto original (mantida a regra histórica de modelos descontinuados).
11. **Faixa permitida de iPhones Seminovos (27/11/2026):** aceitar Seminovos de iPhone **estritamente a partir do iPhone 13 até no máximo o iPhone 17 Pro Max** (`13 <= gen <= 17`). Descartar em todas as camadas (captura WhatsApp `parser_listas.py`, guardião `price_guardian.py` e vitrine `web/catalog.js`) qualquer iPhone Seminovo abaixo do 13 (`7/8/X/XR/XS/SE/11/12`) ou acima do 17 (`18/18 Pro/18 Pro Max/Duo`). iPhone 18 e Duo seguem normalmente em Novos/Lacrados.

11. **Listas verticais (I Smart, 27/11/2026 às 10h04):** modelo, polegadas, RAM/SSD, CPU/GPU, código Axxxx, cores e preço podem estar em linhas separadas. Associar apenas especificações explícitas do mesmo bloco, manter todas as cores com preço compartilhado ou preços próprios e preservar as linhas originais para a releitura. Não inferir RAM nem atravessar o próximo produto. Caso real obrigatório: MacBook Pro M6 14”, 16/1TB, Silver/Black, R$ 16.750.
12. **Mensagens a fornecedores desativadas:** não oferecer campanhas, modelos de texto, envio individual ou endpoints de envio/recibos. Preservar arquivos históricos de configuração e envios sem alterá-los. A captura continua somente de entrada; monitoramento de convites e comunidades permanece separado.
13. **Auditoria de listas e cores/configurações reais (27/11/2026):**
    - `COLOR_ALIASES` em `parser_listas.py` inclui `GLACIAL`/`BORDÔ`/`BORDO`/`LILÁS` para não descartar variantes válidas de iPhone 18 Pro / 18 Pro Max / 14 nem quebrar `evidence_block()`.
    - `mac_mini_capacity()` + `_is_mac_model()` extraem RAM/SSD em qualquer MacBook/iMac/Mac Mini/Mac Studio (incluindo `TB`, `256GB/8` e `512GB ... 16GB`), preservando a exigência de RAM explícita no bloco original.
    - `canonicalize_apple_model()` normaliza sufixos ordinais `3a`/`4a`/`5a`/`11a` em Watch Ultra, AirPods e iPad 11 A16, além de variantes multi-linha `AirTag (4 pack)` e variantes `CHIP FÍSICO` vs `E-SIM` em `painel.offer_key()`.
    - `web/catalog.js` normaliza `iPad-11-Wi-Fi` e `iPad 11 A1611 Wi-Fi` como o mesmo modelo; capacidade e Wi-Fi + Cellular continuam variantes distintas.
14. **Robô de cor por emoji & ortografia de atacado (27/11/2026):**
    - `color_guardian.resolve_emoji_color(raw_line, model_name)` resolve cor apenas quando existe **1 único emoji de cor** na linha e ele mapeia de forma unívoca (`len(matches) == 1`) para a paleta oficial do modelo em `OFFICIAL_MODEL_COLOR_RULES`. Linhas com 2+ emojis distintos (`🤍🖤4100`), Watch sem indicação de `CAIXA`, ou AirPods Max são descartadas (`None`), mantendo a regra "na dúvida descarta".
    - `parser_listas.py` separa `R$`/`$` colado à cor (`BurgundyR$:8750`), reconhece preços inteiros isolados com emoji (`🤍1750`, `🖤2450(marcas de uso)`), normaliza cabeçalhos seminovos com porcentagem de bateria (`13 pro 256 85+`) e aceita erros comuns de digitação (`BURGANDY`, `BRUGUNDY`, `SIIVER`, `LARNAJA`, `LILAIS`, `LEILAS`, `VIOLETA`, `WIHTE`, `LAVAND`, `ULTRAMINE`, `NIGHT SHY`, `DK BRONSE`).
15. **Cache concorrente do catálogo:** uma reconstrução iniciada antes de `save_produtos()` não pode publicar uma versão antiga depois da invalidação; validar a versão do cache e refazer a leitura quando houver invalidação durante a reconstrução.
16. **Auditoria de cobertura sem dados de grupos:** se o WhatsApp estiver `CONNECTED`, uma falha/ausência da lista de `/api/groups` nunca pode ser tratada como cobertura vazia e status `OK`; registrar pendência e acionar recuperação com cooldown.
17. **Vitrine simplificada (27/11/2026):** não exibir resumo de quantidade de modelos/variações, campo de busca nem seletor de itens por página. Manter navegação por categorias e botão de carregamento progressivo.
18. **Central administrativa focada e robôs observáveis:** manter `/admin` voltado a contas, captura WhatsApp, grupos/comunidades, cobertura e estado dos robôs. Não carregar listas/históricos de mensagens no estado do painel; exibir falhas de consulta e execução explicitamente. Todos os robôs periódicos devem executar a cada 5 minutos.
19. **Completude da captura:** `resultados_captura` no banco runtime `revisao_listas/mensagens.sqlite3` registra para cada oferta de origem se foi persistida, retida por validação/quarentena, substituída por edição ou ficou ausente do catálogo. O monitor de inclusão alerta as ausentes e mensagens ainda na fila; fontes pendentes de revisão e retenções são exibidas separadamente e nunca devem ser reinseridas sem validação. Imagens não são baixadas nem submetidas a OCR; preservar a legenda textual e marcar a imagem como pendência. Manter a correção `BRGND` → `BURGUNDY`.
20. **Mac mini M6 (29/11/2026):** aceitar `16 RAM 256` como `16/256GB` somente quando RAM e armazenamento estiverem explícitos no mesmo bloco original. Quando a cor estiver ausente, usar `PRATA`, única cor permitida pela regra oficial do modelo; cores explícitas incompatíveis continuam rejeitadas. Preservar a condição informada e não transformar condição desconhecida em novo/lacrado.
21. **Fornecedores removidos:** registrar exclusões explícitas em `fornecedores_bloqueados` no banco runtime; a revisão de mensagens antigas e a ingestão direta devem respeitar esse bloqueio. Ao retirar ofertas já publicadas, marcar os resultados de captura como retidos por remoção, em vez de apagá-los ou gerar falsos alertas de perda.
22. **Estabilidade do `/api/scan-archived` e listas com `LINHA PREMIUM` / multi-cor (30/11/2026):**
    - `coverage_guardian.run_coverage_audit()` registra `_last_recovery_ts` antes de disparar `/api/scan-archived` (evitando loop a cada 5 min mesmo em `TimeoutError`), e `whatsapp_bridge.js` responde assíncrono em `/api/scan-archived` com cooldown mínimo de 25 min e cache de 2 min em `/api/groups` para impedir `rate-overlimit` e flood de histórico (`tipo 6`).
    - `parser_listas.exclude_non_original_sections()` mantém títulos `LINHA PREMIUM` quando seguidos de modelos Apple de alto valor (sem itens baratos/acessórios tipo AirPods R$ 58), `parse_supplier_message()` associa linhas `GB + % bateria` (`512GB | 100% | NUNCA ATIVADO`) ao cabeçalho vigente, e `extract_colors_list()` + `daily_review._evidence_color_matches()` validam linhas multi-cor separadas por `|` abaixo do preço (`HS CELL`).
23. **Cobertura cega por lentidão do WhatsApp (30/11/2026):** o auditor de cobertura usa o cache compartilhado de grupos da Central (`coverage_bridge_get`) e aceita a última lista válida com até 15 min; lista vazia ou mais antiga continua sendo falha. A recuperação `/api/scan-archived` tem timeout de 120s.
24. **Pendências visíveis (30/11/2026):** o Monitor de Inclusão mostra os motivos das fontes que aguardam revisão (`reviewPendingReasons`: linha com preço não lida, imagem ilegível, preços divergentes etc.), contando cada mensagem uma vez por motivo.
25. **Testes isolados do runtime (30/11/2026):** testes importam `tests/_runtime_isolation.py` antes de `painel`/`price_guardian`; `BUSCABUSCA_ANOMALY_LOG_FILE` redireciona o log de anomalias. Testes nunca podem gravar em `anomalias_detectadas.json` real.

26. **Aparelhos com defeito declarado (30/11/2026, Ultra Phone):** `NON_ORIGINAL` (parser) e `NON_ORIGINAL_RE` (guardião) bloqueiam `NÃO GENUÍNA`, `PEÇA DESCONHECIDA`, `FACE ID INDISPONÍVEL/OFF`, `SEM FACE ID`, `TRUE TONE OFF`, `TELA TROCADA`, `COM DEFEITO`. Um título sem preço com esses termos bloqueia a seção inteira (ex.: `APARELHOS COM PEÇA NÃO GENUÍNA/DESCONHECIDA`).
27. **Cores do iPhone 17:** `Sage`/`Sálvia` → `VERDE` e `Mist Blue`/`Azul Névoa` → `AZUL` (paleta oficial). `HSO` e `ASIS` são **seminovos** (confirmado pelo usuário em 30/11/2026) e seguem a faixa 13–17. A linha `(COM GARANTIA APPLE)` logo abaixo do modelo é só aviso: não muda a condição nem encerra o bloco.

28. **Releitura de variantes (30/11/2026):** preservar a linha de preço compartilhado em todas as cores seguintes e a ordem original quando a bateria vem depois do preço. Reconhecer linhas de cores com qualificadores `TITÂNIO`/`TITANIUM` sem atravessar outro produto. `AirTag d 4-700` significa pack de quatro por R$ 700; o guardião rejeita registros antigos como uma unidade. Cabeçalhos de seminovos não retroagem para produtos anteriores. Reprocessamento usa mensagens originais vigentes e todos os bloqueios de validação/quarentena.
29. **Desbloqueio de iPhone Duo, Novos, MacBooks e Watch (30/11/2026 — Phoenix Gabi / M.M Eletrônicos):**
    - `looks_like_product_header()` usa word boundary em `IP`/`IPH` (`\b(?:IP|IPH)\s+`) para nunca confundir `(CHIP VIRTUAL)` com modelo, e linhas puras de SIM/região abaixo do modelo ficam anexadas à evidência.
    - Linhas de especificação explícita RAM+SSD (`16GB RAM 512GB SSD`) abaixo de MacBook Air/Pro atualizam `capacidade` de qualquer `_is_mac_model()`, `is_shorthand_iphone_line()` limpa `$` no final do preço (`DUO 512G 16.150$`, `18 PRO MAX 256G 9.050$`), `expand_watch_price_blocks()` preserva `original_blocks` para evidência (`S12 42MM`), e `COLOR_ALIASES` mapeia `GRAY`/`GREY` → `CINZA ESPACIAL`.
30. **DFU do iPhone Duo (+R$ 200, 30/11/2026):** `price_guardian.compute_dfu_delta()` e `web/catalog.js` `getDfuDelta()` aplicam **+R$ 200** para `IPHONE DUO` (Novos/Lacrados, inclusive `Condição não informada`), mantendo +R$ 100 para os demais iPhones Novos e +R$ 0 para Seminovos/CPO (sempre restrito ao usuário `admin`).
31. **Bloqueio de fornecedores removidos e limpeza na vistoria (30/11/2026):** `daily_review.DEFAULT_BLOCKED_SUPPLIERS` mantém bloqueado `bob cell 0277` (`5511977770277`) em `load_blocked_suppliers()`, e `painel.perform_guardian_sweep()` também limpa ofertas já publicadas de fornecedores bloqueados registrando `("held", "fornecedor_removido")` em `resultados_captura` (`AFZ ELETRONICOS 1926` voltou a ser exibido em 30/11/2026 a pedido do usuário).


28. **Margens do lojista e vitrine (30/11/2026):** cada conta configura em **Margens** (catálogo logado) uma margem geral, por categoria e por modelo, em `%` ou `R$` (vale a mais específica: modelo > categoria > geral), **sem arredondamento** (só centavos). Botão **Custo | Loja física** alterna custo e preço final; a engrenagem ⚙ ao lado do nome do login abre margens, taxas, logo e link. Na loja física o cartão mostra só nome, armazenamento, cor, valor e o ícone de cartão (simulação à vista, débito e crédito 1x–12x); nunca custo. O logo PNG do lojista (fundo liso removido no navegador, ≤400 KB, ≤1600 px) substitui a maçã e “O Fornecedor” e fica em `store_settings.logo_png` (migração aditiva). Link público opcional `/loja/<slug>` (liga/desliga pelo lojista) mostra só preço final.
    - Regras ficam na tabela `store_settings` do **mesmo** `accounts.db` (criada com `CREATE TABLE IF NOT EXISTS`; nunca resetar), entram no backup JSON e são apagadas junto com a conta.
    - Cálculo único em `web/store-pricing.js` (navegador e servidor). O link público roda `scripts/showcase.mjs` com Node sobre `groupProducts` — nunca reimplementar o agrupamento em Python.
    - **Taxas da maquininha por usuário** (`fees_json` em `store_settings`, migração aditiva com `ALTER TABLE ADD COLUMN`): débito e crédito 1x–21x em % (0–30), cada um com liga/desliga (`{rate, on}`; desligar mantém a taxa; o link público recebe só as ativas via `active_store_fees`). A vitrine repassa a taxa (`preço ÷ (1 − taxa)`) e mostra o maior parcelamento. Salvar sem enviar `fees` **mantém** as taxas atuais. Todo usuário (inclusive `cledson` e `admin`) tem as suas.
    - **Proibido apagar/resetar margens e taxas em deploy**: elas vivem só em `/var/lib/ofornecedor-db/accounts.db`.
    - A vitrine pública **nunca** pode expor custo, fornecedor, telefone, origem ou linha original; só funciona com link ativo e conta ativa e não vencida. `scripts/deploy-vps.sh` precisa copiar `scripts/showcase.mjs`.

29. **Tabela de margens e taxas do `admin` (30/11/2026)** — `scripts/configurar_admin_loja.py` (reaplicável; mantém nome/link/logo):
    - Margens **fixas em R$**, uma só por produto, prioridade: exceção do modelo > **seminovo (R$ 600)** > regras por nome em ordem (`iphone duo` 2300, `iphone 18` 1300, `macbook max` 2500, `macbook air` 1000, `macbook pro` 1300, `folio` 400, `pencil` 200, `airtag 4` 350, `airtag` 100, `magic keyboard`/`smart keyboard` 400, `magic mouse` 430, `apple tv` 500, `ipad pro`/`ipad air` 750, `watch ultra`/`s12` 800) > categoria (iPhone 750, Mac 1300, iMac 1500, iPad 500, Watch 500, AirPods 400, Acessórios 100) > padrão R$ 500. Regras de acessório ficam **antes** das de iPad (ex.: “Smart Folio iPad Air” = 400).
    - Seminovo usa preço de referência `trimmed` (1 oferta; 2 = média; 3 = a do meio; 4+ = sem a mais barata e a mais cara; reais inteiros). Novo usa o menor preço.
    - Preço à vista = preço do catálogo do usuário (já com DFU do admin) + margem; nunca somar DFU de novo.
    - Taxas = 2,69% + adicional (1x 5,74% … 18x 16,19%), totais da operação; 1x maior que 2x–4x é proposital. Cartão: `saldo ÷ (1 − taxa)`, parcela = total ÷ n, sem ajuste de centavos.
    - Simulador (`web/messages.js`): soma preço × quantidade, desconto R$/% (≤100%), abate entrada PIX e troca (saldo nunca negativo), parcela só o saldo; mensagem e rodapés no modelo combinado. Card e lista de preço: formato com `-----------------` por seção e frases de pagamento; lista de custo sem rodapé comercial. Nada mostra custo, margem, DFU ou taxa.

---
30. **Parcelas sem total (30/11/2026):** em todo lugar que mostra cartão (janela do cartão na Loja física e no link público, simulador, mensagem copiada, lista com parcela, planilha exportada e engrenagem), o 1x aparece como **“Crédito à vista: R$ X”** e do 2x em diante como **“2x de R$ X”**. **Nunca** mostrar o total parcelado (nada de “total R$ …” embaixo da parcela, nem coluna “Total parcelado”). O “Valor Total À Vista (PIX)” da simulação continua.
31. **Loja física no estilo da vitrine (30/11/2026):** cada card mostra nome, capacidade, botão **Ver** (abre todas as cores com o valor à vista; tocar numa cor abre a simulação) e cada cor com **“À VISTA”** e o preço em verde, mais o ícone de cartão. No login, o cartão abre o **Simulador de Parcelamento no Cartão** (`web/simulator.js`): produto e cor, **Adicionar outro produto** (busca no catálogo da Loja física; valor unitário, quantidade, subtotal e remover; “Total dos produtos”), preço unitário editável, quantidade −/+, desconto total em R$ ou %, entrada no PIX, saldo no cartão, aparelho na troca (modelo, capacidade e avaliação) e a tabela de parcelas; ação única **Copiar texto para o WhatsApp**. O botão **Calculadora de taxas** no topo abre o mesmo simulador vazio para digitar um valor; a mensagem desse valor avulso não leva rodapé de garantia. O link público continua só com a tabela de pagamento (sem desconto/troca).
32. **Acabamento de interface (30/11/2026, skills de Emil Kowalski: emil-design-eng, apple-design, mobile-native, break-ui):** abas de categoria sem ícones, nomes curtos e ordem combinada (`CATEGORY_TABS` em `web/catalog.js`: `iPhone → Seminovos → Mac → iMac → iPad → Apple Watch → AirPods → Acessórios → CPO`, com **CPO sempre após Acessórios**; só aparecem categorias com produto), sem o título “Categoria · Loja física”. Todo `:hover` fica dentro de `@media (hover: hover) and (pointer: fine)`; tudo que é clicável tem `:active` com `scale(0.97)` e curva `--ease-out`; janelas entram com `@starting-style` (≤240 ms) e saem mais rápido; só `transform`/`opacity` animam; números com `tabular-nums`; celular sem flash de toque, campos com 16 px (sem zoom), `viewport-fit=cover` e área segura; respeita movimento/transparência reduzidos. Topo no computador é fixo e translúcido; no celular fica marca + engrenagem + Sair na 1ª linha e as ações na 2ª. Novas regras de estilo seguem esse padrão (sem `transition: all`, sem hover solto).
33. **Erro 405 do WhatsApp / versão WA Web, fila offline e prioridade de texto (01/12/2026):** `whatsapp_bridge.js` (`resolveWhatsAppVersion()`) deve consultar `fetchLatestWaWebVersion()` (com cache de 6h, timeout 8s e fallback para cache/`fetchLatestBaileysVersion`) e passar `version: waVersion` ao `makeWASocket()`, em vez de depender da versão fixa embutida no Baileys (`7.0.0-rc14`). Ao receber `statusCode === 405`, forçar `forceWaWebVersionRefresh = true` e reconexão rápida. Ao receber `CB:ib,,offline_preview`, continuar solicitando lotes `<ib><offline_batch count="100"/></ib>` até chegar `CB:ib,,offline` (`receivedPendingNotifications`), evitando que mais de 100 mensagens acumuladas congelem a entrega ao vivo. Em `capture_queue.js`, listas de texto puro têm prioridade; imagens não são baixadas nem submetidas a OCR.
34. **Captura imediata durante mensagens com imagem (01/12/2026):** `capture_queue.js` mantém duas vias para preservar a ordem de edições; mensagens com imagem são apenas registradas como pendentes, sem download/OCR, e não podem bloquear a publicação de uma lista textual recebida depois. A fila persistente mantém as tentativas após falhas.
35. **Condição comprovada na entrada (01/12/2026):** ofertas capturadas do WhatsApp com iPhone barato ou descontinuado não podem virar Seminovo somente pelo preço. Exigir sinal explícito de Seminovo/uso no texto original antes de publicar; sem isso, reter como `CONDICAO_SEMINOVO_SEM_EVIDENCIA` ou `CONDICAO_NAO_COMPROVADA` na captura, evitando publicação temporária e remoção no próximo reinício. Se a limpeza de partida rejeitar oferta que já tinha resultado de captura, atualizar esse resultado para `held` com o motivo, sem gerar alerta falso de oferta ausente.
36. **Entrada imediata desde as 06:00 BRT (01/12/2026):** mensagem recebida de fornecedor entre 06:00 e 18:00 entra imediatamente na fila persistente e segue para o parser, sem aguardar robô de 5 minutos ou consulta de metadados de grupo. Usar nome/metadados em cache e manter o JID de origem; atualizar metadados faltantes em segundo plano com limite de uma tentativa por grupo a cada 15 minutos. Os robôs periódicos fazem auditoria e recuperação, não iniciam a captura.

## 5. Checklist de Auditoria Diária Obrigatória

Sempre que rodar uma verificação diária (ou antes/depois de qualquer ajuste), conferir na VPS (`/opt/disparador-fornecedores`):
1. `systemctl is-active disparador-pxt.service` → `active` e `/api/ping` → `{"ok":true}`.
2. **WhatsApp:** `CONNECTED`, fila `capturePending == 0` e `captureFailed == 0`, última mensagem recente no horário comercial.
3. **Cobertura (`ultima_auditoria_cobertura.json`):** `status == "OK"`, `unmonitoredGroupsCount == 0`, fornecedores ativos hoje compatíveis com o histórico.
4. **Qualidade do catálogo (logs dos robôs):** `[ROBÔ DE CORES]` com `0 cores inexistentes` e `[VISTORIA 5MIN]` com `0 divergências` (ou correções limpas sem oscilação).
5. **Banco de contas:** `/var/lib/ofornecedor-db/accounts.db` íntegro + backup recente em `/var/lib/ofornecedor-db/backups/`.
6. **Testes:** `python3 -m unittest discover tests` e `node --test tests/catalog.test.cjs` 100% verdes antes de qualquer deploy.

> **Regra de atualização contínua:** sempre que um novo bug for corrigido ou uma nova regra de negócio for combinada com o usuário, registrar aqui em `AGENTS.md` e subir ao GitHub junto com o fix.

Ao adicionar uma exceção de modelo, iniciar o editor com a margem vigente, considerando também as regras por nome editadas no formulário. Salvar a exceção substitui integralmente as margens menos específicas.

Gravações que omitem rules ou fees preservam a coluna existente. Catálogo autenticado tem limite de 60 consultas/minuto por conta e API da vitrine por IP. Painel escuta apenas no loopback atrás do Nginx. Deploy verifica padrões conhecidos de credenciais nos recursos públicos.

No catálogo logado, o seletor Custo / Loja física fica imediatamente ao lado do menu ☰ em celulares e computadores. Nome da conta, configurações, Sair e acesso administrativo autorizado ficam no menu.

Na exportação do catálogo, a única ação de saída é Copiar texto. A prévia e os filtros continuam disponíveis.

37. A captura persiste a mensagem antes de resolver a origem. Grupos sem nome confirmado aguardam em disco; conferir nome e JID antes da ingestão. A consulta de origem pendente pode ser repetida uma vez por minuto por grupo. O painel mostra envio, entrada e confirmação das listas com ofertas aceitas, e sinaliza espera a partir de 60 segundos. A exceção histórica de descontinuados na faixa 13–17 prevalece sobre o item 35; preço baixo isolado continua insuficiente para outros modelos. Linhas de bateria como “Battery 95—100%” pertencem apenas ao aparelho no bloco vigente.

38. Listas de Mac/iPad (01/12/2026): reconhecer preço explícito com sufixo “= 8550rs”, metadados “Modelo Axxxx” e “Ano xxxx” dentro do bloco de iPad e MaxChip na variante precificada de MacBook Pro. Mac Studio M5 Max tem somente acabamento prata (Apple 128107); exigir RAM/SSD originais. iPad mini A20 Pro (Apple 149482) tem tela 8,5”, estelar ou meia-noite; manter conectividade distinta. Reconhecer MacBook Pro M6 14” pela ficha 148300 e preservar as validações de configuração.

Acabamento único (01/12/2026). Em Mac mini com Apple Silicon, Mac Studio com chip identificado e Apple TV HD/4K, a lista pode omitir a cor quando a paleta oficial cadastrada tem um único acabamento. MacBook continua exigindo cor. Preservar capacidade e geração da Apple TV em Acessórios, inclusive na vitrine pública. Referências Apple de identificação: 102852, 102231 e 101605.

39. Exportação por categoria (01/12/2026): o botão Exportar abre com a categoria ativa selecionada. “Tudo” e “Selecionados” só são usados quando escolhidos explicitamente; seleções antigas não alteram o escopo padrão.

40. OCR de imagens desligado (01/12/2026): não baixar nem interpretar imagens de fornecedores com Gemini/Tesseract, na captura ao vivo ou na releitura. Continuar extraindo texto e legendas; registrar imagens sem texto como pendência, sem persistir o conteúdo binário.

41. Observação semanal (01/12/2026): registrar por sete dias apenas métricas agregadas de captura, robôs, catálogo e cobertura no SQLite runtime; não guardar conversas, imagens, preços ou erros com conteúdo. A observação não muda regras automaticamente; revisar os resultados com o usuário antes de qualquer ajuste.

# BuscaBusca — fornecedores

Projeto independente de comparação de custos e captura de listas Apple pelo WhatsApp.

## Executar

Requisitos: Python 3.9+ e Node.js 20+.

```sh
npm ci
npm start
```

- Catálogo: http://localhost:3050/
- Central: http://localhost:3050/admin
- Motor WhatsApp: somente em `127.0.0.1:3051`.

A primeira conexão exige leitura do QR em WhatsApp → Aparelhos conectados. Credenciais ficam em `auth_session/`; reiniciar o serviço preserva o vínculo. Credenciais revogadas são arquivadas para recuperação em vez de apagadas. Uma revogação no celular exige novo QR. Não execute dois motores com a mesma sessão.

A captura é somente de entrada: o painel não oferece envio de mensagens para fornecedores nem campanhas. A Central `/admin` gerencia acessos de clientes e acompanha WhatsApp, fila de captura, grupos, cobertura e robôs. O catálogo mantém a regra existente: somente ofertas do dia após 06h, no fuso `America/Sao_Paulo` (sobrescrevível com `TZ`). Não são publicadas ofertas antigas ou dados de demonstração.

## Validação

```sh
npm test
python3 -m py_compile painel.py parser_listas.py price_guardian.py scripts/daily_audit.py
node --check whatsapp_bridge.js
node --check web/admin.js
```

## VPS existente

Destino exclusivo: `/opt/disparador-fornecedores`, serviço `disparador-pxt`, portas 3050 e 3051. O sistema da porta 80 é independente e não integra este projeto.

O `scripts/deploy-vps.sh` cria um backup restrito do código fora do diretório da aplicação e um snapshot online do banco SQLite de contas. Copia código, recursos de `web/` incluindo a fonte Geist, e as units do timer; preserva JSONs de operação, fornecedores, configurações, histórico e `auth_session/`. Instala dependências com `npm ci --omit=dev`, valida sintaxe e reinicia apenas `disparador-pxt`. Verifica catálogo, `/api/products`, status interno WhatsApp e o timer da revisão. O backup contém dados privados e deve permanecer restrito ao administrador.

`ofornecedor-daily-review.timer` executa `scripts/daily_audit.py` todos os dias às 18h15 BRT. A auditoria somente lê estado operacional e bancos em modo somente leitura, executa as suítes em uma cópia temporária do código e apresenta no `/admin` apenas estados e contagens agregadas. Ela não altera a sessão WhatsApp, contas, preços ou catálogo nem envia mensagens; falhas e pendências ficam visíveis para revisão humana.

Dados operacionais, sessões e arquivos `.env` não devem entrar no Git. Scripts legados de disparo e limpeza destrutiva foram removidos; o processamento e validação ativos estão em Python.

## Recuperação da conexão e captura de listas

As listas elegíveis são gravadas em `capturas_pendentes/` antes de chamar o painel. Falhas de rede, download de imagens ou resposta do painel mantêm a lista para nova tentativa, com intervalo crescente até 60 segundos. A fila retoma após reinícios e deduplica mensagens pelo identificador do WhatsApp. Registros ilegíveis e rejeições definitivas ficam preservados para conferência; o painel mostra pendências, erros e o horário do último processamento. Preservar esse diretório em todos os deploys.

A conexão permanece ativa durante o dia inteiro. A janela atual de entrada de listas é **06h até antes de 18h, em America/Sao_Paulo**. Listas fora dessa janela não entram no catálogo. Uma lista antiga sincronizada posteriormente não substitui um preço mais recente do mesmo fornecedor.

O arquivamento de grupos não bloqueia a entrega das listas ao painel. Repetições da mesma mensagem não repetem o arquivamento. Uma vistoria de histórico interrompida pela desconexão não continua usando a sessão nova. A verificação periódica recupera conexões que não terminam de abrir em dois minutos e ignora falhas de uma sessão já substituída. Revogação no celular continua exigindo novo QR; conflito com outra instância exige resolver a duplicidade.

Arquivamento, metadados de grupos, canais e buscas de histórico compartilham uma fila espaçada; respostas de limite do WhatsApp acionam pausa antes de novas tentativas. Metadados sem cache são consultados no máximo uma vez por grupo a cada 15 minutos. O horário da vistoria completa é persistido para que reinícios ou reconexões não iniciem outra varredura em sequência. A captura usa nomes conhecidos em cache e mantém listas pendentes quando a identificação ainda precisa ser confirmada.

`npm ci` executa `scripts/patch-baileys.cjs` para corrigir a leitura de participantes de grupos no Baileys **7.0.0-rc14**, versão fixada pelo projeto. A correção trata identificadores simples e objetos JSON, conforme o problema relatado em https://github.com/WhiskeySockets/Baileys/issues/2714. O script recusa versões ou formatos inesperados. Caso a instalação use `--ignore-scripts`, execute `node scripts/patch-baileys.cjs` antes de iniciar o motor. Uma atualização futura do Baileys exige revisar essa compatibilidade.

## Dados históricos de mensagens

Os endpoints, telas e lógica de envio/campanha foram removidos. Arquivos históricos como `historico_envios.json`, `historico_eventos.jsonl` e `respostas_fornecedores.json` não são apagados nem alterados por essa mudança; são dados históricos inativos. A captura de ofertas recebidas, o reconhecimento de fornecedores e a gestão de convites/grupos continuam separados desse histórico. Preserve esses arquivos em deploys se existirem.

Ofertas retiradas na virada do dia são arquivadas em `catalogo_arquivo/`; todos os robôs periódicos executam a cada 5 minutos.

## Convites de fornecedores

Entradas automáticas ficam desligadas por padrão (`BUSCABUSCA_AUTO_JOIN=0`). A captura de links continua, mas entrar exige comando explícito. A ativação de `BUSCABUSCA_AUTO_JOIN=1` exige autorização do usuário e continua sujeita à validação de escopo.

Antes de aceitar um convite, o motor confere a relação com fornecedores e rejeita grupos de desapego, feira do rolo e vendas gerais. Comunidades não identificadas ficam para revisão. Links enviados pela própria conta e links antigos salvos não concedem autorização para entrada. `convites_bloqueados.json` mantém bloqueios explícitos por código e grupo; deve ser preservado nos deploys. O motor sai desses grupos se uma solicitação antiga vier a ser aprovada. Não existe garantia de cancelamento de pedidos pendentes apenas por ausência na lista de participantes.

Convites enviados por fornecedores cadastrados são capturados em mensagens diretas, mensagens de grupos quando o remetente é um fornecedor conhecido e no histórico sincronizado. Mensagens próprias, remetentes desconhecidos e links apenas citados em respostas não acionam entrada. São aceitos links em texto, legendas e convites nativos com código.

A fila `fila_convites.json` é persistida antes da tentativa e processa um convite por vez quando a operação automática estiver explicitamente habilitada. Elimina duplicatas e tenta novamente erros transitórios até cinco vezes. Convites expirados, restrições, grupos fora de escopo e pedidos de aprovação ficam identificados para conferência, sem tentativas contínuas. Saídas automáticas limitam-se aos grupos explicitamente bloqueados pelo usuário. Entradas confirmadas passam ao monitoramento de listas; o arquivamento só acontece com uma mensagem real disponível. Preservar a fila e os bloqueios em todo deploy.

## Restrição da conta e segurança da captura

Com `BUSCABUSCA_PAUSED=1`, o painel continua acessível, o motor WhatsApp não inicia e a entrada em comunidades é bloqueada. A pausa administrativa não pode ser retirada pela interface. O deploy deve preservar esse ambiente enquanto a conta estiver restrita.

## Endereço HTTPS

- Catálogo: https://buscabusca.srv2058756.hstgr.cloud/
- Central: https://buscabusca.srv2058756.hstgr.cloud/admin

O hostname exclusivo resolve para a VPS pelo DNS já existente da Hostinger, sem modificar domínios, registros de email ou sites de outros projetos. `deploy/buscabusca.conf` contém o virtual host Nginx que encaminha para a porta 3050. O certificado exclusivo é renovado pelo Certbot via webroot `/var/www/buscabusca-acme`, com recarga validada do Nginx após renovação. Nenhuma chave privada é armazenada no repositório. O acesso HTTPS não altera a pausa administrativa do WhatsApp.

## Prévia local do novo catálogo

```sh
npm run preview
```

Abra **http://localhost:3054/**. No VS Code, use `Simple Browser: Show` e cole o endereço, ou execute a tarefa `BuscaBusca: prévia local do catálogo`. A rota `/admin` mostra uma prévia com contas, grupos e estados fictícios, identificada como local e sem ações de gravação.

A prévia do catálogo lê, se existir, apenas o `produtos_dia.json` local e não chama a VPS. Não importa o painel, não conecta o WhatsApp nem escreve no banco. A prévia administrativa não usa contas, mensagens, grupos ou dados reais.

O catálogo agrupa ofertas por modelo normalizado, capacidade e condição. Grafias conhecidas como PROMAX/PRO MAX e cores equivalentes são reunidas; eSIM e LL/A ficam identificados no nome original da oferta na consulta de fornecedores. Ativados e CPO permanecem separados. Termos desconhecidos são preservados para evitar unir especificações distintas.

A grade usa seis colunas em telas amplas, reduzindo até uma coluna no celular. Os modelos seguem geração e versão, com capacidades decrescentes; as cores mostram o menor custo e são ordenadas por preço. A navegação é feita pelas categorias, com carregamento progressivo dos produtos; não há campo de busca nem seletor de quantidade por página. O olho do cabeçalho abre todas as ofertas, e o olho de cada cor filtra essa seleção. A consulta preserva as especificações originais e ordena os fornecedores por preço. A comparação não representa uma pesquisa completa do mercado. Não há calculadora, exportação nem funções de cartão.

Arquivos de interface: `web/index.html`, `web/catalog.css`, `web/catalog.js`, `web/catalog-ui.js` e `web/admin.*`. O servidor Python serve uma lista explícita desses recursos. `scripts/deploy-vps.sh` publica o código e a interface após testes, sem copiar `fornecedores.json`, configurações, históricos, filas, sessões ou o banco de contas; esses dados devem permanecer no servidor.

## Margens do lojista e loja física

O usuário `admin`, no próprio login, abre **Margens** e define a margem geral, por categoria e por modelo, em porcentagem ou em reais. Vale a regra mais específica (modelo, depois categoria, depois geral), sem arredondamento. O botão **Custo | Loja física** alterna entre o custo dos fornecedores e o preço final da loja. A engrenagem abre as margens, as taxas da maquininha e o link público. A marca permanece a padrão do sistema: maçã e “O Fornecedor”; não há personalização de nome ou logo. Na loja física cada cor mostra só o valor e um ícone de cartão que abre a simulação de pagamento (à vista, débito e crédito 1x a 12x).

A vitrine pública é opcional: o `admin` escolhe o link (`/loja/<link>`) e ativa ou desativa quando quiser. Ela mantém a marca padrão “O Fornecedor” com a maçã e mostra somente o preço final, sem custo, fornecedores, telefones ou textos das listas; deixa de funcionar se a conta for pausada ou vencer. As regras ficam no banco de contas (`store_settings`) e o cálculo usa o mesmo código do navegador (`web/store-pricing.js`, executado no servidor por `scripts/showcase.mjs`).

Prévia local (sem WhatsApp e sem dados reais): `python3 scripts/preview_loja.py` e abra http://localhost:3055 (login `demo` / `demo123`). Taxas da maquininha: débito e crédito de 1x a 21x, cada um com liga/desliga; desligar mantém a taxa salva.

**Simulador e mensagens:** na Loja física, o ícone de cartão de cada produto abre o parcelamento com “Copiar card” e “Adicionar à simulação”. O botão **Simulador** junta vários produtos, quantidade, desconto (R$ ou %), entrada em PIX e aparelho na troca, e copia a mensagem pronta para o WhatsApp. As margens aceitam regras pelo nome do produto (em ordem) e preço de referência do seminovo por média. A configuração do usuário `admin` é aplicada por `scripts/configurar_admin_loja.py`.

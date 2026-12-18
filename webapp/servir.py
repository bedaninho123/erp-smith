"""Ponto de entrada de PRODUÇÃO -- serve painel administrativo E Portal do
Cliente NUM SÓ PROCESSO, usado só em hospedagem (Railway), nunca em
desenvolvimento local. Ali continua sendo `python -m webapp.app` (painel)
e `python -m portal.app` (Portal), cada um na sua porta (ver CLAUDE.md);
este arquivo não substitui nenhum dos dois, é um terceiro jeito de
SERVIR os mesmos dois `app`, juntos.

Por que juntos, e não dois serviços Railway separados (2026-09-03): os
dois apps leem e escrevem o MESMO banco SQLite (o Portal mostra o caso
que o painel abriu, o cliente sobe documento que o painel confere). Um
volume Railway só pode estar montado numa service por vez -- não existe
"montar o mesmo volume em duas services" na plataforma (conferido:
"a volume can be attached to one service"). Duas services com volumes
SEPARADOS seriam dois bancos DIVERGENTES -- o Portal mostraria um caso
que não existe pro painel. Um processo só, um volume só, resolve isso
sem precisar migrar de SQLite pra um banco de rede.

Como os dois dividem o mesmo domínio (Railway só dá UM domínio grátis
por service -- "Target Ports"/domínio por porta exige domínio próprio,
que não temos), a separação é por PREFIXO DE CAMINHO: tudo que começa
com /portal vai pro Portal, o resto vai pro painel. Por isso as rotas
`/`, `/entrar/<token>` e `/sair` do Portal viraram `/portal/login`,
`/portal/entrar/<token>` e `/portal/sair` (2026-09-03, ver portal/app.py)
-- SEM ISSO o Portal responderia em "/", que já é a tela inicial do
painel, e o despachante de caminho abaixo não saberia pra qual dos dois
mandar. A troca foi feita nos DECORATORS de rota (o endpoint Flask
continua se chamando "login"/"entrar"/"sair"), então todo `url_for(...)`
já aponta certo sozinho -- só o link do e-mail (montado como string, não
por url_for) precisou de ajuste manual.

Por que um arquivo separado: `app.run(...)` em webapp/app.py e
portal/app.py é o servidor de desenvolvimento do Flask -- ele mesmo
avisa no console que não é feito pra tráfego de verdade
(single-threaded, sem fila de conexão). Trocamos só o "como servir",
nunca a aplicação: mesmos objetos `app`, mesmas rotas, mesmo banco, zero
lógica de negócio aqui.

`waitress` em vez de `gunicorn`: gunicorn depende de `fork()`, que não
existe no Windows -- não daria pra testar este arquivo localmente antes
de subir pro Linux da hospedagem. waitress é Python puro, roda nos dois
sistemas, e é servidor de produção de verdade (não um shim de teste).

`ProxyFix`: a hospedagem termina o HTTPS na borda dela e fala HTTP puro
com este processo -- sem isto, o Flask acha que a conexão é HTTP e o
cookie de sessão (SESSION_COOKIE_SECURE, ligado via COOKIE_HTTPS=Sim)
se comporta errado. Aplicado nos DOIS apps, cada um com o seu -- fica só
aqui, não em webapp/app.py nem portal/app.py, porque em desenvolvimento
local não existe proxy nenhum na frente.

SINCRONIZAÇÃO DE HABITUALIDADE EM SEGUNDO PLANO (2026-09-03): local, isso
é uma Tarefa Agendada do Windows separada (ver
domain/clube_tiro/instalar_tarefa_habitualidade.bat), rodando 4x ao dia.
Na hospedagem não existe Tarefa Agendada -- e criar um SEGUNDO serviço no
Railway só para isso exigiria o mesmo volume (o banco) montado em dois
containers ao mesmo tempo, que a própria Railway desaconselha ("to
prevent data corruption, we prevent multiple deployments from being
active and mounted to the same service"). Mais simples e mais seguro:
uma thread de fundo dentro deste MESMO processo, escrevendo no MESMO
arquivo que o painel já usa -- exatamente o padrão que
core/conexao.py::busy_timeout já existe pra suportar (painel + poller
gravando ao mesmo tempo).

Trava de segurança: só roda de verdade se shooting_house_ativo() (a
CHAVE GERAL, não só a credencial -- ver integracoes/config.py). Sem essa
checagem, rodar isto com o modo real desligado gravaria HABITUALIDADE
SIMULADA em cima de filiado de VERDADE -- dado fictício de treino
carimbado no nome de uma pessoa real seria pior que não ter dado nenhum.

BACKUP DIÁRIO EM SEGUNDO PLANO (2026-09-03): local, isso é
`core/db/backup.py` rodando via Tarefa Agendada do Windows às 3h. Sem
ele, o banco hospedado não tinha proteção nenhuma contra exclusão ou
corrupção acidental -- exatamente o problema que motivou o backup local
existir, e que também vale aqui. Mesma solução da habitualidade: uma
thread de fundo, não um segundo serviço (mesma limitação de volume por
service).

POLLER DE E-MAIL EM SEGUNDO PLANO (2026-09-23): local, isso é
`atendimento/poller.py --uma-vez` via Tarefa Agendada do Windows a cada
2 min. Achado ao investigar por que um e-mail de teste não foi
respondido: essa tarefa estava falhando com `invalid_grant` (token do
Gmail expirado/revogado) desde 2026-07-30 -- quase dois meses sem
ninguém perceber, porque o próprio alerta de falha também tenta mandar
e-mail pelo mesmo Gmail quebrado. E mesmo com o token em dia, o Railway
nunca chegou a checar a caixa de entrada: o Procfile só sobe este
processo web, sem worker nenhum pro poller. Resultado: o atendimento por
e-mail dependia inteiramente do PC do usuário estar ligado -- o ponto
mais frágil do deploy inteiro. Mesma solução das duas rotinas acima: uma
thread de fundo chamando direto `atendimento.poller.loop` (que já tem
seu próprio `while True` + intervalo de 60s + try/except por rodada;
nada aqui reimplementa esse loop).

Pré-requisito que este arquivo não resolve sozinho: `ERP_GMAIL_TOKEN_PATH`
(configurado como `/data/token.json`, ver docstring de
`integracoes/gmail.py`) precisa apontar para um token válido DENTRO do
volume antes do processo subir -- copiar o `token.json` local pra lá é
operação manual de quem tem acesso ao Railway (`railway ssh`), feita uma
vez. Sem o arquivo lá, `gmail_configurado()` volta `False` e esta thread
só imprime "Gmail ainda não autorizado" a cada rodada, sem quebrar o
processo.

Trava de corrida que este arquivo NÃO cobre sozinho: o poller usa um
lock de ARQUIVO local (`atendimento/poller.lock`) pra não processar o
mesmo e-mail duas vezes se duas execuções se sobrepuserem -- isso
protege contra corrida dentro do MESMO filesystem, mas o Windows local
e o container do Railway são filesystems diferentes. Rodar esta thread
aqui e deixar a Tarefa Agendada do Windows ligada ao mesmo tempo faz as
duas caixas de entrada (a mesma conta Gmail) serem lidas por dois
processos independentes, cada um marcando e-mail como lido e escrevendo
num banco DIFERENTE (local vs. volume do Railway) -- por isso a Tarefa
Agendada local precisa ser desativada
(`atendimento\remover_tarefa_agendada.bat`) quando esta thread entrar
em produção, não as duas ao mesmo tempo.

`incluir_documentos=False` de propósito: BACKUP_DIR aqui aponta pra uma
subpasta do MESMO volume onde o banco já mora (não tem HD externo nem
Google Drive na hospedagem) -- isto protege contra "rodei uma migração
errada" ou "apaguei a linha errada por SSH", não contra o volume inteiro
sumir. Duplicar documento de cliente todo dia, com retenção de vários
dias, no mesmo volume de 500MB, encheria ele rápido; o `.db` sozinho é
pequeno. Backup externo de verdade (fora da hospedagem) continua sendo
trabalho futuro -- ver memória do projeto.
"""
import os
import threading
import time
import traceback
from datetime import datetime, timezone

from waitress import serve
from werkzeug.middleware.proxy_fix import ProxyFix

from webapp.app import app as painel_app
from portal.app import app as portal_app

painel_app.wsgi_app = ProxyFix(painel_app.wsgi_app, x_for=1, x_proto=1, x_host=1)
portal_app.wsgi_app = ProxyFix(portal_app.wsgi_app, x_for=1, x_proto=1, x_host=1)


# UM ENDEREÇO PARA CADA APP (2026-10-14). Com domínio próprio
# (smithclubedetiro.com.br), o mesmo serviço Railway responde em dois
# subdomínios, e quem decide o app passa a ser o ENDEREÇO, não o caminho:
#
#   PORTAL_HOST -> tudo vai pro Portal. O painel não existe ali: um
#                  cliente que digite /login não cai na tela da equipe.
#   PAINEL_HOST -> painel. /portal... ali redireciona pro PORTAL_HOST,
#                  para link antigo continuar levando ao lugar certo.
#   outro       -> a regra antiga por prefixo, sem mudança nenhuma: é o
#                  endereço *.up.railway.app, que continua no ar (e-mail
#                  já enviado e a política de privacidade cadastrada no
#                  Google apontam para ele) e o uso local.
#
# Vazias = comportamento de antes, inteiro. Por isso este código pode
# subir antes de o domínio existir.
#
# As rotas do Portal continuam com /portal mesmo no endereço próprio
# (portal.../portal/login): tirar o prefixo mexeria em toda rota, no
# escopo do app instalado e no link dos e-mails, só para encurtar a URL.
PORTAL_HOST = os.environ.get("PORTAL_HOST", "").strip().lower()
PAINEL_HOST = os.environ.get("PAINEL_HOST", "").strip().lower()


def _host_pedido(environ) -> str:
    # X-Forwarded-Host primeiro: é o endereço que o visitante digitou,
    # visto pela borda do Railway. Falsificar isso só escolheria qual dos
    # dois apps públicos responde -- cada um continua com o próprio login.
    bruto = environ.get("HTTP_X_FORWARDED_HOST") or environ.get("HTTP_HOST") or ""
    return bruto.split(",")[0].strip().split(":")[0].lower()


def _redirecionar(destino: str, start_response):
    # 302, não 301: navegador guarda 301 para sempre, e um erro de
    # configuração aqui ficaria gravado no celular do cliente.
    start_response("302 Found", [("Location", destino), ("Content-Length", "0")])
    return [b""]


def _despachar_por_prefixo(environ, start_response):
    """WSGI mínimo: só decide qual dos dois `app` atende. Nenhuma
    reescrita de PATH_INFO/SCRIPT_NAME -- as rotas do Portal já nasceram
    com o prefixo /portal (ver docstring do módulo), então repassar o
    ambiente intocado é o que faz url_for, redirect e o <form method=
    "post"> sem action do Portal continuarem funcionando exatamente como
    localmente."""
    caminho = environ.get("PATH_INFO", "")
    host = _host_pedido(environ)
    if PORTAL_HOST and host == PORTAL_HOST:
        return portal_app.wsgi_app(environ, start_response)
    if PAINEL_HOST and PORTAL_HOST and host == PAINEL_HOST:
        if caminho.startswith("/portal"):
            consulta = environ.get("QUERY_STRING", "")
            return _redirecionar(
                f"https://{PORTAL_HOST}{caminho}" + (f"?{consulta}" if consulta else ""),
                start_response,
            )
        return painel_app.wsgi_app(environ, start_response)
    if caminho.startswith("/portal"):
        return portal_app.wsgi_app(environ, start_response)
    return painel_app.wsgi_app(environ, start_response)

# A cada 3h (2026-10-26). Era 6h, o ritmo da Tarefa Agendada local: com
# ~1000 ativos e 150 por rodada, cada pessoa só era reconsultada a cada
# ~1,7 dia, e participação nova levava dois dias para aparecer. Mais
# rodadas do MESMO tamanho, não rodadas maiores: 150 é o que a API já
# aguenta há meses, e a lista do clube (que traz o Financeiro) passa a
# vir 8x ao dia de carona. A primeira rodada espera só 60s -- suficiente
# pro processo terminar de subir.
_INTERVALO_SEGUNDOS = 3 * 60 * 60
_ATRASO_INICIAL_SEGUNDOS = 60
_LIMITE_POR_RODADA = 150  # mesmo padrão default do script local


def _log(mensagem: str, origem: str = "sincronizador-habitualidade") -> None:
    agora = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")
    print(f"[{origem} {agora}] {mensagem}", flush=True)


# A lista de filiados (dezenas de páginas seguidas) roda uma vez por dia, no
# começo de uma rodada; as outras só consultam habitualidade (2026-12-15).
# Menos de 24h de propósito: com rodadas de 3h, 23h faz a lista cair sempre na
# mesma rodada do dia, sem escorregar. Estado em memória: depois de um
# reinício do serviço a primeira rodada traz a lista, que é o que se quer.
_LISTA_A_CADA_SEGUNDOS = 23 * 60 * 60
_ULTIMA_LISTA_OK: dict = {}


def _lista_vencida(empresa_id: str) -> bool:
    ultima = _ULTIMA_LISTA_OK.get(empresa_id)
    return ultima is None or time.time() - ultima >= _LISTA_A_CADA_SEGUNDOS


def _rodada_habitualidade() -> None:
    """Uma rodada de sincronização do clube.

    Lista que não veio é dita com o motivo (2026-10-26): antes o log
    imprimia "lista 0 filiados, habitualidade consultada em 0" -- igual a
    um clube vazio, e sem dizer o que o Shooting House respondeu. O texto
    do erro já sai limpo de _chamar_api (sem CPF nem credencial).

    Começo e fim da rodada vão para o log (2026-12-15): ela só escrevia ao
    terminar, e uma rodada de vários minutos (ou uma presa numa chamada)
    era indistinguível de uma rotina que nem começou.

    Lista que não veio não impede a habitualidade (a rodada segue com os
    filiados já guardados), mas continua sem bater no /saude: o número de
    filiados ativos está velho, e o /saude dizer isso é o certo.

    Batimento no /saude só quando a lista veio e a habitualidade não falhou
    inteira. Chave geral desligada também não bate: o panorama de fato não
    está atualizando, e o /saude dizer isso é o certo."""
    from core import saude
    from core.motor_empresas import listar_empresas
    from domain.clube_tiro.sincronizar_habitualidade import sincronizar
    from integracoes.config import shooting_house_ativo

    if not shooting_house_ativo():
        _log("Shooting House em modo simulado -- pulando rodada "
             "(nunca grava habitualidade simulada em filiado real).")
        return
    inicio = time.time()
    _log("Rodada iniciada.")
    tudo_certo = True
    for empresa in listar_empresas():
        empresa_id = empresa["empresa_id"]
        com_lista = _lista_vencida(empresa_id)
        try:
            saida = sincronizar(empresa_id, limite=_LIMITE_POR_RODADA,
                                com_lista=com_lista, registrar=_log)
        except Exception:
            tudo_certo = False
            _log(f"Falhou para {empresa_id}:")
            traceback.print_exc()
            continue
        lista = saida["lista"]
        hab = saida["habitualidade"] or {}
        if com_lista and not lista["erro"]:
            _ULTIMA_LISTA_OK[empresa_id] = time.time()
        if lista.get("pulada"):
            _log(f"{empresa_id}: lista de filiados não consultada nesta rodada "
                 f"(só uma vez por dia), habitualidade consultada em "
                 f"{hab.get('consultados', 0)}, {hab.get('falhas', 0)} falha(s), "
                 f"esperou {hab.get('esperou_segundos', 0)}s pelo limite de chamadas.")
        elif lista["erro"]:
            tudo_certo = False
            _log(f"{empresa_id}: a lista de filiados não veio -- {lista['erro']} "
                 f"A habitualidade seguiu com a lista que já estava salva: "
                 f"consultada em {hab.get('consultados', 0)}, "
                 f"{hab.get('falhas', 0)} falha(s).")
        else:
            _log(f"{empresa_id}: lista {lista['total']} filiados, habitualidade "
                 f"consultada em {hab.get('consultados', 0)}, "
                 f"{hab.get('falhas', 0)} falha(s).")
        if hab.get("falhas") and not hab.get("consultados"):
            tudo_certo = False
        if hab.get("interrompida_por_limite"):
            tudo_certo = False
            _log(f"{empresa_id}: rodada interrompida -- o Shooting House pediu para "
                 f"esperar (limite de chamadas). Quem faltou continua na frente da fila.")
        modalidades = saida.get("modalidades") or {}
        if modalidades.get("erro"):
            _log(f"{empresa_id}: catálogo de modalidades não veio -- {modalidades['erro']}")
    _log(f"Rodada terminada em {time.time() - inicio:.0f}s.")
    if tudo_certo:
        saude.registrar("habitualidade")


def _loop_sincronizacao_habitualidade() -> None:
    """Nunca morre (2026-12-15). Antes, qualquer exceção fora do try de
    dentro da rodada (importar módulo, listar empresas, banco ocupado)
    encerrava esta thread em silêncio, e a sincronização só voltava no
    próximo reinício do serviço -- o painel ficou semanas com o retrato
    parado sem uma linha de log. Agora a falha é registrada e a rodada
    seguinte acontece no horário de sempre."""
    time.sleep(_ATRASO_INICIAL_SEGUNDOS)
    while True:
        try:
            _rodada_habitualidade()
        except BaseException:
            # BaseException de propósito: o que mata uma thread de fundo
            # sem barulho não é só Exception.
            _log("Rodada falhou inteira; nova tentativa na próxima:")
            traceback.print_exc()
        time.sleep(_INTERVALO_SEGUNDOS)


# Uma vez por dia. Atraso inicial maior que o da habitualidade -- não faz
# sentido competir por I/O com a primeira sincronização logo que o
# processo sobe, e o banco recém-criado num deploy novo não tem nada
# ainda que valha a pena copiar.
_INTERVALO_BACKUP_SEGUNDOS = 24 * 60 * 60
_ATRASO_INICIAL_BACKUP_SEGUNDOS = 300
# Rodada que falhou não espera o dia seguinte (ver _rodada_backup).
_NOVA_TENTATIVA_BACKUP_SEGUNDOS = 60 * 60


def _enviar_backup_ao_drive(pasta_backup) -> None:
    """Cópia FORA do Railway (2026-10-14): a pasta de main() fica no mesmo
    volume do banco e sem documentos. Aqui vai tudo -- bancos, documentos,
    fotos -- num .zip para o Google Drive do dono, guardando os últimos
    BACKUP_MANTER_ULTIMOS. Falha aqui só vira log: o backup local da
    rodada já está salvo, e o processo nunca cai por causa do Drive."""
    import tempfile
    from pathlib import Path

    from core.db import backup as modulo_backup
    from integracoes import google_drive

    if not google_drive.drive_configurado():
        _log("Google Drive não autorizado -- cópia externa pulada "
             "(ver integracoes/drive_autorizar.py).", origem="backup-drive")
        return
    with tempfile.TemporaryDirectory() as temporaria:
        nome = f"erp_smith_producao_{Path(pasta_backup).name}.zip"
        arquivo = modulo_backup.empacotar_para_envio(Path(pasta_backup), Path(temporaria) / nome)
        saida = google_drive.enviar_backup(arquivo, manter_ultimos=modulo_backup.MANTER_ULTIMOS)
    # Batimento só com o .zip FORA do Railway: o backup no próprio volume
    # sozinho não protege do que mais importa (core/saude.py).
    from core import saude
    saude.registrar("backup")
    _log(f"Enviado ao Drive: {nome} ({saida['tamanho'] // 1024} KB); "
         f"{len(saida['apagados'])} antigo(s) apagado(s).", origem="backup-drive")


def _rodada_backup(pendente=None):
    """Uma rodada: backup local + envio ao Drive. Devolve (espera, pendente).

    Falhou, tenta de novo em 1h, não em 24h (2026-10-23): numa
    instabilidade do Railway a rodada do dia caiu e o sistema ficou um dia
    inteiro sem backup fora do volume, com o /saude acusando falha.

    Se só o ENVIO falhou, a próxima tentativa manda a MESMA pasta em vez de
    fazer outro backup local: a rotação guarda os últimos 14 por contagem,
    e uma tarde de Drive fora do ar faria uma pasta por hora e apagaria as
    duas semanas de histórico local."""
    from core.db import backup as modulo_backup

    try:
        if pendente is None:
            pendente = modulo_backup.main(incluir_documentos=False)
    except Exception:
        _log("Falhou; nova tentativa em 1h:", origem="backup")
        traceback.print_exc()
        return _NOVA_TENTATIVA_BACKUP_SEGUNDOS, None
    try:
        _enviar_backup_ao_drive(pendente)
    except Exception:
        _log("Falhou o envio ao Drive; nova tentativa em 1h:", origem="backup-drive")
        traceback.print_exc()
        return _NOVA_TENTATIVA_BACKUP_SEGUNDOS, pendente
    return _INTERVALO_BACKUP_SEGUNDOS, None


def _loop_backup() -> None:
    time.sleep(_ATRASO_INICIAL_BACKUP_SEGUNDOS)
    pendente = None
    while True:
        espera, pendente = _rodada_backup(pendente)
        time.sleep(espera)


# Cópia dos documentos nas pastas de cliente do Drive (2026-10-20, ver
# integracoes/espelho_documentos_drive.py). A cada 10 min: o documento
# aparece na pasta da pessoa pouco depois de subir, sem pesar no envio.
_INTERVALO_ESPELHO_SEGUNDOS = 10 * 60
_ATRASO_INICIAL_ESPELHO_SEGUNDOS = 120


def _loop_espelho_documentos() -> None:
    from core import saude
    from core.motor_empresas import listar_empresas
    from integracoes import google_drive
    from integracoes.espelho_documentos_drive import espelhar

    time.sleep(_ATRASO_INICIAL_ESPELHO_SEGUNDOS)
    while True:
        if not google_drive.drive_configurado():
            _log("Google Drive não autorizado -- cópia dos documentos pulada.",
                 origem="documentos-drive")
        else:
            tudo_certo = True
            for empresa in listar_empresas():
                try:
                    saida = espelhar(empresa["empresa_id"])
                    if saida["enviados"] or saida["falhas"]:
                        _log(f"{empresa['empresa_id']}: {saida['enviados']} enviado(s), "
                             f"{saida['falhas']} falha(s), {saida['faltando']} na fila.",
                             origem="documentos-drive")
                    # Batimento só se o Drive respondeu: arquivo que falhou
                    # sozinho não acusa, mas rodada inteira falhando sim.
                    if saida["falhas"] and not saida["enviados"]:
                        tudo_certo = False
                except Exception:
                    tudo_certo = False
                    _log(f"Falhou para {empresa['empresa_id']}:", origem="documentos-drive")
                    traceback.print_exc()
            if tudo_certo:
                saude.registrar("documentos_drive")
        time.sleep(_INTERVALO_ESPELHO_SEGUNDOS)


def _loop_poller_email() -> None:
    # atendimento.poller.loop() já é o loop pronto (verificar a cada 60s,
    # try/except por rodada) -- rodar como thread aqui é só trocar QUEM
    # chama, nunca reimplementar COMO verifica.
    from atendimento.poller import loop as poller_loop

    poller_loop()


if __name__ == "__main__":
    # Migrações idempotentes rodam na subida: produção já recebeu tabela
    # atrasada duas vezes porque ninguém rodou o script à mão.
    from core.db.migrar_itens_por_processo import migrar as _migrar_itens_por_processo
    print("Migração itens por processo:", _migrar_itens_por_processo(), flush=True)
    from core.db.migrar_codigo_portal import migrar as _migrar_codigo_portal
    print("Migração código do Portal:", _migrar_codigo_portal(), flush=True)
    from core.db.migrar_convite_usuario import migrar as _migrar_convite_usuario
    print("Migração convite de usuário:", _migrar_convite_usuario(), flush=True)
    from core.db.migrar_documento_final import migrar as _migrar_documento_final
    print("Migração documento final do processo:", _migrar_documento_final(), flush=True)
    from core.db.migrar_pausa_envio_portal import migrar as _migrar_pausa_envio_portal
    print("Migração pausa do envio do Portal:", _migrar_pausa_envio_portal(), flush=True)
    from core.db.migrar_espelho_drive import migrar as _migrar_espelho_drive
    print("Migração cópia de documentos no Drive:", _migrar_espelho_drive(), flush=True)
    from core.db.migrar_caixa import migrar as _migrar_caixa
    print("Migração caixa:", _migrar_caixa(), flush=True)
    from domain.clube_tiro.db.semear_caixa import semear as _semear_caixa
    print("Itens da comanda no caixa:", _semear_caixa(), flush=True)
    from domain.clube_tiro.db.migrar_tentativa_sincronizacao import migrar as _migrar_tentativa
    print("Migração tentativa da sincronização:", _migrar_tentativa(), flush=True)
    threading.Thread(target=_loop_sincronizacao_habitualidade, daemon=True).start()
    threading.Thread(target=_loop_espelho_documentos, daemon=True).start()
    threading.Thread(target=_loop_backup, daemon=True).start()
    threading.Thread(target=_loop_poller_email, daemon=True).start()

    porta = int(os.environ.get("PORT", "8000"))
    print(f"Painel + Portal (produção) ouvindo em 0.0.0.0:{porta} "
          f"(/portal/* -> Portal do Cliente, resto -> painel)")
    serve(_despachar_por_prefixo, host="0.0.0.0", port=porta, threads=8)

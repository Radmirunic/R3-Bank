"""Rebuild R³ Bank's selected UML class views. Requires Graphviz dot."""
from pathlib import Path
import subprocess
import re
import xml.etree.ElementTree as E
import ast
base = Path(__file__).resolve().parents[1] if Path(__file__).parent.name == 'docs' else Path.cwd()
classes = {c.name: c for p in (base / 'patterns').glob('*/*.py') for c in ast.walk(ast.parse(p.read_text(encoding='utf-8'))) if isinstance(c, ast.ClassDef)}
views = [('Ядро банка и доступ к кошельку', 'BankingFacade>BankCore BankCore>BankConfig BankingFacade:SecureWalletProxy SecureWalletProxy<WalletAccess WalletService<WalletAccess SecureWalletProxy>WalletService'), ('Сборка перевода и выбор тарифа', 'BankingFacade:TransactionBuilder TransactionBuilder:TransferDraft TransactionBuilder:FeeCalculator FeeCalculator>FeeStrategy InterbankStandardFee<FeeStrategy InterbankInstantFee<FeeStrategy'), ('Оценка риска и состояния операции', 'BankingFacade>FraudDetectionChain FraudDetectionChain>FraudHandler LargeAmountHandler<FraudHandler VelocityHandler<FraudHandler BankingFacade:TransactionLifecycle TransactionLifecycle>TransactionState VerifiedState<TransactionState CompletedState<TransactionState'), ('Команды и внешние банки', 'BankCore>CommandInvoker CommandInvoker:Command TransferCommand<Command InterbankTransferCommand<Command InterbankTransferCommand>PaymentGateway SteppeSwiftAdapter<PaymentGateway AlatauApiAdapter<PaymentGateway'), ('События и подписчики', 'BankCore>EventBus EventBus>Observer NotificationObserver<Observer AuditLogObserver<Observer ManagerAlertObserver<Observer'), ('Каналы и обработка уведомлений', 'SmsCreator<ChannelCreator ChannelCreator:NotificationChannel SmsCreator:SmsChannel SmsChannel<NotificationChannel ChannelDecorator<NotificationChannel ChannelDecorator>NotificationChannel MaskSensitiveDataDecorator<ChannelDecorator')]
methods = 'BankingFacade/transfer TransactionBuilder/build FeeCalculator/fee_for FeeStrategy/calculate FraudDetectionChain/evaluate FraudHandler/handle TransactionLifecycle/verify TransactionState/complete Command/execute CommandInvoker/execute PaymentGateway/send EventBus/publish Observer/update ChannelCreator/create_channel NotificationChannel/send SecureWalletProxy/check_pin WalletAccess/debit'
methods = dict((i.split('/') for i in methods.split()))
parts = []
for i, (title, edges) in enumerate(views):
    g = 'digraph G{graph[rankdir=BT,nodesep=.22,ranksep=.45,bgcolor="transparent"];node[shape=record,fontname="Arial",fontsize=13,style=filled,fillcolor="#fff6f7",color="#8a1635",margin=".10,.09"];edge[color="#4e4654",arrowsize=.8];'
    for n in sorted(set(re.findall('\\w+', edges))):
        cls = classes[n]
        extra = ''
        if n in methods:
            assert methods[n] in [getattr(x, 'name', '') for x in cls.body]
            extra = '|+ ' + methods[n] + '()'
        if n == 'BankConfig':
            scores = {a.target.id: ast.literal_eval(a.value) for a in cls.body if isinstance(a, ast.AnnAssign) and a.target.id in ('review_score', 'block_score')}
            extra = f"|+ review_score = {scores['review_score']}|+ block_score = {scores['block_score']}"
        if n == 'BankCore':
            extra = '|+ config : BankConfig'
        g += n + '[label="{' + n + extra + '}"];'
    for pair in edges.split():
        a, r, b = re.split('([<>:])', pair)
        if r == '<':
            assert b in [x.id for x in classes[a].bases if hasattr(x, 'id')]
        g += a + '->' + b + '[' + {'<': 'arrowhead=empty', ':': 'style=dashed,arrowhead=vee', '>': 'arrowhead=vee'}[r] + '];'
    svg = E.fromstring(subprocess.check_output(['dot', '-Tsvg'], input=(g + '}').encode()))
    for element in svg.iter():
        element.tag = element.tag.split('}')[-1]
        element.attrib.pop('id', None)
    _, _, w, h = map(float, svg.attrib['viewBox'].split())
    scale = min(850 / w, 350 / h)
    svg.tag = 'g'
    svg.attrib = {'transform': f'translate({450 - w * scale / 2},{238 - h * scale / 2}) scale({scale})'}
    parts.append(f'<g transform="translate({i % 2 * 920 + 25},{i // 2 * 445 + 110})"><rect width="900" height="430" fill="white"/><text x="28" y="36" font-size="24" font-weight="bold" fill="#821435">{i + 1}. {title}</text>' + E.tostring(svg, encoding='unicode') + '</g>')
(base / 'static/uml.svg').write_text('<svg xmlns="http://www.w3.org/2000/svg" width="1870" height="1460" font-family="Arial" viewBox="0 0 1870 1460"><rect width="100%" height="100%" fill="#f4eef0"/><text x="48" y="46" font-size="32" font-weight="bold">R³ Bank   /   GitHub     Классы и связи 12 паттернов</text><text x="48" y="84" font-size="21">Полый треугольник указывает на базовый класс. Сплошная стрелка обозначает ассоциацию, пунктирная указывает на зависимость. HOLD от 60 баллов задаёт метод evaluate().</text>' + ''.join(parts) + '</svg>', encoding='utf8')
